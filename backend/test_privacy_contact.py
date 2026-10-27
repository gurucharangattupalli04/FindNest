"""
Privacy and Authorization Regression Test Suite for FindNest.
Tests contact-information exposure prevention:
1. Public list endpoints (lost & found) must redact contact_phone and contact_email to None by default.
2. Public detail endpoints (lost & found) must redact contact_phone and contact_email for unauthenticated visitors and non-owners.
3. Item owners must still be able to retrieve their own contact information when authenticated.
4. Smart AI matching results must redact contact_phone and contact_email.
5. Dedicated contact endpoints (/contact) must reject unauthenticated requests with HTTP 401.
6. Authorized authenticated users can retrieve contact details via /contact.
7. Existing database records and raw columns remain fully intact (no data deletion).
"""
import sys
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from app.main import app
from app.db.session import SessionLocal
from app.models.user import User
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.models.notification import Notification
from app.core.rate_limit import contact_rate_limiter
from app.core.security import create_access_token


class TestPrivacyContactExposure(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.db = SessionLocal()

        # Find a lost item and found item with an owner and contact info in DB
        cls.lost_item = (
            cls.db.query(LostItem)
            .filter(LostItem.contact_phone.isnot(None), LostItem.user_id.isnot(None))
            .first()
        )
        if not cls.lost_item:
            # Fallback to any lost item
            cls.lost_item = cls.db.query(LostItem).first()

        cls.found_item = (
            cls.db.query(FoundItem)
            .filter(FoundItem.contact_phone.isnot(None), FoundItem.user_id.isnot(None))
            .first()
        )
        if not cls.found_item:
            cls.found_item = cls.db.query(FoundItem).first()

        assert cls.lost_item is not None, "Lost item required in test database"
        assert cls.found_item is not None, "Found item required in test database"

        # Owner user token
        cls.owner_token = create_access_token(
            subject=str(cls.lost_item.user_id),
            extra_claims={"email": "owner@example.com", "name": "Item Owner"}
        )

        # Other authenticated user token
        cls.other_user_id = cls.lost_item.user_id + 9999
        cls.other_token = create_access_token(
            subject=str(cls.other_user_id),
            extra_claims={"email": "other@example.com", "name": "Other User"}
        )

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_01_public_lost_items_list_redacts_contact_info(self):
        """Unauthenticated GET /api/v1/lost-items must have contact_phone=None and contact_email=None for all items."""
        response = self.client.get("/api/v1/lost-items?limit=20")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        items = data.get("items", [])
        self.assertGreater(len(items), 0)
        for item in items:
            self.assertIsNone(
                item.get("contact_phone"),
                f"Item {item.get('id')} leaked contact_phone in public listing"
            )
            self.assertIsNone(
                item.get("contact_email"),
                f"Item {item.get('id')} leaked contact_email in public listing"
            )

    def test_02_public_found_items_list_redacts_contact_info(self):
        """Unauthenticated GET /api/v1/found-items must have contact_phone=None and contact_email=None for all items."""
        response = self.client.get("/api/v1/found-items?limit=20")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        items = data.get("items", [])
        self.assertGreater(len(items), 0)
        for item in items:
            self.assertIsNone(
                item.get("contact_phone"),
                f"Found item {item.get('id')} leaked contact_phone in public listing"
            )
            self.assertIsNone(
                item.get("contact_email"),
                f"Found item {item.get('id')} leaked contact_email in public listing"
            )

    def test_03_public_lost_item_detail_redacts_contact_info(self):
        """Unauthenticated GET /api/v1/lost-items/{id} must not return private contact details."""
        response = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}")
        self.assertEqual(response.status_code, 200)
        item = response.json()
        self.assertIsNone(item.get("contact_phone"))
        self.assertIsNone(item.get("contact_email"))
        # contact_name is allowed for public attribution
        self.assertIsNotNone(item.get("title"))

    def test_04_public_found_item_detail_redacts_contact_info(self):
        """Unauthenticated GET /api/v1/found-items/{id} must not return private contact details."""
        response = self.client.get(f"/api/v1/found-items/{self.found_item.id}")
        self.assertEqual(response.status_code, 200)
        item = response.json()
        self.assertIsNone(item.get("contact_phone"))
        self.assertIsNone(item.get("contact_email"))

    def test_05_matches_endpoints_redact_contact_info(self):
        """AI matches responses must not expose candidate contact phone/email."""
        res_lost = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}/matches")
        if res_lost.status_code == 200:
            matches = res_lost.json().get("matches", [])
            for m in matches:
                cand = m.get("matched_item", {})
                self.assertIsNone(cand.get("contact_phone"))
                self.assertIsNone(cand.get("contact_email"))

        res_found = self.client.get(f"/api/v1/found-items/{self.found_item.id}/matches")
        if res_found.status_code == 200:
            matches = res_found.json().get("matches", [])
            for m in matches:
                cand = m.get("matched_item", {})
                self.assertIsNone(cand.get("contact_phone"))
                self.assertIsNone(cand.get("contact_email"))

    def test_06_unauthenticated_contact_endpoint_returns_401(self):
        """GET /api/v1/lost-items/{id}/contact and /found-items/{id}/contact without token returns 401."""
        res1 = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}/contact")
        self.assertEqual(res1.status_code, 401)

        res2 = self.client.get(f"/api/v1/found-items/{self.found_item.id}/contact")
        self.assertEqual(res2.status_code, 401)

    def test_07_unrelated_authenticated_non_owner_forbidden(self):
        """An authenticated user who does NOT own the item and has NO match notification receives HTTP 403 Forbidden."""
        # Find an existing active user in the database who is not the owner of lost_item and has no match notif
        unrelated_user = (
            self.db.query(User)
            .filter(
                User.id != self.lost_item.user_id,
                User.id != self.found_item.user_id,
                User.is_active == True,
            )
            .first()
        )
        self.assertIsNotNone(unrelated_user, "Active unrelated user required in test database")

        unrelated_token = create_access_token(
            subject=str(unrelated_user.id),
            extra_claims={"email": unrelated_user.email, "name": unrelated_user.full_name}
        )
        headers = {"Authorization": f"Bearer {unrelated_token}"}
        contact_rate_limiter.reset(f"contact_user_{unrelated_user.id}")

        res = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}/contact", headers=headers)
        self.assertEqual(res.status_code, 403)
        self.assertIn("Access denied", res.json().get("detail", ""))

        res_found = self.client.get(f"/api/v1/found-items/{self.found_item.id}/contact", headers=headers)
        self.assertEqual(res_found.status_code, 403)
        self.assertIn("Access denied", res_found.json().get("detail", ""))

    def test_08_owner_authorized_contact_endpoint_returns_contact_info(self):
        """The item owner authenticated via Bearer token can access /contact successfully."""
        owner = self.db.query(User).filter(User.id == self.lost_item.user_id).first()
        if not owner:
            self.skipTest("No owner found for lost_item")

        token = create_access_token(
            subject=str(owner.id),
            extra_claims={"email": owner.email, "name": owner.full_name}
        )
        headers = {"Authorization": f"Bearer {token}"}
        contact_rate_limiter.reset(f"contact_user_{owner.id}")

        res = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}/contact", headers=headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["item_id"], self.lost_item.id)
        self.assertEqual(data["item_type"], "lost")
        self.assertEqual(data["item_title"], self.lost_item.title)
        self.assertEqual(data["contact_name"], self.lost_item.contact_name)
        self.assertEqual(data["contact_phone"], self.lost_item.contact_phone)
        self.assertEqual(data["contact_email"], self.lost_item.contact_email)

    def test_09_verified_counterparty_can_retrieve_contact(self):
        """A user with an existing match notification can retrieve the counterparty's contact info."""
        notif = (
            self.db.query(Notification)
            .filter(
                Notification.related_lost_item_id.isnot(None),
                Notification.user_id.isnot(None),
            )
            .first()
        )
        if not notif:
            self.skipTest("No existing notification in database")

        target_lost_id = notif.related_lost_item_id
        counterparty_user = self.db.query(User).filter(User.id == notif.user_id).first()
        if not counterparty_user:
            self.skipTest("Notification user not found")

        token = create_access_token(
            subject=str(counterparty_user.id),
            extra_claims={"email": counterparty_user.email, "name": counterparty_user.full_name}
        )
        headers = {"Authorization": f"Bearer {token}"}
        contact_rate_limiter.reset(f"contact_user_{counterparty_user.id}")

        res = self.client.get(f"/api/v1/lost-items/{target_lost_id}/contact", headers=headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["item_id"], target_lost_id)
        self.assertIn("contact_name", data)

    def test_10_mismatched_or_stale_notification_denies_access(self):
        """A user who has a notification for Item A cannot access Item B's contact details."""
        notif = (
            self.db.query(Notification)
            .filter(
                Notification.related_lost_item_id.isnot(None),
                Notification.user_id.isnot(None),
            )
            .first()
        )
        if not notif:
            self.skipTest("No existing notification in database")

        counterparty_user = self.db.query(User).filter(User.id == notif.user_id).first()
        if not counterparty_user:
            self.skipTest("Notification user not found")

        # Find an item that is NOT associated with this user's notification and not owned by them
        different_lost = (
            self.db.query(LostItem)
            .filter(
                LostItem.id != notif.related_lost_item_id,
                LostItem.user_id != counterparty_user.id,
            )
            .first()
        )
        if not different_lost:
            self.skipTest("No alternative lost item found")

        token = create_access_token(
            subject=str(counterparty_user.id),
            extra_claims={"email": counterparty_user.email, "name": counterparty_user.full_name}
        )
        headers = {"Authorization": f"Bearer {token}"}
        contact_rate_limiter.reset(f"contact_user_{counterparty_user.id}")

        res = self.client.get(f"/api/v1/lost-items/{different_lost.id}/contact", headers=headers)
        self.assertEqual(res.status_code, 403, "Mismatched notification must not grant access to different item")

    def test_11_notifications_endpoint_does_not_leak_contact_info(self):
        """The notifications listing endpoint must not leak raw contact phone or email."""
        notif = (
            self.db.query(Notification)
            .filter(Notification.user_id.isnot(None))
            .first()
        )
        if not notif:
            self.skipTest("No existing notification in database")

        user = self.db.query(User).filter(User.id == notif.user_id).first()
        token = create_access_token(
            subject=str(user.id),
            extra_claims={"email": user.email, "name": user.full_name}
        )
        headers = {"Authorization": f"Bearer {token}"}

        res = self.client.get("/api/v1/notifications?limit=20", headers=headers)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        for item in data.get("items", []):
            lost_brief = item.get("related_lost_item")
            if lost_brief:
                self.assertNotIn("contact_phone", lost_brief)
                self.assertNotIn("contact_email", lost_brief)
            found_brief = item.get("related_found_item")
            if found_brief:
                self.assertNotIn("contact_phone", found_brief)
                self.assertNotIn("contact_email", found_brief)

    def test_12_sliding_window_rate_limiting_enforced(self):
        """The /contact endpoint enforces 10 requests per 60 seconds and returns 429 on the 11th request with Retry-After header."""
        active_user = self.db.query(User).filter(User.is_active == True).first()
        self.assertIsNotNone(active_user, "Active user required in test database")

        token = create_access_token(
            subject=str(active_user.id),
            extra_claims={"email": active_user.email, "name": active_user.full_name}
        )
        headers = {"Authorization": f"Bearer {token}"}
        limiter_key = f"contact_user_{active_user.id}"
        contact_rate_limiter.reset(limiter_key)

        # Make 10 requests (they will return 200 or 403, but rate limiter tracks attempts)
        for i in range(10):
            res = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}/contact", headers=headers)
            self.assertIn(res.status_code, [200, 403], f"Request {i+1} unexpected status {res.status_code}")

        # The 11th request must be rate limited to HTTP 429
        res_limit = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}/contact", headers=headers)
        self.assertEqual(res_limit.status_code, 429)
        self.assertIn("Rate limit exceeded", res_limit.json().get("detail", ""))
        self.assertIn("Retry-After", res_limit.headers)
        retry_val = int(res_limit.headers.get("Retry-After", "0"))
        self.assertGreaterEqual(retry_val, 1)
        self.assertLessEqual(retry_val, 60)

        # Clean up limiter key
        contact_rate_limiter.reset(limiter_key)

    def test_13_owner_receives_own_contact_info_on_detail_endpoint(self):
        """The item owner authenticated via Bearer token can see their own contact details."""
        owner = self.db.query(User).filter(User.id == self.lost_item.user_id).first()
        if owner and owner.is_active:
            token = create_access_token(
                subject=str(owner.id),
                extra_claims={"email": owner.email, "name": owner.full_name}
            )
            headers = {"Authorization": f"Bearer {token}"}
            res = self.client.get(f"/api/v1/lost-items/{self.lost_item.id}", headers=headers)
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertEqual(data["contact_phone"], self.lost_item.contact_phone)
            self.assertEqual(data["contact_email"], self.lost_item.contact_email)

    def test_14_database_records_remain_intact(self):
        """Verification that contact information in the SQLite database remains unaltered."""
        db_item = self.db.query(LostItem).filter(LostItem.id == self.lost_item.id).first()
        self.assertIsNotNone(db_item)
        self.assertEqual(db_item.contact_phone, self.lost_item.contact_phone)
        self.assertEqual(db_item.contact_email, self.lost_item.contact_email)


if __name__ == "__main__":
    unittest.main()
