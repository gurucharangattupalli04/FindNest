"""
Firebase Admin SDK initialization and Cloud Firestore client for FindNest.
Shares a single Firebase Admin app across Cloud Firestore and Firebase Storage.
"""
import json
import logging
import os
from pathlib import Path
from typing import Optional

from app.core.config import BACKEND_DIR, settings

logger = logging.getLogger(__name__)

_firebase_app = None
_firestore_client = None


def _resolve_credentials_path(raw_path: Optional[str]) -> Optional[Path]:
    """Resolves a Firebase service account JSON path across local and Render secret locations."""
    candidates = []
    if raw_path and raw_path.strip():
        p = Path(raw_path.strip().strip('"').strip("'"))
        if p.is_absolute():
            candidates.append(p)
        else:
            candidates.append((BACKEND_DIR / p).resolve())
            candidates.append(p.resolve())
    # Common defaults for local dev and Render Secret Files
    candidates.append(Path("/etc/secrets/firebase-key.json"))
    candidates.append((BACKEND_DIR / "firebase-key.json").resolve())

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def get_firebase_app():
    """
    Initializes (once) and returns the Firebase Admin app instance.
    Supports FIREBASE_CREDENTIALS_JSON env var or a service account JSON file path.
    """
    global _firebase_app
    if _firebase_app is not None:
        return _firebase_app

    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        _firebase_app = firebase_admin.get_app()
        return _firebase_app

    options = {}
    if settings.FIREBASE_STORAGE_BUCKET:
        options["storageBucket"] = settings.FIREBASE_STORAGE_BUCKET.strip()

    cred_json = os.environ.get("FIREBASE_CREDENTIALS_JSON", "").strip()
    if cred_json:
        cred = credentials.Certificate(json.loads(cred_json))
        logger.info("Firebase Admin SDK initializing from FIREBASE_CREDENTIALS_JSON env var.")
    else:
        cred_path = _resolve_credentials_path(settings.FIREBASE_CREDENTIALS_PATH)
        if not cred_path:
            raise RuntimeError(
                "Firebase credentials not found. Checked FIREBASE_CREDENTIALS_PATH="
                f"{settings.FIREBASE_CREDENTIALS_PATH!r}, /etc/secrets/firebase-key.json, "
                f"and {BACKEND_DIR / 'firebase-key.json'}."
            )
        cred = credentials.Certificate(str(cred_path))
        logger.info("Firebase Admin SDK initializing from file: %s", cred_path)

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
