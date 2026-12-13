import os
from datetime import timedelta
from functools import partial
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from services.assignment_service.src.service.assignment_service import AssignmentService
from services.auth_service.src.service.auth_service import PASSWORD_HASHER
from shared.config import database_url
from shared.time import utc_now

from .models import Asset, Assignment, Building, Campaign, LowValueGroup, Room, User
from .schemas import CreateAssignment
from .schemas import User as Actor
from .uow import UnitOfWork


def demo_id(name: str):
    return uuid5(NAMESPACE_URL, f"inventory-photoverify.local/demo/{name}")


def main() -> None:
    accounts = {
        "demo-admin": ("admin", os.environ["DEMO_ADMIN_PASSWORD"]),
        "demo-inspector": ("inspector", os.environ["DEMO_INSPECTOR_PASSWORD"]),
        "demo-other": ("inspector", os.environ["DEMO_OTHER_PASSWORD"]),
        "demo-reviewer": ("reviewer", os.environ["DEMO_REVIEWER_PASSWORD"]),
    }
    for suffix in ("reader", "editor"):
        password = os.getenv(f"DEMO_REGISTRY_{suffix.upper()}_PASSWORD")
        if password:
            accounts[f"demo-{suffix}"] = (f"registry_{suffix}", password)
    if len({password for _, password in accounts.values()}) != len(accounts) or any(
        len(password) < 16 for _, password in accounts.values()
    ):
        raise ValueError(
            "Demo accounts require distinct passwords of at least 16 characters"
        )
    engine = create_engine(database_url(), hide_parameters=True)
    uow_factory = partial(UnitOfWork, sessionmaker(engine, expire_on_commit=False))
    try:
        with uow_factory() as uow:
            db = uow.session
            for username, (role, password) in accounts.items():
                if db.get(User, demo_id(username)) is None:
                    db.add(
                        User(
                            id=demo_id(username),
                            username=username,
                            role=role,
                            password_hash=PASSWORD_HASHER.hash(password),
                        )
                    )
            if db.get(Building, demo_id("building")) is None:
                db.add(
                    Building(
                        id=demo_id("building"),
                        address="Учебный адрес",
                        name="Демокорпус",
                    )
                )
                db.flush()
            room_id = demo_id("room")
            if db.get(Room, room_id) is None:
                db.add(
                    Room(
                        id=room_id,
                        building_id=demo_id("building"),
                        floor=1,
                        code="101",
                        name="Учебная",
                    )
                )
                db.flush()
            if db.get(Room, demo_id("second-room")) is None:
                db.add(
                    Room(
                        id=demo_id("second-room"),
                        building_id=demo_id("building"),
                        floor=1,
                        code="102",
                        name="Лаборатория",
                    )
                )
                db.flush()
            for category, name in (("monitor", "Монитор"), ("computer", "Компьютер")):
                if db.get(Asset, demo_id(category)) is None:
                    db.add(
                        Asset(
                            id=demo_id(category),
                            inventory_number=f"DEMO-{category.upper()}",
                            category=category,
                            name=name,
                            room_id=room_id,
                            status="active",
                        )
                    )
            if db.get(LowValueGroup, demo_id("chairs")) is None:
                db.add(
                    LowValueGroup(
                        id=demo_id("chairs"),
                        room_id=room_id,
                        category="chair",
                        name="Стулья",
                        expected_quantity=8,
                        unit="шт.",
                    )
                )
            campaign_id = demo_id("campaign")
            if db.get(Campaign, campaign_id) is None:
                db.add(
                    Campaign(
                        id=campaign_id,
                        name="Демонстрационный обход",
                        status="active",
                        starts_at=utc_now() - timedelta(minutes=1),
                    )
                )
            actor = Actor.model_validate(db.get(User, demo_id("demo-admin")))
            inspector_id = demo_id("demo-inspector")
            assignment = db.scalar(
                select(Assignment)
                .where(
                    Assignment.campaign_id == campaign_id,
                    Assignment.room_id == room_id,
                    Assignment.user_id == inspector_id,
                )
                .limit(1)
            )
            uow.commit()
        if assignment is None:
            AssignmentService(uow_factory).create(
                actor,
                CreateAssignment(
                    campaign_id=campaign_id,
                    room_id=room_id,
                    user_id=inspector_id,
                ),
            )
        print("Demo registry and assignment are ready.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
