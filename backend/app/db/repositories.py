"""
Cloud Firestore repositories for FindNest.
Encapsulates all CRUD, filtering, pagination, deduplication, and hydration logic.
"""
from typing import Any, List, Optional, Tuple
from app.db.base import utc_now
from app.db.firebase import next_id
from app.models.enums import ItemCategory, ItemStatus
from app.models.found_item import FoundItem
from app.models.lost_item import LostItem
from app.models.notification import Notification
from app.models.user import User

USERS_COLLECTION = "users"
LOST_ITEMS_COLLECTION = "lost_items"
FOUND_ITEMS_COLLECTION = "found_items"
NOTIFICATIONS_COLLECTION = "notifications"


def _enum_val(val: Any) -> str:
    return val.value if hasattr(val, "value") else str(val)


def _matches_substring(haystack: Optional[str], needle: str) -> bool:
    return bool(haystack) and needle in haystack.lower()


# ---------------------------------------------------------------------------
# User Repository
# ---------------------------------------------------------------------------
class UserRepository:
    def get_by_id(self, db, user_id: int) -> Optional[User]:
        snap = db.collection(USERS_COLLECTION).document(str(user_id)).get()
        if not snap.exists:
            return None
        return User.from_dict(snap.to_dict())

    def get_by_email(self, db, email: str) -> Optional[User]:
        normalized = email.lower().strip()
        docs = db.collection(USERS_COLLECTION).where("email", "==", normalized).limit(1).stream()
        for doc in docs:
            return User.from_dict(doc.to_dict())
        return None

    def create(
        self,
        db,
        *,
        email: str,
        full_name: Optional[str],
        phone_number: Optional[str],
        hashed_password: str,
        is_active: bool = True,
        is_verified: bool = False,
    ) -> User:
        now = utc_now()
        uid = next_id(db, USERS_COLLECTION)
        user = User(
            id=uid,
            email=email.lower().strip(),
            full_name=full_name,
            phone_number=phone_number,
            hashed_password=hashed_password,
            is_active=is_active,
            is_verified=is_verified,
            created_at=now,
            updated_at=now,
        )
        db.collection(USERS_COLLECTION).document(str(uid)).set(user.to_dict())
        return user


# ---------------------------------------------------------------------------
# LostItem Repository
# ---------------------------------------------------------------------------
class LostItemRepository:
    def get_by_id(self, db, item_id: int) -> Optional[LostItem]:
        snap = db.collection(LOST_ITEMS_COLLECTION).document(str(item_id)).get()
        if not snap.exists:
            return None
        return LostItem.from_dict(snap.to_dict())

    def list_active(self, db) -> List[LostItem]:
        docs = (
            db.collection(LOST_ITEMS_COLLECTION)
            .where("status", "==", ItemStatus.ACTIVE.value)
            .stream()
        )
        return [LostItem.from_dict(d.to_dict()) for d in docs]

    def list_items(
        self,
        db,
        *,
        search: Optional[str] = None,
        category: Optional[ItemCategory] = None,
        location: Optional[str] = None,
        status: Optional[ItemStatus] = None,
        user_id: Optional[int] = None,
        page: int = 1,
        limit: int = 20,
    ) -> Tuple[List[LostItem], int]:
        ref = db.collection(LOST_ITEMS_COLLECTION)
        if category is not None:
            ref = ref.where("category", "==", _enum_val(category))
        if status is not None:
            ref = ref.where("status", "==", _enum_val(status))
        if user_id is not None:
            ref = ref.where("user_id", "==", int(user_id))

        items = [LostItem.from_dict(d.to_dict()) for d in ref.stream()]

        if search and search.strip():
            needle = search.strip().lower()
            items = [
                i for i in items
                if (
                    _matches_substring(i.title, needle)
                    or _matches_substring(i.description, needle)
                    or _matches_substring(i.brand, needle)
                    or _matches_substring(i.color, needle)
                    or _matches_substring(i.location, needle)
                )
            ]

        if location and location.strip():
            loc_needle = location.strip().lower()
            items = [i for i in items if _matches_substring(i.location, loc_needle)]

        items.sort(key=lambda i: (i.created_at, i.id), reverse=True)
        total = len(items)
        start = (page - 1) * limit
        return items[start:start + limit], total

    def create(self, db, item: LostItem) -> LostItem:
        now = utc_now()
        item.id = next_id(db, LOST_ITEMS_COLLECTION)
        item.created_at = now
        item.updated_at = now
        db.collection(LOST_ITEMS_COLLECTION).document(str(item.id)).set(item.to_dict())
        return item

    def save(self, db, item: LostItem) -> LostItem:
        item.updated_at = utc_now()
        db.collection(LOST_ITEMS_COLLECTION).document(str(item.id)).set(item.to_dict())
        return item

    def delete(self, db, item_id: int) -> None:
        db.collection(LOST_ITEMS_COLLECTION).document(str(item_id)).delete()


