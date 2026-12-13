from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from random import Random
from secrets import token_urlsafe
from uuid import UUID, uuid4

import jwt
import pytest
import yaml
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from PIL import Image
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from services.api import models
from services.api.main import create_app
from services.auth_service.src.service import auth_service as auth
from services.auth_service.src.service.auth_service import (
    AUDIENCE,
    ISSUER,
    PASSWORD_HASHER,
)
from services.capture_service.src.api import capture_router as captures
from shared.config import Settings
from shared.errors import ApiError
from shared.time import utc_now

OPENAPI = yaml.safe_load(Path("contracts/openapi.yaml").read_text(encoding="utf-8"))


def validate_response(response, path):
    operation = OPENAPI["paths"][f"/api/v1/{path}"][response.request.method.lower()]
    schema = operation["responses"][str(response.status_code)]["content"][
        "application/json"
    ]["schema"]
    Draft202012Validator(
        {"components": OPENAPI["components"], **schema}, format_checker=FormatChecker()
    ).validate(response.json())


def png(color="white"):
    with BytesIO() as buffer:
        Image.new("RGB", (8, 8), color).save(buffer, format="PNG")
        return buffer.getvalue()


@pytest.fixture(scope="session")
def credentials(tmp_path_factory):
    key_file = tmp_path_factory.mktemp("rsa") / "jwt.pem"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    password = token_urlsafe(24)
    return key_file, password, PASSWORD_HASHER.hash(password)


