"""
Common database helpers for FindNest (Cloud Firestore backend).
"""
from datetime import datetime, timezone


def utc_now() -> datetime:
    """Returns the current UTC timezone-aware datetime."""
    return datetime.now(timezone.utc)