# ---------------------------------------------------------------------------
# FoundItem Repository
# ---------------------------------------------------------------------------
class FoundItemRepository:
    def get_by_id(self, db, item_id: int) -> Optional[FoundItem]:
        snap = db.collection(FOUND_ITEMS_COLLECTION).document(str(item_id)).get()
        if not snap.exists:
            return None
        return FoundItem.from_dict(snap.to_dict())

    def list_active(self, db) -> List[FoundItem]:
        docs = (
            db.collection(FOUND_ITEMS_COLLECTION)
            .where("status", "==", ItemStatus.ACTIVE.value)
            .stream()
        )
        return [FoundItem.from_dict(d.to_dict()) for d in docs]

    def list_items(
        self,
        db,
        *,
        search: Optional[str] = None,
        category: Optional[ItemCategory] = None,
        location: Optional[str] = None,
        status: Optional[ItemStatus] = None,
        user_id: Optional[int] = None,
        page: int = 1,
        limit: int = 20,
    ) -> Tuple[List[FoundItem], int]:
        ref = db.collection(FOUND_ITEMS_COLLECTION)
        if category is not None:
            ref = ref.where("category", "==", _enum_val(category))
        if status is not None:
            ref = ref.where("status", "==", _enum_val(status))
        if user_id is not None:
            ref = ref.where("user_id", "==", int(user_id))

        items = [FoundItem.from_dict(d.to_dict()) for d in ref.stream()]

        if search and search.strip():
            needle = search.strip().lower()
            items = [
                i for i in items
                if (
                    _matches_substring(i.title, needle)
                    or _matches_substring(i.description, needle)
                    or _matches_substring(i.brand, needle)
                    or _matches_substring(i.color, needle)
                    or _matches_substring(i.location, needle)
                    or _matches_substring(i.storage_location, needle)
                )
            ]

        if location and location.strip():
            loc_needle = location.strip().lower()
            items = [i for i in items if _matches_substring(i.location, loc_needle)]

        items.sort(key=lambda i: (i.created_at, i.id), reverse=True)
        total = len(items)
        start = (page - 1) * limit
        return items[start:start + limit], total

    def create(self, db, item: FoundItem) -> FoundItem:
        now = utc_now()
        item.id = next_id(db, FOUND_ITEMS_COLLECTION)
        item.created_at = now
        item.updated_at = now
        db.collection(FOUND_ITEMS_COLLECTION).document(str(item.id)).set(item.to_dict())
        return item

    def save(self, db, item: FoundItem) -> FoundItem:
        item.updated_at = utc_now()
        db.collection(FOUND_ITEMS_COLLECTION).document(str(item.id)).set(item.to_dict())
        return item

    def delete(self, db, item_id: int) -> None:
        db.collection(FOUND_ITEMS_COLLECTION).document(str(item_id)).delete()


