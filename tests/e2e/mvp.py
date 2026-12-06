"""Exercise the Compose stack with a mobile browser and prerecorded camera frames."""

import argparse
import json
import ssl
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

import qrcode
from barcode import Code128
from barcode.writer import ImageWriter
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PIL import Image
from playwright.sync_api import expect, sync_playwright


def camera_file(path, code_image):
    frame = Image.new("L", (640, 480), 255)
    code_image = code_image.convert("L")
    frame.paste(
        code_image, ((640 - code_image.width) // 2, (480 - code_image.height) // 2)
    )
    with path.open("wb") as stream:
        stream.write(b"YUV4MPEG2 W640 H480 F12:1 Ip A1:1 C420\n")
        for _ in range(12):
            stream.write(b"FRAME\n" + frame.tobytes() + bytes([128]) * (640 * 480 // 2))


def read_history(url, opener, page, assignment):
    token = page.evaluate("JSON.parse(localStorage.getItem('inventory-session')).token")
    request = Request(
        f"{url}/api/v1/assignments/{assignment}/history",
        headers={"Authorization": f"Bearer {token}"},
    )
    with opener.open(request, timeout=5) as response:
        return {event["id"]: event for event in json.load(response)["events"]}


def scan_from_camera(
    playwright,
    args,
    opener,
    base,
    spki,
    password,
    code_type,
    code,
    name,
    frames,
    photos,
):
    browser = playwright.chromium.launch(
        channel=args.channel,
        args=[
            "--no-proxy-server",
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            f"--use-file-for-fake-video-capture={frames}",
            f"--ignore-certificate-errors-spki-list={spki}",
        ],
    )
    try:
        context = browser.new_context(
            **playwright.devices["Pixel 7"], permissions=["camera"]
        )
        page = context.new_page()
        errors, external = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "request",
            lambda request: (
                external.append(request.url)
                if request.url.startswith("http")
                and not request.url.startswith(base + "/")
                else None
            ),
        )
        page.goto(base)
        assert page.evaluate(
            "window.isSecureContext && !!navigator.mediaDevices?.getUserMedia"
        )
        page.get_by_label("Логин").fill("demo-inspector")
        page.get_by_label("Пароль").fill(password)
        page.get_by_role("button", name="Войти", exact=True).click()
        expect(page.get_by_role("heading", name="Мои задания")).to_be_visible(
            timeout=12_000
        )
        page.get_by_role("link", name="101").click()
        expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
        assignment = page.url.rsplit("/", 1)[-1]
        history_before = read_history(base, opener, page, assignment)
        page.wait_for_function("Boolean(navigator.serviceWorker.controller)")
        page.get_by_role("link", name="Сканировать код").click()
        expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible(
            timeout=20_000
        )
        expect(page.get_by_role("status")).to_have_text(
            "Сохранено на сервере", timeout=12_000
        )
        history = read_history(base, opener, page, assignment)
        new_scans = [
            event for id_, event in history.items() if id_ not in history_before
        ]
        assert len(new_scans) == 1, new_scans
        scan = new_scans[0]["payload"]["scan"]
        assert scan["code"] == code and scan["code_type"] == code_type, scan
        print(f"PASS {code_type}: camera stream → {code} → {name} → PostgreSQL history")

        if code_type == "qr":
            context.set_offline(True)
            page.reload()
            expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible(
                timeout=20_000
            )
            expect(page.get_by_role("status")).to_have_text(
                "В очереди на телефоне", timeout=12_000
            )
            page.get_by_role("link", name="К помещению").click()
            page.get_by_label("Сделать фото", exact=True).set_input_files(photos[0])
            expect(page.get_by_text("В очереди на телефоне", exact=True)).to_have_count(
                2
            )
            page.reload()
            expect(page.get_by_text("В очереди на телефоне", exact=True)).to_have_count(
                2
            )
            assert read_history(base, opener, page, assignment) == history
            context.set_offline(False)
            expect(page.get_by_text("Сохранено на сервере", exact=True)).to_have_count(
                3, timeout=20_000
            )
            page.get_by_label("Сделать фото", exact=True).set_input_files(photos[0])
            expect(page.get_by_text("точный повтор по SHA-256")).to_be_visible(
                timeout=12_000
            )
            page.get_by_label("Сделать фото", exact=True).set_input_files(photos[1])
            expect(page.get_by_text("похожее фото по pHash")).to_be_visible(
                timeout=12_000
            )
            latest = read_history(base, opener, page, assignment)
            synced = [event for id_, event in latest.items() if id_ not in history]
            assert sum(event["event_type"] == "scan_recorded" for event in synced) == 1
            assert {
                event["payload"]["uniqueness"]
                for event in synced
                if event["event_type"] == "capture_uploaded"
            } == {
                "unique",
                "exact_duplicate",
                "similar",
            }
            print(
                "PASS offline refresh, durable photo and scan, sync after reconnect, SHA-256 and pHash"
            )
        assert not errors, errors
        assert not external, external
    finally:
        browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url", required=True, help="Local HTTPS URL printed by start-mvp"
    )
    parser.add_argument("--channel", default="msedge")
    args = parser.parse_args()
    base = args.url.rstrip("/")
    local = Path(".local")
    password = dict(
        line.split("=", 1)
        for line in (local / ".env").read_text().splitlines()
        if "=" in line
    )["DEMO_INSPECTOR_PASSWORD"]
    tls = ssl.create_default_context(cafile=str(local / "lan-ca.pem"))
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
    with opener.open(base, timeout=5) as response:
        assert response.status == 200 and "Инвентаризация" in response.read().decode()
    print("PASS HTTPS certificate chain and address")
    cert = x509.load_pem_x509_certificate((local / "tls-cert.pem").read_bytes())
    spki = b64encode(
        sha256(
            cert.public_key().public_bytes(
                Encoding.DER, PublicFormat.SubjectPublicKeyInfo
            )
        ).digest()
    ).decode()

    with TemporaryDirectory() as directory, sync_playwright() as playwright:
        tmp = Path(directory)
        qr = qrcode.make("DEMO-MONITOR", box_size=12)
        barcode = Code128("DEMO-COMPUTER", writer=ImageWriter()).render(
            {"module_width": 0.21, "module_height": 22, "write_text": False}
        )
        qr_frames, barcode_frames = tmp / "qr.y4m", tmp / "code128.y4m"
        camera_file(qr_frames, qr)
        camera_file(barcode_frames, barcode)
        photos = [tmp / "photo.png", tmp / "recompressed.png"]
        photo = Image.frombytes(
            "L", (64, 64), b"".join(uuid4().bytes for _ in range(256))
        )
        photo.save(photos[0], compress_level=1)
        photo.save(photos[1], compress_level=9)
        assert photos[0].read_bytes() != photos[1].read_bytes()
        for test in (
            ("qr", "DEMO-MONITOR", "Монитор", qr_frames),
            ("barcode", "DEMO-COMPUTER", "Компьютер", barcode_frames),
        ):
            scan_from_camera(
                playwright, args, opener, base, spki, password, *test, photos
            )


if __name__ == "__main__":
    main()
