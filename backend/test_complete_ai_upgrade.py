"""
Comprehensive automated test suite for FindNest AI Image Identification Upgrade.
Verifies all 12 scenarios specified in project requirements:
 1. Smartphone with visible brand logo
 2. Phone with protective case
 3. Phone with visible scratches / cracked screen
 4. Small earbuds (detection + manual crop fallback)
 5. Bunch of keys
 6. Wallet among other objects (title disambiguation)
 7. Backpack in cluttered scene
 8. Multiple candidate objects disambiguation
 9. Title-image mismatch warning
 10. Low-resolution image with obscured logo (uncertainty handling)
 11. Three-photo synthesis (Full + Brand + Damage)
 12. Smart matching ranking with multi-signal AI metadata
"""

import io
import os
import sys
import unittest
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Set backend app path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__))))

from fastapi.testclient import TestClient
from app.main import app
from app.services.object_localization_service import object_localization_service
from app.services.item_attribute_service import item_attribute_service
from app.services.matching_service import matching_service
from app.schemas.caption import CropBox
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.models.enums import ItemCategory, ItemStatus
from datetime import datetime, timezone

client = TestClient(app)


def create_blank_image(width=400, height=400, bg_color=(240, 240, 240)):
    return Image.new("RGB", (width, height), bg_color)