@pytest.fixture
def system(credentials):
    key_file, password, password_hash = credentials
    settings = Settings.from_env()
    root = create_engine(settings.database_url)
    tag = uuid4().hex
    schema = f"test_{tag}"
    with root.begin() as connection:
        connection.execute(CreateSchema(schema))
    settings = replace(
        settings,
        database_url=make_url(settings.database_url).update_query_dict(
            {"options": f"-csearch_path={schema}"}
        ),
        s3_bucket=f"inventory-test-{tag}",
        jwt_private_key_file=key_file,
    )
    engine = create_engine(settings.database_url)
    app = create_app(settings)
    storage = app.state.captures.storage.client
    try:
        config = Config(Path("services/api/alembic.ini"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            command.check(config)
        storage.create_bucket(Bucket=settings.s3_bucket)
        with Session(engine, expire_on_commit=False) as db:
            users = {
                name: models.User(username=name, role=role, password_hash=password_hash)
                for name, role in (
                    ("admin", "admin"),
                    ("inspector", "inspector"),
                    ("other", "inspector"),
                    ("reviewer", "reviewer"),
                    ("editor", "registry_editor"),
                    ("reader", "registry_reader"),
                )
            }
            building = models.Building(address="Test", name="Test building")
            campaign = models.Campaign(
                name="Test", status="active", starts_at=utc_now()
            )
            db.add_all([*users.values(), building, campaign])
            db.flush()
            room = models.Room(
                building_id=building.id, floor=1, code="101", name="Test room"
            )
            db.add(room)
            db.flush()
            asset = models.Asset(
                inventory_number="TEST-1",
                category="monitor",
                name="Original monitor",
                room_id=room.id,
                status="active",
            )
            group = models.LowValueGroup(
                room_id=room.id,
                category="chair",
                name="Chairs",
                expected_quantity=8,
                unit="pcs",
            )
            db.add_all([asset, group])
            db.flush()
            photo = png()
            reference = models.AssetPhoto(
                asset_id=asset.id,
                storage_key="reference.png",
                sha256=sha256(photo).hexdigest(),
            )
            storage.put_object(
                Bucket=settings.s3_bucket,
                Key=reference.storage_key,
                Body=photo,
                ContentType="image/png",
            )
            db.add(reference)
            db.commit()
        with TestClient(app) as client:
            yield client, engine, users, campaign, room, asset, reference, password
            objects = storage.list_objects_v2(Bucket=settings.s3_bucket).get(
                "Contents", []
            )
            if objects:
                storage.delete_objects(
                    Bucket=settings.s3_bucket,
                    Delete={"Objects": [{"Key": obj["Key"]} for obj in objects]},
                )
            storage.delete_bucket(Bucket=settings.s3_bucket)
    finally:
        engine.dispose()
        with root.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        root.dispose()


def login(client, username, password):
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    validate_response(response, "auth/login")
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def assignment_request(campaign, room, user):
    return {
        "campaign_id": str(campaign.id),
        "room_id": str(room.id),
        "user_id": str(user.id),
    }


def assigned(system):
    client, _, users, campaign, room, _, _, password = system
    admin = login(client, "admin", password)
    response = client.post(
        "/api/v1/assignments",
        headers=admin,
        json=assignment_request(campaign, room, users["inspector"]),
    )
    assert response.status_code == 201, response.text
    validate_response(response, "assignments")
    return response.json()["id"], login(client, "inspector", password)


def upload(
    client, actor, assignment_id, capture_id, photo=None, mime="image/png", **metadata
):
    photo = png() if photo is None else photo
    return client.post(
        "/api/v1/captures",
        headers=actor,
        data={
            "assignment_id": assignment_id,
            "client_capture_id": str(capture_id),
            "sha256": sha256(photo).hexdigest(),
            **metadata,
        },
        files={"file": ("photo.png", photo, mime)},
    )


def test_access_token_and_authenticated_routes(system):
    client, engine, users, _, _, _, _, password = system
    id = uuid4()
    for method, path in (
        ("GET", "me"),
        ("GET", "health"),
        ("GET", "assignments"),
        ("POST", "assignments"),
        ("GET", f"assignments/{id}/snapshot"),
        ("GET", f"assignments/{id}/history"),
        ("POST", "captures"),
        ("GET", f"photos/{id}"),
    ):
        response = client.request(method, f"/api/v1/{path}")
        assert response.status_code == 401, (method, path, response.text)
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json()["error"]["code"] == "UNAUTHORIZED"
    for username in ("inspector", "unknown"):
        response = client.post(
            "/api/v1/auth/login", json={"username": username, "password": "wrong"}
        )
        assert response.status_code == 401
        assert response.json()["error"]["message"] == "Неверный логин или пароль."
    actor = login(client, "inspector", password)
    health = client.get("/api/v1/health", headers=actor)
    assert health.json() == {"status": "ok"}
    validate_response(health, "health")
    token = actor["Authorization"].removeprefix("Bearer ")
    assert jwt.get_unverified_header(token)["alg"] == "RS256"
    assert client.get("/api/v1/me", headers=actor).json()["id"] == str(
        users["inspector"].id
    )
    now = int(utc_now().timestamp())
    claims = {
        "sub": str(users["inspector"].id),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now - 50,
        "exp": now - 1,
    }
    expired = jwt.encode(claims, client.app.state.auth.private_key, algorithm="RS256")
    unsigned = jwt.encode(claims, key="", algorithm="none")
    for invalid in (expired, unsigned):
        assert (
            client.get(
                "/api/v1/health", headers={"Authorization": f"Bearer {invalid}"}
            ).status_code
            == 401
        )
    with Session(engine) as db:
        db.get(models.User, users["inspector"].id).is_active = False
        db.commit()
    assert client.get("/api/v1/health", headers=actor).status_code == 401


def test_login_bounded_body_and_attempts(system, monkeypatch):
    client, _, _, _, _, _, _, _ = system
    monkeypatch.setattr(auth, "monotonic", lambda: 120.0)
    response = client.post(
        "/api/v1/auth/login", json={"username": "a" * 17000, "password": "x"}
    )
    assert response.status_code == 400
    for _ in range(10):
        assert (
            client.post(
                "/api/v1/auth/login", json={"username": "admin", "password": "x"}
            ).status_code
            == 401
        )
    response = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "x"}
    )
    assert response.status_code == 503
    assert response.headers["retry-after"] == "60"


