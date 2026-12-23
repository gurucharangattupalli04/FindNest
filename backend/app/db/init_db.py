"""
Database initialization helper for FindNest (Cloud Firestore backend).
Cloud Firestore is schemaless, so this verifies live connectivity on startup.
"""
import logging
from app.db.firebase import get_firestore_client

logger = logging.getLogger(__name__)


def init_db() -> None:
    """Verifies Cloud Firestore connectivity on application startup."""
    client = get_firestore_client()
    client.collection("_health").document("ping").get()
    logger.info("Connected to Cloud Firestore successfully.")