def image_to_bytes(img: Image.Image, format="PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=format)
    return buf.getvalue()


class TestCompleteAIUpgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        print("\n=======================================================")
        print("  FINDNEST COMPLETE AI UPGRADE VERIFICATION SUITE")
        print("=======================================================\n")

    # -----------------------------------------------------------------
    # Scenario 1: Smartphone with visible brand logo
    # -----------------------------------------------------------------
    def test_01_smartphone_with_visible_brand_logo(self):
        print("Scenario 1: Testing smartphone with visible brand logo...")
        img = create_blank_image(500, 500, (230, 230, 230))
        draw = ImageDraw.Draw(img)
        # Phone body (black rounded rect)
        draw.rounded_rectangle([150, 80, 350, 420], radius=24, fill=(20, 20, 20), outline=(80, 80, 80), width=3)
        # Brand text
        draw.text((220, 320), "APPLE", fill=(220, 220, 220))
        # Camera module
        draw.rounded_rectangle([165, 95, 235, 175], radius=12, fill=(40, 40, 40))
        draw.ellipse([175, 105, 195, 125], fill=(10, 10, 10))
        draw.ellipse([205, 140, 225, 160], fill=(10, 10, 10))

        img_bytes = image_to_bytes(img)
        files = {"file": ("phone_apple.png", img_bytes, "image/png")}
        data = {"title": "Black iPhone with Apple Logo"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200, resp.text)
        res = resp.json()

        self.assertTrue(res["success"])
        self.assertEqual(res["item_category"], "electronics")
        self.assertIn("Black", res["primary_color"])
        self.assertEqual(res["brand"], "Apple")
        self.assertIn("lens", " ".join(res["visible_features"]).lower())
        self.assertIn("Apple", res["description"])
        print(f" -> Brand: {res['brand']}, Desc: {res['description'][:80]}...")

    # -----------------------------------------------------------------
    # Scenario 2: Phone with protective case
    # -----------------------------------------------------------------
    def test_02_phone_with_protective_case(self):
        print("Scenario 2: Testing phone with protective case...")
        img = create_blank_image(500, 500, (240, 240, 240))
        draw = ImageDraw.Draw(img)
        # Red outer case
        draw.rounded_rectangle([140, 70, 360, 430], radius=28, fill=(210, 30, 40), outline=(150, 20, 30), width=4)
        # Camera cutout revealing blue phone body
        draw.rounded_rectangle([160, 90, 240, 170], radius=10, fill=(30, 80, 190))
        draw.ellipse([175, 105, 195, 125], fill=(10, 10, 10))
        # Screen opening
        draw.rounded_rectangle([160, 185, 340, 410], radius=16, fill=(15, 15, 20))

        img_bytes = image_to_bytes(img)
        files = {"file": ("phone_case.png", img_bytes, "image/png")}
        data = {"title": "Smartphone in Red Case"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertTrue(res["success"])
        self.assertIn("Red", res["case_color"])
        self.assertIn("case", " ".join(res["visible_features"]).lower())
        print(f" -> Case Color: {res['case_color']}, Primary Color: {res['primary_color']}")

    # -----------------------------------------------------------------
    # Scenario 3: Phone with visible scratches / cracked screen
    # -----------------------------------------------------------------
    def test_03_phone_with_scratches_and_cracks(self):
        print("Scenario 3: Testing phone with cracks and scratches...")
        img = create_blank_image(500, 500, (230, 230, 230))
        draw = ImageDraw.Draw(img)
        # Phone body
        draw.rounded_rectangle([150, 80, 350, 420], radius=24, fill=(30, 30, 35))
        # High contrast jagged crack lines across screen
        crack_coords = [
            (170, 120), (210, 190), (250, 220), (290, 310), (330, 380),
            (210, 190), (260, 170), (320, 160),
            (250, 220), (220, 280), (190, 350)
        ]
        for i in range(len(crack_coords) - 1):
            draw.line([crack_coords[i], crack_coords[i+1]], fill=(245, 245, 245), width=3)

        img_bytes = image_to_bytes(img)
        files = {"file": ("phone_cracked.png", img_bytes, "image/png")}
        data = {"title": "Phone with cracked glass"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertTrue(len(res["visible_damage"]) > 0)
        self.assertTrue(any("crack" in d.lower() or "scratch" in d.lower() for d in res["visible_damage"]))
        self.assertIn("crack", res["damage_assessment"].lower())
        print(f" -> Visible damage: {res['visible_damage']}, Assessment: {res['damage_assessment']}")

    # -----------------------------------------------------------------
    # Scenario 4: Small earbuds (detection + manual crop fallback)
    # -----------------------------------------------------------------
    def test_04_small_earbuds_manual_cropping(self):
        print("Scenario 4: Testing small earbuds and manual cropping...")
        # Big desk image with tiny earbuds in corner
        img = create_blank_image(600, 600, (180, 140, 100))  # Wooden table
        draw = ImageDraw.Draw(img)
        # Tiny white earbuds at (400, 400) to (460, 480)
        draw.ellipse([410, 410, 435, 435], fill=(255, 255, 255), outline=(200, 200, 200))
        draw.rectangle([420, 430, 426, 465], fill=(255, 255, 255))
        draw.ellipse([440, 415, 465, 440], fill=(255, 255, 255), outline=(200, 200, 200))
        draw.rectangle([450, 435, 456, 470], fill=(255, 255, 255))

        # Check localization detector
        detect_res = object_localization_service.localize_target(img, "AirPods Earbuds")
        self.assertIsNotNone(detect_res)

        # Apply manual crop box focused precisely on the earbuds
        crop_box = CropBox(unit="%", x=65.0, y=65.0, width=20.0, height=20.0)
        analysis = item_attribute_service.analyze_item(
            primary_img=img,
            title="Apple AirPods Pro Earbuds",
            crop_box=crop_box,
        )

        self.assertIn("White", analysis["primary_color"])
        self.assertEqual(analysis["item_category"], "electronics")
        print(f" -> Earbuds Crop Primary Color: {analysis['primary_color']}, Category: {analysis['item_category']}")

    # -----------------------------------------------------------------
    # Scenario 5: Bunch of keys
    # -----------------------------------------------------------------
    def test_05_bunch_of_keys(self):
        print("Scenario 5: Testing bunch of keys...")
        img = create_blank_image(500, 500, (235, 235, 235))
        draw = ImageDraw.Draw(img)
        # Metal key fob / tag
        draw.rounded_rectangle([170, 90, 240, 170], radius=10, fill=(180, 185, 190), outline=(130, 135, 140), width=2)
        # Metal key ring
        draw.ellipse([200, 150, 300, 250], outline=(160, 160, 170), width=12)
        # Silver key 1
        draw.rectangle([240, 230, 260, 400], fill=(180, 185, 190), outline=(130, 135, 140), width=2)
        draw.rectangle([255, 340, 280, 355], fill=(180, 185, 190))
        draw.rectangle([255, 370, 275, 385], fill=(180, 185, 190))
        # Brass key 2
        draw.rectangle([215, 230, 235, 390], fill=(205, 165, 70), outline=(160, 120, 40), width=2)
        draw.rectangle([200, 330, 220, 345], fill=(205, 165, 70))

        img_bytes = image_to_bytes(img)
        files = {"file": ("keys.png", img_bytes, "image/png")}
        data = {"title": "Set of House Keys with Ring"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertEqual(res["item_category"], "keys")
        colors_combined = f"{res.get('primary_color', '')} {res.get('secondary_color', '')}"
        self.assertTrue(any(target in colors_combined for target in ["Silver", "Gold", "Gray", "Yellow", "Bronze"]))
        self.assertIn("keys", res["description"].lower())
        print(f" -> Category: {res['item_category']}, Description: {res['description'][:80]}...")

    # -----------------------------------------------------------------
    # Scenario 6: Wallet among other objects
    # -----------------------------------------------------------------
    def test_06_wallet_among_other_objects(self):
        print("Scenario 6: Testing wallet among other objects with title disambiguation...")
        img = create_blank_image(600, 600, (220, 220, 220))
        draw = ImageDraw.Draw(img)
        # Object 1: Coffee cup (top-left)
        draw.ellipse([80, 80, 180, 180], fill=(255, 255, 255), outline=(100, 100, 100), width=3)
        # Object 2: Brown leather bi-fold wallet (center-right)
        draw.rounded_rectangle([320, 240, 520, 440], radius=16, fill=(120, 60, 20), outline=(80, 40, 10), width=4)
        draw.line([(320, 340), (520, 340)], fill=(70, 35, 10), width=3)  # fold crease

        crop_box = CropBox(unit="%", x=50.0, y=35.0, width=40.0, height=40.0)
        analysis = item_attribute_service.analyze_item(
            primary_img=img,
            title="Brown Leather Bifold Wallet",
            crop_box=crop_box,
        )

        self.assertEqual(analysis["item_category"], "wallets")
        self.assertIn("Brown", analysis["primary_color"])
        self.assertIn("leather", " ".join(analysis["visible_features"]).lower())
        print(f" -> Wallet analysis: Category: {analysis['item_category']}, Color: {analysis['primary_color']}")

    # -----------------------------------------------------------------
    # Scenario 7: Backpack in cluttered scene
    # -----------------------------------------------------------------
    def test_07_backpack_in_cluttered_scene(self):
        print("Scenario 7: Testing backpack in cluttered scene...")
        img = create_blank_image(600, 600, (210, 200, 190))
        draw = ImageDraw.Draw(img)
        # Background clutter
        for x in range(0, 600, 100):
            draw.line([(x, 0), (x, 600)], fill=(195, 185, 175), width=2)
        # Large black backpack in center
        draw.rounded_rectangle([180, 120, 420, 500], radius=40, fill=(25, 25, 30), outline=(50, 50, 60), width=4)
        # Front pocket
        draw.rounded_rectangle([210, 320, 390, 470], radius=15, fill=(35, 35, 45), outline=(60, 60, 70), width=2)
        # Shoulder straps
        draw.line([(220, 120), (200, 320)], fill=(20, 20, 25), width=10)
        draw.line([(380, 120), (400, 320)], fill=(20, 20, 25), width=10)

        img_bytes = image_to_bytes(img)
        files = {"file": ("backpack.png", img_bytes, "image/png")}
        data = {"title": "Black Travel Backpack"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertEqual(res["item_category"], "bags")
        self.assertIn("Black", res["primary_color"])
        self.assertTrue(any(f in " ".join(res["visible_features"]).lower() for f in ["strap", "pocket", "zipper"]))
        print(f" -> Backpack features: {res['visible_features']}, Primary: {res['primary_color']}")

    # -----------------------------------------------------------------
    # Scenario 8: Multiple objects disambiguation by title
    # -----------------------------------------------------------------
    def test_08_multiple_objects_disambiguation(self):
        print("Scenario 8: Testing title disambiguation between multiple candidate objects...")
        # Image contains both a book and a phone
        img = create_blank_image(600, 600, (240, 240, 240))
        draw = ImageDraw.Draw(img)
        # Object A: Book (left)
        draw.rectangle([60, 150, 260, 450], fill=(40, 120, 60), outline=(20, 70, 30), width=3)
        # Object B: Phone (right)
        draw.rounded_rectangle([360, 150, 520, 450], radius=20, fill=(30, 30, 30))

        # Title specifies book
        res_book = object_localization_service.localize_target(img, "Green Hardcover Book")
        self.assertTrue(res_book["success"])

        # Title specifies phone
        res_phone = object_localization_service.localize_target(img, "Black Smartphone")
        self.assertTrue(res_phone["success"])
        print(f" -> Book detection category: {res_book.get('category')}, Phone category: {res_phone.get('category')}")

    # -----------------------------------------------------------------
    # Scenario 9: Image not matching supplied title
    # -----------------------------------------------------------------
    def test_09_title_mismatch_warning(self):
        print("Scenario 9: Testing warning when title contradicts image...")
        img = create_blank_image(400, 400, (240, 240, 240))
        draw = ImageDraw.Draw(img)
        # Draw a vivid orange water bottle
        draw.rounded_rectangle([150, 100, 250, 350], radius=20, fill=(240, 110, 20))
        draw.rectangle([180, 60, 220, 100], fill=(180, 180, 180))

        img_bytes = image_to_bytes(img)
        files = {"file": ("bottle.png", img_bytes, "image/png")}
        # Claim title is "Gold Ring Jewelry"
        data = {"title": "Gold Diamond Ring Jewelry"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertTrue(len(res["warnings"]) > 0)
        self.assertTrue(any("mismatch" in w.lower() or "verify" in w.lower() for w in res["warnings"]))
        print(f" -> Warnings emitted: {res['warnings']}")

    # -----------------------------------------------------------------
    # Scenario 10: Low-resolution image with obscured logo
    # -----------------------------------------------------------------
    def test_10_low_res_obscured_logo_uncertainty(self):
        print("Scenario 10: Testing low-res image without hallucinating brand or damage...")
        # Small 64x64 blurred image
        img = create_blank_image(64, 64, (200, 200, 200))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 15, 45, 50], fill=(50, 50, 50))  # tiny generic rectangle

        img_bytes = image_to_bytes(img)
        files = {"file": ("lowres.png", img_bytes, "image/png")}
        data = {"title": "Device"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertEqual(res["brand"], "Unknown")
        self.assertEqual(res["model"], "Not identifiable from this image")
        self.assertIn("Unable to assess", res["damage_assessment"])
        print(f" -> Brand: {res['brand']}, Model: {res['model']}, Damage: {res['damage_assessment']}")

    # -----------------------------------------------------------------
    # Scenario 11: Multi-photo analysis (Photo 1 + Photo 2 + Photo 3)
    # -----------------------------------------------------------------
    def test_11_three_photo_synthesis(self):
        print("Scenario 11: Testing 3-photo synthesis (Full + Brand Close-up + Damage Close-up)...")
        # Photo 1: Full item (Black phone)
        p1 = create_blank_image(400, 400, (230, 230, 230))
        d1 = ImageDraw.Draw(p1)
        d1.rounded_rectangle([120, 60, 280, 340], radius=20, fill=(25, 25, 30))

        # Photo 2: Brand close-up with crisp SONY logo
        p2 = create_blank_image(300, 300, (30, 30, 35))
        d2 = ImageDraw.Draw(p2)
        d2.text((100, 130), "SONY", fill=(240, 240, 240))

        # Photo 3: Damage close-up showing cracked lens
        p3 = create_blank_image(300, 300, (40, 40, 45))
        d3 = ImageDraw.Draw(p3)
        d3.line([(50, 50), (140, 150), (220, 200), (270, 260)], fill=(255, 255, 255), width=4)

        files = {
            "file": ("full_phone.png", image_to_bytes(p1), "image/png"),
            "file_brand": ("brand_sony.png", image_to_bytes(p2), "image/png"),
            "file_damage": ("damage_crack.png", image_to_bytes(p3), "image/png"),
        }
        data = {"title": "Sony Xperia Smartphone"}

        resp = client.post("/api/v1/caption/analyze", files=files, data=data)
        self.assertEqual(resp.status_code, 200)
        res = resp.json()

        self.assertEqual(res["photos_analyzed"], 3)
        self.assertEqual(res["brand"], "Sony")
        self.assertTrue(len(res["visible_damage"]) > 0)
        self.assertIn("Sony", res["description"])
        print(f" -> Photos analyzed: {res['photos_analyzed']}, Brand: {res['brand']}, Desc: {res['description']}")

    # -----------------------------------------------------------------
    # Scenario 12: Lost and Found smart matching ranking
    # -----------------------------------------------------------------
    def test_12_smart_matching_ranking_with_ai_metadata(self):
        print("Scenario 12: Testing multi-signal matching ranking with AI attributes...")
        now = datetime.now(timezone.utc)

        # Target Lost Item: Apple iPhone 13, Black, Red case, Screen crack
        lost_item = LostItem(
            id=101,
            title="Lost Apple iPhone 13 in Red Case",
            category=ItemCategory.ELECTRONICS,
            description="Lost my black Apple iPhone 13 with a cracked screen and a red bumper case.",
            brand="Apple",
            color="Black",
            location="University Library 2nd Floor",
            latitude=37.7749,
            longitude=-122.4194,
            date_lost=now,
            status=ItemStatus.ACTIVE,
            ai_metadata={
                "item_category": "electronics",
                "brand": "Apple",
                "model": "iPhone 13",
                "primary_color": "Black",
                "case_color": "Red",
                "visible_damage": ["screen crack"],
            }
        )

        # Candidate A: Exact attribute match (Apple iPhone 13, Red case, crack)
        found_exact = FoundItem(
            id=201,
            title="Found Apple iPhone with Red Case and Crack",
            category=ItemCategory.ELECTRONICS,
            description="Found a black iPhone 13 at the library with a red case and cracked display.",
            brand="Apple",
            color="Black",
            location="University Library 2nd Floor",
            latitude=37.7749,
            longitude=-122.4194,
            date_found=now,
            status=ItemStatus.ACTIVE,
            ai_metadata={
                "item_category": "electronics",
                "brand": "Apple",
                "model": "iPhone 13",
                "primary_color": "Black",
                "case_color": "Red",
                "visible_damage": ["screen crack"],
            }
        )

        # Candidate B: Generic black phone with Unknown brand
        found_generic = FoundItem(
            id=202,
            title="Found black phone",
            category=ItemCategory.ELECTRONICS,
            description="Found a black smartphone on a desk.",
            brand=None,
            color="Black",
            location="University Library 2nd Floor",
            latitude=37.7749,
            longitude=-122.4194,
            date_found=now,
            status=ItemStatus.ACTIVE,
            ai_metadata={
                "item_category": "electronics",
                "brand": "Unknown",
                "model": "Not identifiable from this image",
                "primary_color": "Black",
                "case_color": "Unknown",
                "visible_damage": [],
            }
        )

        # Candidate C: Samsung phone (Wrong brand)
        found_wrong = FoundItem(
            id=203,
            title="Found Samsung Galaxy Phone",
            category=ItemCategory.ELECTRONICS,
            description="Found blue Samsung phone.",
            brand="Samsung",
            color="Blue",
            location="University Library 2nd Floor",
            latitude=37.7749,
            longitude=-122.4194,
            date_found=now,
            status=ItemStatus.ACTIVE,
            ai_metadata={
                "item_category": "electronics",
                "brand": "Samsung",
                "model": "Galaxy S22",
                "primary_color": "Blue",
                "case_color": "Clear",
                "visible_damage": [],
            }
        )

        score_exact_pct, _, _, breakdown_exact, _ = matching_service.score_pair(lost_item, found_exact)
        score_generic_pct, _, _, breakdown_generic, _ = matching_service.score_pair(lost_item, found_generic)
        score_wrong_pct, _, _, breakdown_wrong, _ = matching_service.score_pair(lost_item, found_wrong)

        print(f" -> Score Exact Match:   {score_exact_pct:.1f}%")
        print(f" -> Score Generic Phone: {score_generic_pct:.1f}%")
        print(f" -> Score Wrong Brand:   {score_wrong_pct:.1f}%")

        self.assertGreater(score_exact_pct, score_generic_pct)
        self.assertGreater(score_generic_pct, score_wrong_pct)
        self.assertGreater(breakdown_exact.brand_color_score, breakdown_generic.brand_color_score)


if __name__ == "__main__":
    unittest.main()
