"""
FoundItem domain model for FindNest (stored in Cloud Firestore `found_items` collection).
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from app.db.base import utc_now
from app.models.enums import ItemCategory, ItemStatus


def _parse_dt(val: Any) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str):
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return utc_now()


def _enum_val(val: Any) -> str:
    return val.value if hasattr(val, "value") else str(val)


@dataclass
class FoundItem:
    id: int
    title: str
    category: ItemCategory
    description: str
    location: str
    date_found: datetime
    storage_location: Optional[str] = None
    color: Optional[str] = None
    brand: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    contact_name: Optional[str] = None
    contact_phone: Optional[str] = None
    contact_email: Optional[str] = None
    image_url: Optional[str] = None
    image_storage_path: Optional[str] = None
    status: ItemStatus = ItemStatus.ACTIVE
    is_featured: bool = False
    ai_metadata: Optional[dict] = None
    embedding: Optional[List[float]] = None
    user_id: Optional[int] = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    @property
    def item_name(self) -> str:
        return self.title

    @item_name.setter
    def item_name(self, value: str) -> None:
        self.title = value

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "category": _enum_val(self.category),
            "description": self.description,
            "color": self.color,
            "brand": self.brand,
            "location": self.location,
            "storage_location": self.storage_location,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "date_found": self.date_found,
            "contact_name": self.contact_name,
            "contact_phone": self.contact_phone,
            "contact_email": self.contact_email,
            "image_url": self.image_url,
            "image_storage_path": self.image_storage_path,
            "status": _enum_val(self.status),
            "is_featured": self.is_featured,
            "ai_metadata": self.ai_metadata,
            "embedding": self.embedding,
            "user_id": self.user_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FoundItem":
        cat_raw = data.get("category", ItemCategory.OTHER.value)
        stat_raw = data.get("status", ItemStatus.ACTIVE.value)
        return cls(
            id=int(data["id"]),
            title=data["title"],
            category=cat_raw if isinstance(cat_raw, ItemCategory) else ItemCategory(cat_raw),
            description=data.get("description", ""),
            color=data.get("color"),
            brand=data.get("brand"),
            location=data.get("location", ""),
            storage_location=data.get("storage_location"),
            latitude=data.get("latitude"),
            longitude=data.get("longitude"),
            date_found=_parse_dt(data.get("date_found")),
            contact_name=data.get("contact_name"),
            contact_phone=data.get("contact_phone"),
            contact_email=data.get("contact_email"),
            image_url=data.get("image_url"),
            image_storage_path=data.get("image_storage_path"),
            status=stat_raw if isinstance(stat_raw, ItemStatus) else ItemStatus(stat_raw),
            is_featured=bool(data.get("is_featured", False)),
            ai_metadata=data.get("ai_metadata"),
            embedding=data.get("embedding"),
            user_id=int(data["user_id"]) if data.get("user_id") is not None else None,
            created_at=_parse_dt(data.get("created_at")),
            updated_at=_parse_dt(data.get("updated_at")),
        )

    def __repr__(self) -> str:
        return f"<FoundItem id={self.id} title='{self.title}' category='{self.category}' status='{self.status}'>"