# ---------------------------------------------------------------------------
# Notification Repository
# ---------------------------------------------------------------------------
class NotificationRepository:
    def _hydrate(self, db, notif: Notification) -> Notification:
        if notif.related_lost_item_id is not None:
            notif.lost_item = lost_item_repo.get_by_id(db, notif.related_lost_item_id)
        if notif.related_found_item_id is not None:
            notif.found_item = found_item_repo.get_by_id(db, notif.related_found_item_id)
        return notif

    def get_by_id(self, db, notification_id: int, user_id: Optional[int] = None, hydrate: bool = True) -> Optional[Notification]:
        snap = db.collection(NOTIFICATIONS_COLLECTION).document(str(notification_id)).get()
        if not snap.exists:
            return None
        notif = Notification.from_dict(snap.to_dict())
        if user_id is not None and notif.user_id != int(user_id):
            return None
        return self._hydrate(db, notif) if hydrate else notif

    def find_by_pair(self, db, user_id: int, lost_item_id: int, found_item_id: int) -> Optional[Notification]:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("user_id", "==", int(user_id))
            .where("related_lost_item_id", "==", int(lost_item_id))
            .where("related_found_item_id", "==", int(found_item_id))
            .limit(1)
            .stream()
        )
        for doc in docs:
            return Notification.from_dict(doc.to_dict())
        return None

    def has_smart_match_for_lost(self, db, user_id: int, lost_item_id: int) -> bool:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("user_id", "==", int(user_id))
            .where("related_lost_item_id", "==", int(lost_item_id))
            .where("notification_type", "==", "smart_match")
            .limit(1)
            .stream()
        )
        return any(True for _ in docs)

    def has_smart_match_for_found(self, db, user_id: int, found_item_id: int) -> bool:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("user_id", "==", int(user_id))
            .where("related_found_item_id", "==", int(found_item_id))
            .where("notification_type", "==", "smart_match")
            .limit(1)
            .stream()
        )
        return any(True for _ in docs)

    def list_for_user(
        self,
        db,
        user_id: int,
        *,
        unread_only: bool = False,
        page: int = 1,
        limit: int = 20,
    ) -> Tuple[List[Notification], int, int]:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("user_id", "==", int(user_id))
            .stream()
        )
        all_notifs = [Notification.from_dict(d.to_dict()) for d in docs]
        unread_count = sum(1 for n in all_notifs if not n.is_read)

        filtered = [n for n in all_notifs if not n.is_read] if unread_only else all_notifs
        filtered.sort(key=lambda n: (n.created_at, n.id), reverse=True)
        total = len(filtered)
        start = (page - 1) * limit
        page_items = [self._hydrate(db, n) for n in filtered[start:start + limit]]
        return page_items, total, unread_count

    def count_unread(self, db, user_id: int) -> int:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("user_id", "==", int(user_id))
            .where("is_read", "==", False)
            .stream()
        )
        return sum(1 for _ in docs)

    def create(self, db, notif: Notification) -> Notification:
        now = utc_now()
        notif.id = next_id(db, NOTIFICATIONS_COLLECTION)
        notif.created_at = now
        notif.updated_at = now
        db.collection(NOTIFICATIONS_COLLECTION).document(str(notif.id)).set(notif.to_dict())
        return notif

    def save(self, db, notif: Notification) -> Notification:
        notif.updated_at = utc_now()
        db.collection(NOTIFICATIONS_COLLECTION).document(str(notif.id)).set(notif.to_dict())
        return notif

    def mark_all_read(self, db, user_id: int) -> int:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("user_id", "==", int(user_id))
            .where("is_read", "==", False)
            .stream()
        )
        count = 0
        now = utc_now()
        for doc in docs:
            doc.reference.update({"is_read": True, "updated_at": now})
            count += 1
        return count

    def nullify_lost_item(self, db, lost_item_id: int) -> None:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("related_lost_item_id", "==", int(lost_item_id))
            .stream()
        )
        now = utc_now()
        for doc in docs:
            doc.reference.update({"related_lost_item_id": None, "updated_at": now})

    def nullify_found_item(self, db, found_item_id: int) -> None:
        docs = (
            db.collection(NOTIFICATIONS_COLLECTION)
            .where("related_found_item_id", "==", int(found_item_id))
            .stream()
        )
        now = utc_now()
        for doc in docs:
            doc.reference.update({"related_found_item_id": None, "updated_at": now})


user_repo = UserRepository()
lost_item_repo = LostItemRepository()
found_item_repo = FoundItemRepository()
notification_repo = NotificationRepository()
