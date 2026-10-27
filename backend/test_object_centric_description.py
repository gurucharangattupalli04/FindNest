"""
Automated Test Suite for Object-Centric Description Generation in FindNest.

Verifies:
1. User's specific scenario:
   - Black OnePlus earbuds in open dark gray charging case held by hand against a wall.
   - Mentions earbuds, case, visible ONEPLUS logo, and noticeable scratches on the case.
   - Excludes hands, wall, room, background, furniture, camera angles, lighting.
   - Does NOT invent an unconfirmed exact model (e.g., OnePlus Buds Pro 2) or cracks.
   - Produces 2-4 concise, natural, non-repetitive sentences.
2. Multiple additional objects across categories:
   - Smartphone held in hand against a wall with cracks.
   - Keys on a wooden table.
   - Leather wallet on a counter.
   - Backpack in a room.
   - Low-res device with no hallucinated brand/model.
3. Strict distinction between scratches vs. cracks (never claim cracks when only scratches exist).
4. End-to-end API verification on /api/v1/caption/analyze and /api/v1/caption/generate.
"""
import io
import os
import re
import sys
import unittest
from PIL import Image, ImageDraw

# Add backend directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__))))

from fastapi.testclient import TestClient
from app.main import app
from app.services.object_description_service import (
    object_description_service,
    FORBIDDEN_SCENE_TERMS,
)
from app.services.item_attribute_service import item_attribute_service

client = TestClient(app)


def create_blank_image(width=400, height=400, bg_color=(240, 240, 240)):
    return Image.new("RGB", (width, height), bg_color)


