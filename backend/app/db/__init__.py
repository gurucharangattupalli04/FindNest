"""Database package for FindNest (Cloud Firestore backend)."""
from app.db.base import utc_now
from app.db.firebase import (
    check_firebase_connection,
    get_firebase_app,
    get_firestore_client,
    get_storage_bucket,
    next_id,
)
from app.db.session import get_db

__all__ = [
    "utc_now",
    "get_firebase_app",
    "get_firestore_client",
    "get_storage_bucket",
    "check_firebase_connection",
    "next_id",
    "get_db",
]
