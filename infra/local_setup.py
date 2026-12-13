from argparse import ArgumentParser
from datetime import timedelta
from ipaddress import IPv4Address
from pathlib import Path
from secrets import token_urlsafe

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from shared.time import utc_now

LOCAL_DIR = Path(__file__).resolve().parents[1] / ".local"


def local_key(path: Path) -> rsa.RSAPrivateKey:
    if path.exists():
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise ValueError(f"{path.name} must contain an RSA private key")
        return key
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return key


def has_extension(
    certificate: x509.Certificate, extension: type[x509.ExtensionType]
) -> bool:
    try:
        certificate.extensions.get_extension_for_class(extension)
    except x509.ExtensionNotFound:
        return False
    return True


def issue_tls(lan_ip: IPv4Address | None) -> None:
    now = utc_now()
    ca_key_file = LOCAL_DIR / "lan-ca-key.pem"
    ca_file = LOCAL_DIR / "lan-ca.pem"
    ca_key = local_key(ca_key_file)
    ca_key_file.chmod(0o600)
    ca_name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "InventoryAI Local CA")]
    )
    ca = (
        x509.load_pem_x509_certificate(ca_file.read_bytes())
        if ca_file.exists()
        else None
    )
    if ca is None or not has_extension(ca, x509.SubjectKeyIdentifier):
        ca = (
            x509.CertificateBuilder()
            .subject_name(ca_name)
            .issuer_name(ca_name)
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(
                    False, False, False, False, False, True, True, False, False
                ),
                critical=True,
            )
            .sign(ca_key, hashes.SHA256())
        )
        ca_file.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (LOCAL_DIR / "lan-ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.DER))

    key = local_key(LOCAL_DIR / "tls-key.pem")
    cert_file = LOCAL_DIR / "tls-cert.pem"
    names: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(IPv4Address("127.0.0.1")),
    ]
    if lan_ip is not None and not lan_ip.is_loopback:
        names.append(x509.IPAddress(lan_ip))
    san = x509.SubjectAlternativeName(names)
    if cert_file.exists():
        previous = x509.load_pem_x509_certificate(cert_file.read_bytes())
        if (
            previous.issuer == ca.subject
            and has_extension(previous, x509.AuthorityKeyIdentifier)
            and previous.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value
            == san
            and previous.not_valid_after_utc > now + timedelta(days=7)
        ):
            return
    cert = (
        x509.CertificateBuilder()
        .subject_name(
            x509.Name(
                [x509.NameAttribute(NameOID.COMMON_NAME, str(lan_ip or "localhost"))]
            )
        )
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=90))
        .add_extension(san, critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def main() -> None:
    parser = ArgumentParser()
    parser.add_argument(
        "--lan-ip", type=IPv4Address, help="Laptop IPv4 address on the local Wi-Fi"
    )
    parser.add_argument(
        "--http-test",
        action="store_true",
        help="Prepare credentials without issuing TLS certificates",
    )
    args = parser.parse_args()
    LOCAL_DIR.mkdir(mode=0o700, exist_ok=True)
    LOCAL_DIR.chmod(0o700)
    local_key(LOCAL_DIR / "jwt.pem")
    if not args.http_test:
        issue_tls(args.lan_ip)
        for name in ("tls-key.pem", "tls-cert.pem"):
            (LOCAL_DIR / name).chmod(0o644)
    env_file = LOCAL_DIR / ".env"
    if not env_file.exists():
        secret_names = (
            "POSTGRES_PASSWORD",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "DEMO_ADMIN_PASSWORD",
            "DEMO_INSPECTOR_PASSWORD",
            "DEMO_OTHER_PASSWORD",
            "DEMO_REVIEWER_PASSWORD",
            "DEMO_REGISTRY_READER_PASSWORD",
            "DEMO_REGISTRY_EDITOR_PASSWORD",
        )
        env_file.write_text(
            "".join(f"{name}={token_urlsafe(32)}\n" for name in secret_names),
            encoding="utf-8",
        )
    # Only the owner may traverse .local on POSIX. The container mounts these files individually.
    (LOCAL_DIR / "jwt.pem").chmod(0o644)
    env_file.chmod(0o600)
    print(f"Development keys and credentials are ready in {LOCAL_DIR}")


if __name__ == "__main__":
    main()