def test_assignment_roles_snapshot_and_reference_photo(system):
    client, engine, users, campaign, room, asset, reference, password = system
    id, inspector = assigned(system)
    other = login(client, "other", password)
    reviewer = login(client, "reviewer", password)
    admin = login(client, "admin", password)
    body = assignment_request(campaign, room, users["inspector"])
    assert (
        client.post("/api/v1/assignments", headers=inspector, json=body).status_code
        == 403
    )
    bad_user = {**body, "user_id": str(users["reviewer"].id)}
    assert (
        client.post("/api/v1/assignments", headers=admin, json=bad_user).status_code
        == 422
    )
    assert client.get("/api/v1/assignments", headers=other).json() == []
    assert client.get("/api/v1/assignments", headers=reviewer).json() == []
    assert client.get("/api/v1/assignments", headers=inspector).json()[0]["id"] == id
    snapshot_path = f"/api/v1/assignments/{id}/snapshot"
    assert client.get(snapshot_path, headers=other).status_code == 403
    assert client.get(snapshot_path, headers=reviewer).status_code == 403
    snapshot_response = client.get(snapshot_path, headers=inspector)
    validate_response(snapshot_response, "assignments/{id}/snapshot")
    snapshot = snapshot_response.json()
    assert snapshot["assets"][0]["photo_ids"] == [str(reference.id)]
    assert snapshot["low_value_groups"][0]["expected_quantity"] == 8
    assert snapshot["challenge"]["issued_at_server"].endswith("Z")
    assert snapshot["challenge"]["valid_until"] > snapshot["challenge"]["valid_from"]
    with Session(engine) as db:
        db.get(models.Asset, asset.id).name = "Updated monitor"
        db.commit()
    assert client.get(snapshot_path, headers=inspector).json() == snapshot
    photo_path = f"/api/v1/photos/{reference.id}"
    assert client.get(photo_path, headers=inspector).content == png()
    assert client.get(photo_path, headers=other).status_code == 403
    assert client.get(f"/api/v1/photos/{uuid4()}", headers=inspector).status_code == 404
    assert (
        client.get(f"/api/v1/assignments/{id}/history", headers=other).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/assignments/{id}/history", headers=admin).json()["events"][
            0
        ]["event_type"]
        == "assignment_created"
    )


def test_capture_replay_original_and_audit(system):
    client, _, _, _, _, _, _, password = system
    assignment_id, actor = assigned(system)
    capture_id = uuid4()
    meta = {
        "captured_at_client": "2026-11-29T15:00:00+03:00",
        "latitude": 0,
        "longitude": 0,
        "accuracy_m": 5,
    }
    response = upload(client, actor, assignment_id, capture_id, **meta)
    assert response.status_code == 201, response.text
    validate_response(response, "captures")
    receipt = response.json()
    assert receipt["status"] == "completed"
    assert receipt["uniqueness"] == "unique"
    assert len(receipt["phash"]) == 16
    assert receipt["received_at_server"].endswith("Z")
    retry = upload(client, actor, assignment_id, capture_id, **meta)
    assert (retry.status_code, retry.json()) == (200, receipt)
    assert (
        upload(client, actor, assignment_id, capture_id, png("red"), **meta).status_code
        == 409
    )
    other = login(client, "other", password)
    assert upload(client, other, assignment_id, uuid4()).status_code == 403
    photo_path = f"/api/v1/photos/{receipt['id']}"
    original = client.get(photo_path, headers=actor)
    assert original.headers["content-type"] == "image/png"
    assert original.headers["cache-control"] == "no-store"
    assert original.content == png()
    assert client.get(photo_path, headers=other).status_code == 403
    assert (
        client.get("/api/v1/assignments", headers=actor).json()[0]["status"]
        == "in_progress"
    )
    history = client.get(
        f"/api/v1/assignments/{assignment_id}/history", headers=actor
    ).json()["events"]
    assert [event["event_type"] for event in history] == [
        "assignment_created",
        "capture_uploaded",
    ]
    assert history[-1]["payload"]["captured_at_client"] == "2026-11-29T12:00:00Z"


