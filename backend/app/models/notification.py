"""
Notification domain model for FindNest (stored in Cloud Firestore `notifications` collection).
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional, TYPE_CHECKING
from app.db.base import utc_now

if TYPE_CHECKING:
    from app.models.lost_item import LostItem
    from app.models.found_item import FoundItem


def _parse_dt(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str):
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


@dataclass
class Notification:
    id: int
    user_id: int
    title: str
    message: str
    match_score: float
    notification_type: str = "smart_match"
    related_lost_item_id: Optional[int] = None
    related_found_item_id: Optional[int] = None
    is_read: bool = False
    email_sent: bool = False
    email_sent_at: Optional[datetime] = None
    email_error: Optional[str] = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    # Hydrated relationships (never persisted directly to Firestore)
    lost_item: Optional["LostItem"] = None
    found_item: Optional["FoundItem"] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "notification_type": self.notification_type,
            "title": self.title,
            "message": self.message,
            "related_lost_item_id": self.related_lost_item_id,
            "related_found_item_id": self.related_found_item_id,
            "match_score": self.match_score,
            "is_read": self.is_read,
            "email_sent": self.email_sent,
            "email_sent_at": self.email_sent_at,
            "email_error": self.email_error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Notification":
        return cls(
            id=int(data["id"]),
            user_id=int(data["user_id"]),
            notification_type=data.get("notification_type", "smart_match"),
            title=data["title"],
            message=data["message"],
            related_lost_item_id=(
                int(data["related_lost_item_id"])
                if data.get("related_lost_item_id") is not None
                else None
            ),
            related_found_item_id=(
                int(data["related_found_item_id"])
                if data.get("related_found_item_id") is not None
                else None
            ),
            match_score=float(data.get("match_score", 0.0)),
            is_read=bool(data.get("is_read", False)),
            email_sent=bool(data.get("email_sent", False)),
            email_sent_at=_parse_dt(data.get("email_sent_at")),
            email_error=data.get("email_error"),
            created_at=_parse_dt(data.get("created_at")) or utc_now(),
            updated_at=_parse_dt(data.get("updated_at")) or utc_now(),
        )

    def __repr__(self) -> str:
        return (
            f"<Notification id={self.id} user_id={self.user_id} "
            f"type={self.notification_type} score={self.match_score} is_read={self.is_read}>"
        )
