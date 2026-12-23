"""
Firebase Admin SDK initialization and Cloud Firestore client for FindNest.
Shares a single Firebase Admin app across Cloud Firestore and Firebase Storage.
"""
import logging
import os
from pathlib import Path
from typing import Optional

from app.core.config import BACKEND_DIR, settings

logger = logging.getLogger(__name__)

_firebase_app = None
_firestore_client = None


def _resolve_credentials_path(raw_path: Optional[str]) -> Optional[Path]:
    """Resolves a configured Firebase credentials path relative to BACKEND_DIR if needed."""
    if not raw_path or not raw_path.strip():
        return None
    p = Path(raw_path.strip().strip('"').strip("'"))
    if not p.is_absolute():
        candidate = (BACKEND_DIR / p).resolve()
        if candidate.exists():
            return candidate
    return p.resolve()


def get_firebase_app():
    """
    Initializes (once) and returns the Firebase Admin app instance.
    Raises RuntimeError if FIREBASE_CREDENTIALS_PATH is missing or invalid.
    """
    global _firebase_app
    if _firebase_app is not None:
        return _firebase_app

    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        _firebase_app = firebase_admin.get_app()
        return _firebase_app

    cred_path = _resolve_credentials_path(settings.FIREBASE_CREDENTIALS_PATH)
    if not cred_path or not cred_path.exists():
        raise RuntimeError(
            "Firebase credentials not found. Set FIREBASE_CREDENTIALS_PATH in backend/.env "
            f"to a valid service account JSON file (current value: {settings.FIREBASE_CREDENTIALS_PATH!r})."
        )

    options = {}
    if settings.FIREBASE_STORAGE_BUCKET:
        options["storageBucket"] = settings.FIREBASE_STORAGE_BUCKET.strip()

    cred = credentials.Certificate(str(cred_path))
    _firebase_app = firebase_admin.initialize_app(cred, options or None)
    logger.info("Firebase Admin SDK initialized (bucket=%s).", settings.FIREBASE_STORAGE_BUCKET)
    return _firebase_app


def get_firestore_client():
    """Returns the singleton Cloud Firestore client."""
    global _firestore_client
    if _firestore_client is not None:
        return _firestore_client

    from firebase_admin import firestore

    app = get_firebase_app()
    _firestore_client = firestore.client(app=app)
    logger.info("Cloud Firestore client initialized.")
    return _firestore_client


def get_storage_bucket():
    """Returns the configured Firebase Storage bucket, or None if not configured."""
    from firebase_admin import storage

    app = get_firebase_app()
    bucket_name = (settings.FIREBASE_STORAGE_BUCKET or "").strip()
    if bucket_name:
        return storage.bucket(bucket_name, app=app)
    return storage.bucket(app=app)


def check_firebase_connection() -> str:
    """Checks live Cloud Firestore connectivity."""
    try:
        client = get_firestore_client()
        # Lightweight single-document read to confirm connectivity & credentials
        client.collection("_health").document("ping").get()
        return "connected"
    except Exception as exc:
        logger.warning("Firebase Firestore health check failed: %s", exc)
        return "disconnected"


def next_id(client, collection_name: str) -> int:
    """
    Atomically increments and returns the next integer ID for a Firestore collection
    using a transaction on `_counters/{collection_name}`.
    """
    from google.cloud import firestore as gcp_firestore

    counter_ref = client.collection("_counters").document(collection_name)

    @gcp_firestore.transactional
    def _increment(transaction):
        snapshot = counter_ref.get(transaction=transaction)
        current = snapshot.to_dict().get("value", 0) if snapshot.exists else 0
        nxt = int(current) + 1
        transaction.set(counter_ref, {"value": nxt})
        return nxt

    return _increment(client.transaction())