@pytest.mark.parametrize(
    ("metadata", "image", "mime", "status"),
    [
        ({"sha256": "0" * 64}, png(), "image/png", 422),
        ({"latitude": 0}, png(), "image/png", 422),
        ({"captured_at_client": "2026-11-29T12:00:00"}, png(), "image/png", 422),
        ({}, b"invalid", "image/png", 415),
        ({}, png(), "image/jpeg", 415),
    ],
)
def test_capture_validation(system, metadata, image, mime, status):
    client, engine, *_ = system
    assignment_id, actor = assigned(system)
    response = upload(client, actor, assignment_id, uuid4(), image, mime, **metadata)
    assert response.status_code == status, response.text
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(models.Capture)) == 0
        assert db.get(models.Assignment, UUID(assignment_id)).status == "assigned"


def test_chunked_capture_limit(system, monkeypatch):
    client, *_ = system
    _, actor = assigned(system)
    monkeypatch.setattr(captures, "MAX_MULTIPART_BYTES", 512)
    response = client.post(
        "/api/v1/captures",
        headers={**actor, "Content-Type": "multipart/form-data; boundary=abc"},
        content=iter([b"--abc\r\n", b"a" * 700]),
    )
    assert response.status_code == 413, response.text


def test_capture_rollback_after_storage_error(system, monkeypatch):
    client, engine, *_ = system
    assignment_id, actor = assigned(system)
    capture_id = uuid4()
    storage = client.app.state.captures.storage
    put = storage.put

    def fail_after_put(*args):
        put(*args)
        raise ApiError(503, "Simulated storage acknowledgement failure")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "put", fail_after_put)
        assert upload(client, actor, assignment_id, capture_id).status_code == 503
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(models.Capture)) == 0
        assert db.get(models.Assignment, UUID(assignment_id)).status == "assigned"
    assert upload(client, actor, assignment_id, capture_id).status_code == 201
    objects = storage.client.list_objects_v2(Bucket=storage.bucket, Prefix="captures/")
    assert objects["KeyCount"] == 1


def test_concurrent_capture_replays(system):
    client, engine, *_ = system
    assignment_id, actor = assigned(system)
    capture_id = uuid4()
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(
            pool.map(
                lambda _: upload(client, actor, assignment_id, capture_id), range(3)
            )
        )
    assert sorted(response.status_code for response in responses) == [200, 200, 201]
    assert len({response.json()["id"] for response in responses}) == 1
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(models.Capture)) == 1
        assert db.scalar(select(func.count()).select_from(models.AuditEvent)) == 2


def test_retry_after_submit(system):
    client, engine, *_ = system
    assignment_id, actor = assigned(system)
    capture_id = uuid4()
    assert upload(client, actor, assignment_id, capture_id).status_code == 201
    with Session(engine) as db:
        db.get(models.Assignment, UUID(assignment_id)).status = "submitted"
        db.commit()
    assert upload(client, actor, assignment_id, capture_id).status_code == 200
    assert upload(client, actor, assignment_id, uuid4()).status_code == 409


def test_scan_match_unknown_access_and_idempotency(system):
    client, engine, _, _, _, asset, _, password = system
    with Session(engine) as db:
        db.get(models.Asset, asset.id).serial_number = "0123456789012"
        db.commit()
    assignment_id, actor = assigned(system)
    path = "/api/v1/observations/scans"
    payload = {
        "assignment_id": assignment_id,
        "client_event_id": str(uuid4()),
        "created_at_client": "2026-11-29T12:00:00Z",
        "capture_id": None,
        "code": "TEST-1",
        "code_type": "qr",
    }

    other = login(client, "other", password)
    assert client.post(path, headers=other, json=payload).status_code == 403
    assert client.post(path, json=payload).status_code == 401
    assert (
        client.post(path, headers=actor, json={**payload, "code": " "}).status_code
        == 422
    )
    assert (
        client.post(
            path, headers=actor, json={**payload, "code_type": "ocr"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            path, headers=actor, json={**payload, "capture_id": str(uuid4())}
        ).status_code
        == 404
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: client.post(path, headers=actor, json=payload), range(2))
        )
    assert sorted(response.status_code for response in responses) == [200, 201]
    assert responses[0].json() == responses[1].json()
    for response in responses:
        validate_response(response, "observations/scans")
    receipt = responses[0].json()
    assert receipt["match_status"] == "matched"
    assert receipt["asset"]["name"] == "Original monitor"
    assert (
        client.post(
            path, headers=actor, json={**payload, "code": "changed"}
        ).status_code
        == 409
    )

    for code, status in (("0123456789012", "matched"), ("12345", "unknown")):
        response = client.post(
            path,
            headers=actor,
            json={
                **payload,
                "client_event_id": str(uuid4()),
                "code": code,
                "code_type": "barcode",
            },
        )
        assert response.status_code == 201
        assert response.json()["match_status"] == status
        assert (response.json()["asset"] is not None) == (status == "matched")
        validate_response(response, "observations/scans")
    history = client.get(
        f"/api/v1/assignments/{assignment_id}/history", headers=actor
    ).json()
    recorded = [
        event for event in history["events"] if event["event_type"] == "scan_recorded"
    ]
    assert len(recorded) == 3
    assert recorded[0]["id"] == receipt["id"]
    with Session(engine) as db:
        event = db.get(models.AuditEvent, UUID(receipt["id"]))
        assert event.payload["scan"]["code"] == "TEST-1"
        assert db.get(models.Assignment, UUID(assignment_id)).status == "in_progress"


