from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Asset, AssetPhoto, Campaign, LowValueGroup, Room, User


class RegistryRepository:
    def __init__(self, session: Session):
        self.session = session

    def user(self, id: UUID) -> User | None:
        return self.session.get(User, id)

    def user_by_name(self, username: str) -> User | None:
        return self.session.scalar(select(User).where(User.username == username))

    def room(self, id: UUID) -> Room | None:
        return self.session.get(Room, id)

    def campaign(self, id: UUID) -> Campaign | None:
        return self.session.get(Campaign, id)

    def assets(self, room_id: UUID) -> list[Asset]:
        return list(
            self.session.scalars(
                select(Asset)
                .where(Asset.room_id == room_id)
                .order_by(Asset.inventory_number)
            )
        )

    def groups(self, room_id: UUID) -> list[LowValueGroup]:
        return list(
            self.session.scalars(
                select(LowValueGroup)
                .where(LowValueGroup.room_id == room_id)
                .order_by(LowValueGroup.id)
            )
        )

    def photos(self, asset_ids: list[UUID]) -> list[AssetPhoto]:
        return list(
            self.session.scalars(
                select(AssetPhoto)
                .where(AssetPhoto.asset_id.in_(asset_ids))
                .order_by(AssetPhoto.id)
            )
        )

    def photo(self, id: UUID) -> AssetPhoto | None:
        return self.session.get(AssetPhoto, id)
