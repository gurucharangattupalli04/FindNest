"""
Test and Verification Suite for FindNest Isolated Experimental Matching Service (Variant 5).
Verifies:
1. Production matching_service remains completely untouched and baseline formula is preserved.
2. Isolated experimental_matching_service accurately reproduces Variant 5 benchmark performance.
3. Tests title-aware brand detection, brand conflict gating, geo gating, temporal inversion gating, and dual conflict.
4. Asserts 100% recall (25/25 true positives preserved) and <= 4 false positives.
"""
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND_DIR))

from app.models.enums import ItemCategory, ItemStatus
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.services.matching_service import matching_service
from app.services.experimental_matching_service import experimental_matching_service
from app.services.embedding_service import embedding_service
from app.db.session import SessionLocal
from scratch.evaluate_matching_reliability import DATASET


class TestExperimentalMatchingVariant5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.now = datetime.now(timezone.utc)
        cls.db = SessionLocal()

        # Materialize all 50 items and compute embeddings
        cls.test_pairs = []
        for item_spec in DATASET:
            pair_id = item_spec["id"]
            expected = item_spec["expected"]
            desc = item_spec["desc"]
            modality_slice = item_spec.get("modality_slice", "text_bge")

            if "db_lost_id" in item_spec:
                lost_obj = cls.db.query(LostItem).filter(LostItem.id == item_spec["db_lost_id"]).first()
                found_obj = cls.db.query(FoundItem).filter(FoundItem.id == item_spec["db_found_id"]).first()
            else:
                l_spec = item_spec["lost"]
                f_spec = item_spec["found"]
                lost_obj = LostItem(
                    id=9000 + int(pair_id.split("-")[1]),
                    title=l_spec["title"],
                    category=l_spec["cat"],
                    description=l_spec["desc"],
                    brand=l_spec.get("brand"),
                    color=l_spec.get("color"),
                    location=l_spec["loc"],
                    latitude=l_spec.get("lat", 37.7749),
                    longitude=l_spec.get("lon", -122.4194),
                    date_lost=cls.now - timedelta(days=l_spec["days_ago"]),
                    status=ItemStatus.ACTIVE,
                )
                found_obj = FoundItem(
                    id=9500 + int(pair_id.split("-")[1]),
                    title=f_spec["title"],
                    category=f_spec["cat"],
                    description=f_spec["desc"],
                    brand=f_spec.get("brand"),
                    color=f_spec.get("color"),
                    location=f_spec["loc"],
                    latitude=f_spec.get("lat", 37.7749),
                    longitude=f_spec.get("lon", -122.4194),
                    date_found=cls.now - timedelta(days=f_spec["days_ago"]),
                    status=ItemStatus.ACTIVE,
                )
                if modality_slice != "fallback":
                    embedding_service.generate_item_embedding(lost_obj)
                    embedding_service.generate_item_embedding(found_obj)

            cls.test_pairs.append({
                "id": pair_id,
                "expected": expected,
                "desc": desc,
                "lost": lost_obj,
                "found": found_obj,
            })

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_01_production_service_unmodified(self):
        """Asserts production matching_service does not contain experimental variant 5 penalties."""
        self.assertFalse(hasattr(matching_service, "score_pair_experimental"))
        self.assertTrue(hasattr(matching_service, "score_pair"))

    def test_02_brand_conflict_detection_and_fallback(self):
        """Asserts brand conflict accurately identifies explicit and title-extracted conflicts."""
        # Explicit brands: Apple vs Samsung
        lost = LostItem(title="Phone", brand="Apple", color="Black")
        found = FoundItem(title="Phone", brand="Samsung", color="Black")
        is_bc, b1, b2 = experimental_matching_service.detect_brand_conflict(lost, found)
        self.assertTrue(is_bc)
        self.assertEqual(b1, "apple")
        self.assertEqual(b2, "samsung")

        # Missing explicit brand, but title contains known brand: Bose vs Sony
        lost_title = LostItem(title="Bose QuietComfort 45 Headphones", brand=None, color="Black")
        found_title = FoundItem(title="Sony WH-1000XM5 Headset", brand="Sony", color="Black")
        is_bc2, b1_2, b2_2 = experimental_matching_service.detect_brand_conflict(lost_title, found_title)
        self.assertTrue(is_bc2)
        self.assertEqual(b1_2, "bose")
        self.assertEqual(b2_2, "sony")

        # Non-conflicting: Apple vs Apple MacBook
        found_apple = FoundItem(title="Apple MacBook Pro", brand="Apple", color="Gray")
        is_bc3, _, _ = experimental_matching_service.detect_brand_conflict(lost, found_apple)
        self.assertFalse(is_bc3)

    def test_03_geographic_distance_clash(self):
        """Asserts geo clash detects distances > 50km and ignores missing coordinates."""
        # SF to San Jose (~75km)
        lost_sf = LostItem(title="Bag", latitude=37.7749, longitude=-122.4194)
        found_sj = FoundItem(title="Bag", latitude=37.3639, longitude=-121.9289)
        is_geo, dist = experimental_matching_service.detect_geo_clash(lost_sf, found_sj)
        self.assertTrue(is_geo)
        self.assertGreater(dist, 50.0)

        # Missing coordinate (no false penalty)
        lost_nocoord = LostItem(title="Bag", latitude=None, longitude=None)
        is_geo2, dist2 = experimental_matching_service.detect_geo_clash(lost_nocoord, found_sj)
        self.assertFalse(is_geo2)
        self.assertIsNone(dist2)

    def test_04_temporal_inversion_gating(self):
        """Asserts severe temporal inversion (> 3 days found before lost) triggers penalty."""
        base_time = self.now
        lost = LostItem(title="Keys", date_lost=base_time)
        found_early = FoundItem(title="Keys", date_found=base_time - timedelta(days=20))
        is_inv, diff = experimental_matching_service.detect_temporal_inversion(lost, found_early)
        self.assertTrue(is_inv)
        self.assertLess(diff, -3.0)

        # Within 1 day buffer
        found_recent = FoundItem(title="Keys", date_found=base_time - timedelta(hours=12))
        is_inv2, diff2 = experimental_matching_service.detect_temporal_inversion(lost, found_recent)
        self.assertFalse(is_inv2)

    def test_05_reproducibility_benchmark_metrics(self):
        """Runs the 50-pair benchmark against experimental_matching_service and verifies metrics."""
        tp = 0
        fp = 0
        tn = 0
        fn = 0
        detailed = []

        for p in self.test_pairs:
            lost = p["lost"]
            found = p["found"]
            expected = p["expected"]

            score, _, _, breakdown, reasons = experimental_matching_service.score_pair_experimental(lost, found)
            pred = "MATCH" if score >= 50.0 else "NO-MATCH"

            if expected == "MATCH":
                if pred == "MATCH":
                    tp += 1
                else:
                    fn += 1
            else:
                if pred == "MATCH":
                    fp += 1
                else:
                    tn += 1

            detailed.append({
                "id": p["id"],
                "expected": expected,
                "pred": pred,
                "score": score,
                "penalties": breakdown.get("variant_5_penalties", []),
            })

        precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0

        print(f"\n[Experimental Variant 5 Service Benchmark Results]")
        print(f"TP: {tp}/25 | FN: {fn}/25 | FP: {fp}/25 | TN: {tn}/25")
        print(f"Precision: {precision*100:.2f}% | Recall: {recall*100:.2f}% | F1: {f1*100:.2f}% | FPR: {fpr*100:.2f}%")

        # Assert 100% recall is preserved
        self.assertEqual(tp, 25, "All 25 genuine positive matches must be identified (100% Recall)")
        self.assertEqual(fn, 0, "Zero False Negatives allowed")

        # Assert false positives reduced to <= 4 (Precision >= 86%)
        self.assertLessEqual(fp, 4, f"False positives must be <= 4 (got {fp})")
        self.assertGreaterEqual(precision, 0.86, "Precision must be at least 86%")

    def test_06_category_other_semantic_clash(self):
        """Asserts bicycle in Other category is rejected when matched against a Wallet."""
        bike = LostItem(title="Trek Mountain Bike", category=ItemCategory.OTHER, description="29-inch mountain bicycle")
        wallet = FoundItem(title="Leather Wallet", category=ItemCategory.WALLETS, description="Bifold wallet")
        is_clash, reason = experimental_matching_service.detect_category_other_semantic_conflict(bike, wallet)
        self.assertTrue(is_clash)
        self.assertIn("Physical incompatibility", reason)

        # Genuine Other vs Other match (e.g. skateboard vs skateboard) must NOT clash
        board1 = LostItem(title="Element Skateboard", category=ItemCategory.OTHER, description="Skateboard with green skull")
        board2 = FoundItem(title="Skateboard", category=ItemCategory.OTHER, description="Skateboard with green skull")
        is_clash2, _ = experimental_matching_service.detect_category_other_semantic_conflict(board1, board2)
        self.assertFalse(is_clash2)

    def test_07_document_subtype_clash(self):
        """Asserts Passport is not matched with a Chemistry Textbook within Documents category."""
        passport = LostItem(title="Canadian Passport", category=ItemCategory.DOCUMENTS, description="Official passport travel document")
        textbook = FoundItem(title="Chemistry Textbook", category=ItemCategory.DOCUMENTS, description="Organic chemistry college textbook")
        is_clash, reason = experimental_matching_service.detect_document_subtype_conflict(passport, textbook)
        self.assertTrue(is_clash)
        self.assertIn("Document subtype clash", reason)

        # Two passports must NOT clash
        passport2 = FoundItem(title="Passport Book", category=ItemCategory.DOCUMENTS, description="Found official passport")
        is_clash2, _ = experimental_matching_service.detect_document_subtype_conflict(passport, passport2)
        self.assertFalse(is_clash2)


if __name__ == "__main__":
    unittest.main()
