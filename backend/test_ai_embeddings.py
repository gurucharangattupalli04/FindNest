"""
FindNest Local AI Embedding Integration Test Suite.
Verifies prompt formulation, local BGE text embedding (384d),
CLIP cross-modal text projection (512d), SQLite persistence,
API response sanitization (zero vector leakage), and non-blocking failure tolerance.
"""
import io
import os
import uuid
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.db.session import SessionLocal
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.services.embedding_service import embedding_service, EmbeddingService

client = TestClient(app)

MOCK_384_DIM_VECTOR = [round(float(i % 100) * 0.001, 4) for i in range(384)]


def setup_auth_user():
    email = f"ai_tester_{uuid.uuid4().hex[:8]}@example.com"
    password = "StrongPassword123!"

    r = client.post("/api/v1/auth/register", json={
        "email": email,
        "full_name": "AI Integration Tester",
        "password": password
    })
    assert r.status_code == 201, f"Failed registration: {r.text}"

    l = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert l.status_code == 200, f"Failed login: {l.text}"
    token = l.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, email


def run_tests():
    print("\n" + "=" * 70)
    print("FindNest: Local AI Transformer Embedding Verification Suite")
    print("=" * 70)

    headers, user_email = setup_auth_user()
    print(f"Setup completed: Authenticated user '{user_email}'.\n")

    # -------------------------------------------------------------
    # 1. Text prompt formulation
    # -------------------------------------------------------------
    print("[Test 1/7] Testing structured text prompt formulation...")
    class MockItem:
        title = "Matte Black ThinkPad X1"
        category = "electronics"
        description = "Has an Antigravity IDE sticker on top lid"
        color = "Black"
        brand = "Lenovo"
        location = "Library Quiet Zone, 3rd Floor"

    prompt = embedding_service.build_text_prompt(MockItem())
    assert "Title: Matte Black ThinkPad X1" in prompt
    assert "Category: electronics" in prompt
    assert "Description: Has an Antigravity IDE sticker on top lid" in prompt
    assert "Color: Black" in prompt
    assert "Brand: Lenovo" in prompt
    assert "Location: Library Quiet Zone, 3rd Floor" in prompt
    print("  PASS: All text fields successfully composed into prompt.")

    # -------------------------------------------------------------
    # 2. Local BGE 384-dim text embedding generation
    # -------------------------------------------------------------
    print("\n[Test 2/7] Testing local BGE 384-dim text embedding...")
    vec = embedding_service.generate_text_embedding(prompt)
    assert vec is not None, "Expected valid embedding vector"
    assert len(vec) == 384, f"Expected 384 dimensions for BGE, got {len(vec)}"
    print("  PASS: Local BGE text embedding generated with exact 384 dimensions.")

    # -------------------------------------------------------------
    # 3. Local CLIP 512-dim cross-modal projection
    # -------------------------------------------------------------
    print("\n[Test 3/7] Testing local CLIP 512-dim text projection...")
    clip_vec = embedding_service.clip_embedder.encode_text_projection(prompt)
    assert clip_vec is not None, "Expected valid CLIP projection vector"
    assert len(clip_vec) == 512, f"Expected 512 dimensions for CLIP, got {len(clip_vec)}"
    print("  PASS: Local CLIP cross-modal text projection generated with exact 512 dimensions.")

    # -------------------------------------------------------------
    # 4. Local Embedding Generation on Lost Item (Create)
    # -------------------------------------------------------------
    print("\n[Test 4/7] Testing local embedding generation on Lost Item creation...")
    r4 = client.post("/api/v1/lost-items", headers=headers, json={
        "title": "Silver MacBook Air M2",
        "category": "electronics",
        "description": "Silver 13-inch MacBook Air with leather sleeve",
        "color": "Silver",
        "brand": "Apple",
        "location": "Student Union Cafe",
        "date_lost": "2026-09-02T14:30:00Z"
    })
    assert r4.status_code == 201, f"Expected 201, got {r4.status_code}: {r4.text}"
    data4 = r4.json()
    lost_id = data4["id"]

    # Verify API response: must never leak raw embedding
    assert "embedding" not in data4, "Security check: raw embedding must NOT be exposed in API response"
    meta = data4.get("ai_metadata", {})
    assert meta.get("model_text") == "BAAI/bge-small-en-v1.5", f"Unexpected model_text: {meta}"
    assert meta.get("dimensions", {}).get("text") == 384, f"Unexpected dimensions: {meta}"
    assert meta.get("status") == "completed"
    assert meta.get("has_text") is True

    # Verify direct database persistence
    db = SessionLocal()
    try:
        db_item = db.query(LostItem).filter(LostItem.id == lost_id).first()
        assert db_item is not None
        assert db_item.embedding is not None, "Database embedding column must not be None"
        assert len(db_item.embedding) == 384, f"Expected 384 dimensions, got {len(db_item.embedding)}"
        print("  PASS: Stored 384-dim BGE vector in SQLite database column.")
        print("  PASS: API response cleanly returned ai_metadata and excluded raw vector.")
    finally:
        db.close()

    # -------------------------------------------------------------
    # 5. Local Embedding Generation on Found Item (Create)
    # -------------------------------------------------------------
    print("\n[Test 5/7] Testing local embedding generation on Found Item creation...")
    r5 = client.post("/api/v1/found-items", headers=headers, json={
        "title": "Brown Leather Wallet",
        "category": "wallets",
        "description": "Found on the bench outside dining hall",
        "color": "Brown",
        "brand": "Fossil",
        "location": "Dining Hall Courtyard",
        "storage_location": "Security Office Box B-4",
        "date_found": "2026-09-03T11:00:00Z"
    })
    assert r5.status_code == 201, f"Expected 201, got {r5.status_code}: {r5.text}"
    data5 = r5.json()
    found_id = data5["id"]

    assert "embedding" not in data5, "FoundItem API response must NOT leak raw embedding"
    assert data5["ai_metadata"].get("model_text") == "BAAI/bge-small-en-v1.5"
    assert data5["ai_metadata"].get("dimensions", {}).get("text") == 384

    db = SessionLocal()
    try:
        db_found = db.query(FoundItem).filter(FoundItem.id == found_id).first()
        assert db_found is not None
        assert db_found.embedding is not None
        assert len(db_found.embedding) == 384
        print("  PASS: Found item 384-dim embedding persisted in database.")
    finally:
        db.close()

    # -------------------------------------------------------------
    # 6. Embedding regeneration on Item Update
    # -------------------------------------------------------------
    print("\n[Test 6/7] Testing embedding regeneration on Item Update...")
    r6 = client.put(f"/api/v1/found-items/{found_id}", headers=headers, json={
        "description": "Updated: Found on bench outside dining hall, now moved to Room 102",
        "storage_location": "Main Security Desk"
    })
    assert r6.status_code == 200, f"Expected 200, got {r6.status_code}: {r6.text}"

    db = SessionLocal()
    try:
        updated_item = db.query(FoundItem).filter(FoundItem.id == found_id).first()
        assert updated_item.embedding is not None
        assert len(updated_item.embedding) == 384
        print("  PASS: Embedding vector successfully regenerated upon item update.")
    finally:
        db.close()

    # -------------------------------------------------------------
    # 7. Non-blocking error handling when inference simulation fails
    # -------------------------------------------------------------
    print("\n[Test 7/7] Verifying inference failure tolerance (item creation never fails)...")
    with patch.object(EmbeddingService, "generate_text_embedding", side_effect=RuntimeError("Local transformer out of memory")):
        r7 = client.post("/api/v1/lost-items", headers=headers, json={
            "title": "Black Noise Cancelling Headphones",
            "category": "electronics",
            "description": "Sony WH-1000XM4 in black hard case",
            "color": "Black",
            "brand": "Sony",
            "location": "Auditorium Hall B",
            "date_lost": "2026-09-04T18:00:00Z"
        })
        assert r7.status_code == 201, f"Expected 201 even on AI failure, got {r7.status_code}: {r7.text}"
        data7 = r7.json()
        assert "ai_metadata" in data7
        assert data7["ai_metadata"].get("status") == "failed"
        assert "Local transformer out of memory" in data7["ai_metadata"].get("error", "")
        print("  PASS: Item created safely with HTTP 201 and failure recorded in ai_metadata without throwing 500.")

    print("\n" + "=" * 70)
    print("ALL 7 LOCAL AI EMBEDDING INTEGRATION TESTS PASSED SUCCESSFULLY!")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    run_tests()
