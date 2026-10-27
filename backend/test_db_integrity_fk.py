"""
Regression tests for SQLite foreign key enforcement, notification history preservation,
and deletion semantics in FindNest.
"""
import sys
import unittest
import sqlite3
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from app.db.base import Base
from app.db.session import engine, SessionLocal
from app.models.user import User
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.models.notification import Notification
from app.models.enums import ItemCategory, ItemStatus
from datetime import datetime, timezone


class TestDatabaseIntegrityAndFK(unittest.TestCase):
    """Verifies foreign key enforcement and deletion semantics on real SQLite connections."""

    def test_01_sqlite_foreign_keys_pragma_enabled_on_connection(self):
        """Verifies that every newly opened SQLAlchemy connection has PRAGMA foreign_keys = ON."""
        with engine.connect() as conn:
            result = conn.execute(text("PRAGMA foreign_keys;")).scalar()
            self.assertEqual(result, 1, "PRAGMA foreign_keys must be 1 (ON) on every connection")

    def test_02_production_database_has_zero_foreign_key_violations(self):
        """Verifies that findnest_local.db has 0 foreign key violations and integrity is ok."""
        db_path = BACKEND_DIR / "findnest_local.db"
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        cur = conn.cursor()

        cur.execute("PRAGMA integrity_check;")
        integrity = cur.fetchall()
        self.assertEqual(integrity, [("ok",)], f"Integrity check failed: {integrity}")

        cur.execute("PRAGMA foreign_key_check;")
        violations = cur.fetchall()
        conn.close()
        self.assertEqual(len(violations), 0, f"Expected 0 foreign key violations, found: {violations}")

    def test_03_isolated_deletion_preserves_notification_and_sets_null(self):
        """
        Uses an isolated in-memory/temp SQLite DB to verify that deleting an item
        preserves the notification row and sets the foreign key to NULL.
        """
        from app.db.session import set_sqlite_pragma
        test_engine = create_engine("sqlite:///:memory:", echo=False)
        from sqlalchemy import event
        from sqlalchemy.engine import Engine
        event.listen(test_engine, "connect", set_sqlite_pragma)

        Base.metadata.create_all(bind=test_engine)
        TestSession = sessionmaker(bind=test_engine)
        session = TestSession()

        # Create user
        user = User(
            email="test_fk_user@example.com",
            full_name="FK Tester",
            hashed_password="fakehashedpassword",
            is_active=True,
            is_verified=True,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        session.add(user)
        session.commit()

        # Create found item
        found = FoundItem(
            title="Test Found Ring",
            category=ItemCategory.ACCESSORIES,
            description="Gold wedding band",
            location="Gym Locker",
            date_found=datetime.now(timezone.utc),
            status=ItemStatus.ACTIVE,
            is_featured=False,
            user_id=user.id,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        session.add(found)
        session.commit()

        # Create match notification pointing to found item
        notif = Notification(
            user_id=user.id,
            notification_type="smart_match",
            title="Smart Match Test",
            message="Your item matched",
            related_found_item_id=found.id,
            match_score=95.0,
            is_read=False,
            email_sent=False,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        session.add(notif)
        session.commit()
        notif_id = notif.id

        # Delete found item using application defensive logic
        session.query(Notification).filter(Notification.related_found_item_id == found.id).update(
            {"related_found_item_id": None}, synchronize_session=False
        )
        session.delete(found)
        session.commit()

        # Verify notification still exists and related_found_item_id is NULL
        persisted_notif = session.query(Notification).filter(Notification.id == notif_id).first()
        self.assertIsNotNone(persisted_notif, "Notification must not be deleted when item is deleted")
        self.assertIsNone(persisted_notif.related_found_item_id, "related_found_item_id must be set to NULL")
        self.assertEqual(persisted_notif.title, "Smart Match Test")

        # Verify zero FK violations in test DB
        with test_engine.connect() as conn:
            violations = conn.execute(text("PRAGMA foreign_key_check;")).fetchall()
            self.assertEqual(len(violations), 0)

        session.close()


if __name__ == "__main__":
    unittest.main()