def test_scan_ambiguous_snapshot_code(system):
    client, engine, _, _, _, asset, _, _ = system
    with Session(engine) as db:
        db.add(
            models.Asset(
                name="Second monitor",
                inventory_number="TEST-2",
                serial_number="TEST-1",
                category="monitor",
                room_id=asset.room_id,
                status="active",
            )
        )
        db.commit()
    assignment_id, actor = assigned(system)
    response = client.post(
        "/api/v1/observations/scans",
        headers=actor,
        json={
            "assignment_id": assignment_id,
            "client_event_id": str(uuid4()),
            "created_at_client": None,
            "capture_id": None,
            "code": "TEST-1",
            "code_type": "qr",
        },
    )
    assert response.status_code == 201
    assert response.json()["match_status"] == "ambiguous"
    assert response.json()["asset"] is None


def test_photo_uniqueness_uses_sha256_and_phash(system):
    client, _, _, _, _, _, _, _ = system
    assignment_id, actor = assigned(system)
    original = Image.frombytes("L", (64, 64), Random(1).randbytes(64 * 64))
    other = Image.frombytes("L", (64, 64), Random(2).randbytes(64 * 64))

    def encoded(image, level):
        output = BytesIO()
        image.save(output, format="PNG", compress_level=level)
        return output.getvalue()

    first = encoded(original, 1)
    recompressed = encoded(original, 9)
    assert first != recompressed
    for image, expected in (
        (first, "unique"),
        (first, "exact_duplicate"),
        (recompressed, "similar"),
        (encoded(other, 9), "unique"),
    ):
        response = upload(client, actor, assignment_id, uuid4(), image)
        assert response.status_code == 201
        assert response.json()["uniqueness"] == expected
        validate_response(response, "captures")


def test_admin_activity_reads_data_matrix_and_photos_with_access_and_search(system):
    client, _, _, _, _, _, _, password = system
    assignment_id, inspector = assigned(system)
    admin = login(client, "admin", password)
    reviewer = login(client, "reviewer", password)
    photo = upload(client, inspector, assignment_id, uuid4()).json()
    payload = {
        "assignment_id": assignment_id,
        "client_event_id": str(uuid4()),
        "created_at_client": "2026-11-29T12:00:00Z",
        "capture_id": photo["id"],
        "code": "TEST-1",
        "code_type": "datamatrix",
    }
    scan = client.post("/api/v1/observations/scans", headers=inspector, json=payload)
    assert scan.status_code == 201
    path = "/api/v1/admin/activity"
    assert client.get(path).status_code == 401
    for headers in (inspector, reviewer):
        response = client.get(path, headers=headers)
        assert response.status_code == 403
        validate_response(response, "admin/activity")
    assert client.get(path, headers=admin, params={"page": 0}).status_code == 422

    scans = client.get(path, params={"q": "INSPECTOR"}, headers=admin)
    assert scans.status_code == 200
    validate_response(scans, "admin/activity")
    data = scans.json()
    assert (data["scans"], data["matched"], data["photos"]) == (1, 1, 1)
    (row,) = data["items"]
    assert row["employee"] == "inspector" and row["id"] == scan.json()["id"]
    assert row["created_at_client"] == payload["created_at_client"]
    assert row["details"]["code_type"] == "datamatrix"
    assert row["details"]["asset"]["name"] == "Original monitor"
    assert (
        len(client.get(path, params={"q": "TEST-1"}, headers=admin).json()["items"])
        == 1
    )
    assert client.get(path, params={"q": "%"}, headers=admin).json()["items"] == []
    assert client.get(path, params={"page": 2}, headers=admin).json()["items"] == []

    photos = client.get(path, params={"kind": "photo"}, headers=admin)
    assert photos.status_code == 200
    validate_response(photos, "admin/activity")
    (row,) = photos.json()["items"]
    assert row["details"] == {
        "kind": "photo",
        "capture_id": photo["id"],
        "sha256": photo["sha256"],
        "phash": photo["phash"],
        "uniqueness": "unique",
    }
    assert client.get(f"/api/v1/photos/{photo['id']}", headers=admin).content == png()


