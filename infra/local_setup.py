from datetime import timedelta
from ipaddress import ip_address
from pathlib import Path
from secrets import token_urlsafe

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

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


def main() -> None:
    LOCAL_DIR.mkdir(mode=0o700, exist_ok=True)
    LOCAL_DIR.chmod(0o700)
    local_key(LOCAL_DIR / "jwt.pem")
    key = local_key(LOCAL_DIR / "tls-key.pem")
    cert_file = LOCAL_DIR / "tls-cert.pem"
    if not cert_file.exists():
        now = utc_now()
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=90))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.DNSName("localhost"), x509.IPAddress(ip_address("127.0.0.1"))]
                ),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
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
        )
        env_file.write_text(
            "".join(f"{name}={token_urlsafe(32)}\n" for name in secret_names),
            encoding="utf-8",
        )
    # Only the owner may traverse .local on POSIX. The container mounts these files individually.
    for name in ("jwt.pem", "tls-key.pem", "tls-cert.pem"):
        (LOCAL_DIR / name).chmod(0o644)
    env_file.chmod(0o600)
    print(f"Development keys and credentials are ready in {LOCAL_DIR}")


if __name__ == "__main__":
    main()
