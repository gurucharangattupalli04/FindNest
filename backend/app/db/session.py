"""
Firestore database dependency provider for FastAPI routes.
Replaces the legacy SQLAlchemy PostgreSQL/SQLite session.
"""
from typing import Generator
from app.db.firebase import get_firestore_client


def get_db() -> Generator:
    """
    FastAPI dependency yielding the Cloud Firestore client.
    """
    yield get_firestore_client()