def image_to_bytes(img: Image.Image, format="PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=format)
    return buf.getvalue()


class TestObjectCentricDescription(unittest.TestCase):

    def _assert_no_forbidden_words(self, text: str):
        """Asserts that no forbidden scene words appear in the text."""
        text_lower = text.lower()
        for forbidden in FORBIDDEN_SCENE_TERMS:
            pattern = rf"\b{re.escape(forbidden)}\b"
            self.assertIsNone(
                re.search(pattern, text_lower),
                f"Forbidden scene term '{forbidden}' found in description: '{text}'"
            )

    def _assert_sentence_count(self, text: str, min_s=2, max_s=4):
        """Asserts that description contains between min_s and max_s sentences."""
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        self.assertGreaterEqual(
            len(sentences),
            min_s,
            f"Description has fewer than {min_s} sentences ({len(sentences)}): '{text}'"
        )
        self.assertLessEqual(
            len(sentences),
            max_s,
            f"Description has more than {max_s} sentences ({len(sentences)}): '{text}'"
        )

    # -------------------------------------------------------------------------
    # Test 1: User's exact scenario - OnePlus Earbuds in Case held against wall
    # -------------------------------------------------------------------------
    def test_01_user_oneplus_earbuds_case_scenario(self):
        """
        User Test Case:
        - Black OnePlus earbuds in open dark gray charging case held by hand against a wall.
        - Must mention earbuds, case, visible ONEPLUS logo, and noticeable scratches on the case.
        - Must NOT mention hands, wall, room, background.
        - Must NOT claim an exact model (e.g. OnePlus Buds Pro) or cracks.
        - Must be 2-4 sentences.
        """
        raw_caption = (
            "A person's hand is holding an open dark gray charging case with black OnePlus earbuds inside against a white wall. "
            "The background shows a plain painted wall."
        )

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="electronics",
            primary_color="Black",
            secondary_color="Dark Gray",
            case_color="Dark Gray",
            brand="OnePlus",
            model="Not identifiable from this image",
            visible_damage=["Noticeable surface scratches on casing/exterior"],
            visible_features=["In-ear silicone tips", "Charging case"],
            visible_text=["ONEPLUS"],
            ocr_labels=["ONEPLUS"],
            title="OnePlus Earbuds in Charging Case",
        )

        print(f"\n[Test 1 OnePlus Output]:\n{desc}\n")

        desc_lower = desc.lower()

        # 1. Required elements
        self.assertIn("earbud", desc_lower, "Must mention earbuds")
        self.assertIn("case", desc_lower, "Must mention case")
        self.assertIn("oneplus logo", desc_lower, "Must mention visible ONEPLUS logo")
        self.assertIn("scratch", desc_lower, "Must mention noticeable scratches on the case")

        # 2. Excluded elements (scene, background, hands, walls)
        self._assert_no_forbidden_words(desc)

        # 3. No hallucinated cracks or exact model
        self.assertNotIn("crack", desc_lower, "Must NOT claim cracks when only scratches exist")
        self.assertNotIn("buds pro", desc_lower, "Must NOT invent an exact model name")
        self.assertNotIn("nord", desc_lower, "Must NOT invent an exact model name")

        # 4. Sentence length: 2-4 sentences
        self._assert_sentence_count(desc, min_s=2, max_s=4)

    # -------------------------------------------------------------------------
    # Test 2: Smartphone held in hand against wall with cracks
    # -------------------------------------------------------------------------
    def test_02_smartphone_held_in_hand_with_cracks(self):
        """Smartphone held in hand against wall with cracked screen."""
        raw_caption = (
            "A hand holding a black smartphone with a shattered glass screen in front of a living room wall. "
            "The lighting is soft from an overhead lamp."
        )

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="electronics",
            primary_color="Black",
            brand="Apple",
            model="Not identifiable from this image",
            visible_damage=["Visible crack or fracture marks"],
            visible_features=["Rear camera module with visible lens", "Glass front display"],
            visible_text=["Apple"],
            ocr_labels=["Apple"],
            title="Black Smartphone with Cracked Screen",
        )

        print(f"[Test 2 Smartphone Output]:\n{desc}\n")

        desc_lower = desc.lower()
        self.assertTrue("phone" in desc_lower or "smartphone" in desc_lower)
        self.assertIn("apple", desc_lower)
        self.assertIn("crack", desc_lower)
        self._assert_no_forbidden_words(desc)
        self._assert_sentence_count(desc, min_s=2, max_s=4)

    # -------------------------------------------------------------------------
    # Test 3: Keys on a wooden desk/table
    # -------------------------------------------------------------------------
    def test_03_keys_on_wooden_table(self):
        """Keys resting on a wooden table in an office room."""
        raw_caption = (
            "A bunch of silver keys with a black fob resting on a wooden desk. "
            "In the background is a modern office room."
        )

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="keys",
            primary_color="Silver / Gray",
            secondary_color="Black",
            brand="Unknown",
            model="Not identifiable from this image",
            visible_damage=[],
            visible_features=["Split-metal keyring with multiple keys and fob"],
            visible_text=[],
            ocr_labels=[],
            title="Bunch of Keys",
        )

        print(f"[Test 3 Keys Output]:\n{desc}\n")

        desc_lower = desc.lower()
        self.assertIn("key", desc_lower)
        self._assert_no_forbidden_words(desc)
        self._assert_sentence_count(desc, min_s=2, max_s=4)

    # -------------------------------------------------------------------------
    # Test 4: Leather wallet on a marble counter
    # -------------------------------------------------------------------------
    def test_04_wallet_on_counter(self):
        """Leather wallet placed on a kitchen counter."""
        raw_caption = (
            "A brown leather bifold wallet lying on a white marble counter. "
            "The photo angle is a high perspective."
        )

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="wallets",
            primary_color="Brown",
            brand="Bellroy",
            model="Not identifiable from this image",
            visible_damage=[],
            visible_features=["Textured leather exterior with visible perimeter stitching", "Bifold folding design"],
            visible_text=["Bellroy"],
            ocr_labels=["Bellroy"],
            title="Brown Leather Wallet",
        )

        print(f"[Test 4 Wallet Output]:\n{desc}\n")

        desc_lower = desc.lower()
        self.assertIn("wallet", desc_lower)
        self.assertIn("leather", desc_lower)
        self.assertIn("bellroy", desc_lower)
        self._assert_no_forbidden_words(desc)
        self._assert_sentence_count(desc, min_s=2, max_s=4)

    # -------------------------------------------------------------------------
    # Test 5: Backpack in a cluttered room
    # -------------------------------------------------------------------------
    def test_05_backpack_in_cluttered_room(self):
        """Backpack leaning against a chair in a messy bedroom."""
        raw_caption = (
            "A black travel backpack leaning against a chair in a bedroom with wooden floor. "
            "The background shows furniture and carpet."
        )

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="bags",
            primary_color="Black",
            brand="Nike",
            model="Not identifiable from this image",
            visible_damage=[],
            visible_features=["Adjustable shoulder straps", "Exterior front pocket / compartment with zipper"],
            visible_text=["Nike"],
            ocr_labels=["Nike"],
            title="Black Backpack",
        )

        print(f"[Test 5 Backpack Output]:\n{desc}\n")

        desc_lower = desc.lower()
        self.assertIn("backpack", desc_lower)
        self.assertIn("nike", desc_lower)
        self._assert_no_forbidden_words(desc)
        self._assert_sentence_count(desc, min_s=2, max_s=4)

    # -------------------------------------------------------------------------
    # Test 6: Low-resolution unidentified device (Zero Hallucination)
    # -------------------------------------------------------------------------
    def test_06_low_res_zero_hallucinations(self):
        """Low resolution device: verify no invented brand, model, or cracks."""
        raw_caption = "A small electronic device photographed against a surface."

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="electronics",
            primary_color="Unknown",
            brand="Unknown",
            model="Not identifiable from this image",
            visible_damage=[],
            visible_features=[],
            visible_text=[],
            ocr_labels=[],
            title="Electronic Device",
        )

        print(f"[Test 6 Low-Res Output]:\n{desc}\n")

        desc_lower = desc.lower()
        # Ensure zero hallucinated brands
        for b in ["apple", "samsung", "oneplus", "sony", "google", "xiaomi", "redmi"]:
            self.assertNotIn(b, desc_lower, f"Hallucinated brand '{b}' in low-res output")
        # Ensure zero hallucinated damage
        self.assertNotIn("crack", desc_lower)
        self.assertNotIn("scratch", desc_lower)
        self._assert_no_forbidden_words(desc)
        self._assert_sentence_count(desc, min_s=2, max_s=4)

    # -------------------------------------------------------------------------
    # Test 7: Scratches vs Cracks distinction
    # -------------------------------------------------------------------------
    def test_07_scratches_vs_cracks_distinction(self):
        """Ensure scratches are described as scratches, not cracks, and vice-versa."""
        # Case A: Scratches only
        desc_scratch = object_description_service.synthesize_object_description(
            base_caption="A black phone case.",
            category="electronics",
            primary_color="Black",
            brand="Unknown",
            visible_damage=["Noticeable surface scratches on casing/exterior"],
            title="Phone Case",
        )
        self.assertIn("scratch", desc_scratch.lower())
        self.assertNotIn("crack", desc_scratch.lower())

        # Case B: Cracks only
        desc_crack = object_description_service.synthesize_object_description(
            base_caption="A smartphone with damaged display.",
            category="electronics",
            primary_color="Black",
            brand="Unknown",
            visible_damage=["Visible crack or fracture marks"],
            title="Smartphone",
        )
        self.assertIn("crack", desc_crack.lower())
        self.assertNotIn("scratch", desc_crack.lower())

    # -------------------------------------------------------------------------
    # Test 8: End-to-end API Caption & Description Endpoint
    # -------------------------------------------------------------------------
    def test_08_api_endpoint_object_centric_output(self):
        """Tests /api/v1/caption/analyze HTTP response to confirm strict object focus."""
        img = create_blank_image(450, 450, (235, 235, 235))
        draw = ImageDraw.Draw(img)
        # Charging case
        draw.rounded_rectangle([120, 100, 330, 320], radius=30, fill=(45, 45, 50), outline=(80, 80, 85), width=3)
        # Earbuds
        draw.ellipse([150, 140, 210, 210], fill=(15, 15, 15))
        draw.ellipse([240, 140, 300, 210], fill=(15, 15, 15))
        # Visible logo
        draw.text((180, 260), "ONEPLUS", fill=(210, 210, 210))
        # Scratch mark on case
        draw.line([(140, 290), (200, 305)], fill=(120, 120, 120), width=2)

        img_bytes = image_to_bytes(img)
        files = {"file": ("earbuds.png", img_bytes, "image/png")}
        data = {"title": "OnePlus Earbuds in Charging Case"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200, resp.text)
        res = resp.json()

        self.assertTrue(res["success"])
        desc = res["description"]
        print(f"[Test 8 API End-to-End Output]:\n{desc}\n")

        self._assert_no_forbidden_words(desc)
        self._assert_sentence_count(desc, min_s=2, max_s=4)
        self.assertIn("OnePlus", res["brand"])

    # -------------------------------------------------------------------------
    # Test 9: ASUS TUF Gaming Laptop Scenario
    # -------------------------------------------------------------------------
    def test_09_asus_tuf_gaming_laptop_scenario(self):
        """
        ASUS TUF Gaming Laptop Scenario:
        - Prioritizes ASUS TUF Gaming laptop, dark-colored body, blue illuminated keyboard.
        - Mentions processor and GPU branding, with advertised specs as visible printed claims.
        - Does NOT invent scratches or cracks.
        - Produces 2 connected sentences, ~30-50 words.
        """
        raw_caption = (
            "The image is of a black laptop. The laptop is open and the screen is black. "
            "On the screen of the laptop is yellow and white text that says 'ASUS TUF GAMING'. "
            "Underneath the black laptop is a blue and white keyboard. The background of the image is white."
        )
        ocr_labels = [
            "ASUS TUF GAMING",
            "AMD Ryan 78445HS Processor",
            "NDAGE-Force RTXGraphics",
            "Equipped with RX3050 GPU",
            "Supports Up to 664GB RAM"
        ]

        desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption,
            category="electronics",
            primary_color="Dark Gray / Black",
            brand="Asus",
            model="TUF Gaming",
            visible_damage=[],
            visible_features=["Illuminated keyboard with blue backlighting"],
            visible_text=ocr_labels,
            ocr_labels=ocr_labels,
            title="ASUS TUF Gaming Laptop",
        )

        print(f"[Test 9 Laptop Output]:\n{desc}\n")

        desc_lower = desc.lower()
        words = desc.split()

        # 1. Required prioritizing elements
        self.assertIn("laptop", desc_lower)
        self.assertIn("asus tuf gaming", desc_lower)
        self.assertIn("keyboard", desc_lower)
        self.assertIn("blue", desc_lower)
        self.assertIn("ryzen", desc_lower)
        self.assertIn("geforce", desc_lower)
        self.assertIn("printed marketing claims", desc_lower)
        self.assertIn("rtx 3050", desc_lower)

        # 2. Excluded scene elements & zero hallucinated damage
        self._assert_no_forbidden_words(desc)
        self.assertNotIn("scratch", desc_lower)
        self.assertNotIn("crack", desc_lower)

        # 3. Sentence count: 2 sentences, ~30-50 words
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", desc) if s.strip()]
        self.assertEqual(len(sentences), 2, f"Expected 2 sentences, got {len(sentences)}")
        self.assertGreaterEqual(len(words), 30, f"Expected >= 30 words, got {len(words)}")
        self.assertLessEqual(len(words), 52, f"Expected <= 52 words, got {len(words)}")


if __name__ == "__main__":
    unittest.main()