def test_registry_and_findings(system):
    client, engine, _, _, room, asset, reference, password = system
    aid, inspector = assigned(system)
    editor, reader, other, admin = [
        login(client, name, password) for name in ("editor", "reader", "other", "admin")
    ]
    path = "/api/v1/admin/registry"
    url = f"{path}/{asset.id}"
    with Session(engine) as db:
        target = models.Room(
            building_id=room.building_id, floor=2, code="202", name="Lab"
        )
        db.add(target)
        db.commit()
        target_id = str(target.id)
    for actor in (reader, editor):
        assert client.get("/api/v1/assignments", headers=actor).json() == []
        for route in (
            "admin/activity",
            f"assignments/{aid}/history",
            f"assignments/{aid}/snapshot",
            f"photos/{reference.id}",
        ):
            assert client.get("/api/v1/" + route, headers=actor).status_code in (
                403,
                404,
            )
    assert client.get(path, headers=inspector).status_code == 403
    result = client.get(path, headers=reader)
    validate_response(result, "admin/registry")
    body = result.json()["assets"][0]
    del body["id"]
    body.update(room_id=target_id, name="New monitor")
    assert client.post(url, headers=reader, json=body).status_code == 403
    assert (
        client.post(
            url, headers=admin, json={**body, "room_id": str(uuid4())}
        ).status_code
        == 404
    )
    response = client.post(url, headers=editor, json=body)
    assert response.status_code == 200
    validate_response(response, "admin/registry/{id}")
    assert client.post(url, headers=editor, json=body).status_code == 409
    assert (
        client.post(
            url, headers=admin, json={**body, "version": 2, "name": "Renamed"}
        ).status_code
        == 200
    )
    registry = client.get(path, headers=reader).json()
    assert len(registry["movements"]) == 1
    assert registry["movements"][0]["from_room_id"] == str(room.id)
    snapshot = client.get(
        f"/api/v1/assignments/{aid}/snapshot", headers=inspector
    ).json()
    assert snapshot["assets"][0]["name"] == asset.name
    finding = {
        "assignment_id": aid,
        "client_event_id": str(uuid4()),
        "created_at_client": None,
        "capture_id": None,
        "asset_id": None,
        "kind": "extra",
        "comment": "Chair",
    }
    for actor in (other, editor, admin):
        assert (
            client.post("/api/v1/findings", headers=actor, json=finding).status_code
            == 403
        )
    for status in (201, 200):
        response = client.post("/api/v1/findings", headers=inspector, json=finding)
        assert response.status_code == status
        validate_response(response, "findings")
    assert (
        client.post(
            "/api/v1/findings",
            headers=inspector,
            json={**finding, "comment": "Changed"},
        ).status_code
        == 409
    )
    events = client.get(f"/api/v1/assignments/{aid}/history", headers=inspector).json()[
        "events"
    ]
    assert [
        e["payload"]["finding"] for e in events if e["event_type"] == "finding_recorded"
    ] == [finding]
