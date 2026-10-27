"""
FindNest Experimental Matching Service (Variant 5).
ISOLATED IMPLEMENTATION: Does NOT alter production matching_service.py formula.

Implements Variant 5 enhancements on top of the production baseline:
1. Reliable Brand Conflict Penalty (0.55x): Applied when both brands are known, non-generic, and conflicting.
2. Geographic Distance Gating (0.50x): Applied when both items have valid coordinates and distance > 50 km.
3. Severe Temporal Inversion Penalty (0.50x): Applied when found date is > 3 days before reported loss date.
4. Dual Attribute Conflict Penalty (0.60x): Applied when both brand and color explicitly conflict simultaneously.
5. Title-Aware Brand Fallback: Extracts known brand keywords from title when explicit brand metadata is missing.
"""
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple, Any

from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.services.matching_service import matching_service

KNOWN_BRANDS = {
    "apple", "samsung", "sony", "bose", "dell", "hp", "lenovo", "asus",
    "acer", "google", "microsoft", "nintendo", "amazon", "kindle", "fitbit",
    "garmin", "anker", "jbl", "sennheiser", "beats", "bellroy", "fossil",
    "ridge", "herschel", "patagonia", "north face", "lululemon", "nike",
    "adidas", "stanley", "hydro flask", "yeti", "seiko", "casio", "rolex",
    "trek", "specialized", "giant", "ray-ban", "oakley"
}

GENERIC_BRANDS = {
    "unknown", "n/a", "none", "other", "unspecified", "various", "generic", "null"
}

GENERIC_COLORS = {
    "unknown", "n/a", "none", "other", "multicolor", "unspecified", "null"
}


VEHICLE_SPORT_KEYWORDS = {
    "bike", "bicycle", "mountain bike", "road bike", "scooter", "skateboard",
    "snowboard", "skis", "guitar", "violin", "musical instrument", "surfboard", "caddy"
}

ID_CREDENTIAL_KEYWORDS = {
    "passport", "license", "driver license", "driver's license", "id card",
    "badge", "student id", "state id", "visa", "green card", "social security", "credit card"
}

BOOK_PUBLICATION_KEYWORDS = {
    "textbook", "book", "binder", "notebook", "folder", "syllabus", "notes", "manual", "novel"
}

COMMODITY_ITEMS = {
    "bottle", "water bottle", "canteen", "tumbler", "mug", "cup", "umbrella", "thermos"
}


class ExperimentalMatchingService:
    """
    Experimental service wrapping the production matching service to test Variant 5
    adjustments without modifying production logic.
    """

    def __init__(self):
        self.production_service = matching_service

    @staticmethod
    def extract_effective_brand(item: Any) -> Optional[str]:
        """
        Extracts effective brand from explicit item.brand or falls back to title inspection.
        """
        raw_brand = (getattr(item, "brand", None) or "").strip().lower()
        if raw_brand and raw_brand not in GENERIC_BRANDS and len(raw_brand) >= 2:
            return raw_brand

        # Fallback to title keyword scan
        title = (getattr(item, "title", None) or "").lower()
        for brand in sorted(KNOWN_BRANDS, key=len, reverse=True):
            pattern = rf"\b{re.escape(brand)}\b"
            if re.search(pattern, title):
                return brand

        return None

    def detect_brand_conflict(self, lost: LostItem, found: FoundItem) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Detects conflicting brands between lost and found items.
        Returns (is_conflict, brand_lost, brand_found).
        """
        b1 = self.extract_effective_brand(lost)
        b2 = self.extract_effective_brand(found)

        if not b1 or not b2 or b1 in GENERIC_BRANDS or b2 in GENERIC_BRANDS:
            return False, None, None

        if b1 == b2 or b1 in b2 or b2 in b1:
            return False, b1, b2

        return True, b1, b2

    def detect_geo_clash(self, lost: LostItem, found: FoundItem, max_distance_km: float = 50.0) -> Tuple[bool, Optional[float]]:
        """
        Checks Haversine distance between lost and found items.
        Returns (is_clash, distance_km). Never penalizes if either coordinate is missing or Null Island (0,0).
        """
        def is_valid_coord(lat: Optional[float], lon: Optional[float]) -> bool:
            if lat is None or lon is None:
                return False
            if abs(lat) < 0.0001 and abs(lon) < 0.0001:
                return False  # Placeholder (0,0) coordinate typo
            return True

        if is_valid_coord(lost.latitude, lost.longitude) and is_valid_coord(found.latitude, found.longitude):
            dist_km = self.production_service.haversine_distance_km(
                lost.latitude, lost.longitude, found.latitude, found.longitude
            )
            if dist_km > max_distance_km:
                return True, dist_km
        return False, None

    def detect_temporal_inversion(self, lost: LostItem, found: FoundItem, buffer_days: float = 3.0) -> Tuple[bool, Optional[float]]:
        """
        Checks if item was found significantly before it was reported lost.
        Returns (is_inversion, delta_days).
        """
        if not lost.date_lost or not found.date_found:
            return False, None

        dl = lost.date_lost if lost.date_lost.tzinfo is not None else lost.date_lost.replace(tzinfo=timezone.utc)
        df = found.date_found if found.date_found.tzinfo is not None else found.date_found.replace(tzinfo=timezone.utc)
        delta_days = (df - dl).total_seconds() / 86400.0

        if delta_days < -buffer_days:
            # Check if there is strong unique evidence (e.g. matching serial or distinct unique token)
            t1 = f"{lost.title or ''} {lost.description or ''}".lower()
            t2 = f"{found.title or ''} {found.description or ''}".lower()
            unique_markers = {"engraving", "engraved", "serial", "sticker", "dent", "scratch", "initials"}
            has_unique = any(re.search(rf"\b{re.escape(k)}\b", t1) and re.search(rf"\b{re.escape(k)}\b", t2) for k in unique_markers)
            if has_unique and delta_days >= -14.0:
                # Likely delayed report after travel/vacation; do not penalize genuine unique match
                return False, delta_days
            return True, delta_days

        return False, delta_days

    def detect_dual_attribute_conflict(self, lost: LostItem, found: FoundItem) -> bool:
        """
        Detects when both brand and primary color explicitly conflict simultaneously.
        """
        is_bc, _, _ = self.detect_brand_conflict(lost, found)
        if not is_bc:
            return False

        c1 = (lost.color or "").strip().lower()
        c2 = (found.color or "").strip().lower()

        if c1 and c2 and c1 not in GENERIC_COLORS and c2 not in GENERIC_COLORS and len(c1) >= 3 and len(c2) >= 3:
            if c1 != c2 and c1 not in c2 and c2 not in c1:
                return True

        return False

    def detect_category_other_semantic_conflict(self, lost: LostItem, found: FoundItem) -> Tuple[bool, Optional[str]]:
        """
        Detects when an item categorized as OTHER is semantically a vehicle/sports item
        or large equipment that physically conflicts with a wallet, document, or key.
        """
        lost_cat_val = lost.category.value if hasattr(lost.category, "value") else str(lost.category)
        found_cat_val = found.category.value if hasattr(found.category, "value") else str(found.category)

        # Only apply when one is OTHER and the other is WALLETS, DOCUMENTS, or KEYS
        if lost_cat_val.lower() == "other" and found_cat_val.lower() in {"wallets", "documents", "keys"}:
            text = f"{lost.title or ''} {lost.description or ''}".lower()
            if any(re.search(rf"\b{re.escape(k)}\b", text) for k in VEHICLE_SPORT_KEYWORDS):
                return True, f"Physical incompatibility: 'Other' vehicle/sport object vs {found_cat_val}"

        if found_cat_val.lower() == "other" and lost_cat_val.lower() in {"wallets", "documents", "keys"}:
            text = f"{found.title or ''} {found.description or ''}".lower()
            if any(re.search(rf"\b{re.escape(k)}\b", text) for k in VEHICLE_SPORT_KEYWORDS):
                return True, f"Physical incompatibility: 'Other' vehicle/sport object vs {lost_cat_val}"

        return False, None

    def detect_document_subtype_conflict(self, lost: LostItem, found: FoundItem) -> Tuple[bool, Optional[str]]:
        """
        Detects when both items are categorized as DOCUMENTS, but one is a personal
        identity credential (passport, license, ID card) and the other is a textbook/academic manual.
        """
        lost_cat = lost.category.value if hasattr(lost.category, "value") else str(lost.category)
        found_cat = found.category.value if hasattr(found.category, "value") else str(found.category)

        if lost_cat.lower() == "documents" and found_cat.lower() == "documents":
            t1 = f"{lost.title or ''} {lost.description or ''}".lower()
            t2 = f"{found.title or ''} {found.description or ''}".lower()

            # Passports are often referred to as "passport book" or "official passport", so matching passports never conflict
            is_passport1 = "passport" in t1
            is_passport2 = "passport" in t2
            if is_passport1 and is_passport2:
                return False, None

            is_id1 = any(re.search(rf"\b{re.escape(k)}\b", t1) for k in ID_CREDENTIAL_KEYWORDS)
            is_id2 = any(re.search(rf"\b{re.escape(k)}\b", t2) for k in ID_CREDENTIAL_KEYWORDS)

            is_textbook1 = any(re.search(rf"\b{re.escape(k)}\b", t1) for k in {"textbook", "binder", "notebook", "syllabus", "notes"})
            is_textbook2 = any(re.search(rf"\b{re.escape(k)}\b", t2) for k in {"textbook", "binder", "notebook", "syllabus", "notes"})

            if (is_id1 and is_textbook2 and not is_id2) or (is_id2 and is_textbook1 and not is_id1):
                return True, "Document subtype clash: Personal ID/Credential vs Textbook/Study material"

        return False, None

    def detect_commodity_temporal_discount(self, lost: LostItem, found: FoundItem, days_threshold: float = 60.0) -> Tuple[bool, Optional[str]]:
        """
        Applies a progressive discount when mass-produced commodity drinkware items without
        unique distinguishing marks (serial, engraving, custom stickers) are separated by > 60 days.
        Preserves genuine delayed matches that contain unique distinguishing tokens.
        """
        if not lost.date_lost or not found.date_found:
            return False, None

        dl = lost.date_lost if lost.date_lost.tzinfo is not None else lost.date_lost.replace(tzinfo=timezone.utc)
        df = found.date_found if found.date_found.tzinfo is not None else found.date_found.replace(tzinfo=timezone.utc)
        days_diff = abs((df - dl).total_seconds()) / 86400.0

        if days_diff <= days_threshold:
            return False, None

        t1 = f"{lost.title or ''} {lost.description or ''}".lower()
        t2 = f"{found.title or ''} {found.description or ''}".lower()

        is_c1 = any(re.search(rf"\b{re.escape(k)}\b", t1) for k in {"hydro flask", "stanley tumbler", "water bottle", "canteen", "thermos"})
        is_c2 = any(re.search(rf"\b{re.escape(k)}\b", t2) for k in {"hydro flask", "stanley tumbler", "water bottle", "canteen", "thermos"})

        if is_c1 and is_c2:
            unique_markers = {"engraving", "engraved", "serial", "custom sticker", "custom", "distinctive scratch", "initials", "name tag"}
            has_unique = any(k in t1 and k in t2 for k in unique_markers)

            if not has_unique:
                return True, f"Commodity item temporal decay: plain drinkware separated by {int(days_diff)} days without unique markers"

        return False, None

    def score_pair_experimental(
        self,
        lost_item: LostItem,
        found_item: FoundItem,
    ) -> Tuple[float, float, str, Dict[str, Any], List[str]]:
        """
        Computes experimental match score using Variant 5 logic:
        1. Calls production score_pair to obtain base hybrid/fallback score.
        2. Applies conservative multi-attribute gating penalties.
        3. Returns (adjusted_score, raw_score, confidence_level, breakdown, explanation_reasons).
        """
        base_final, base_raw, conf, breakdown, reasons = self.production_service.score_pair(
            lost_item, found_item
        )

        score = base_final
        applied_penalties = []

        # 1. Reliable Brand Conflict Penalty (0.55x)
        is_bc, b1, b2 = self.detect_brand_conflict(lost_item, found_item)
        if is_bc:
            score *= 0.55
            applied_penalties.append(f"Brand conflict penalty ({b1} vs {b2}): 0.55x")

        # 2. Geographic Distance Gating (0.50x)
        is_geo, dist_km = self.detect_geo_clash(lost_item, found_item)
        if is_geo and dist_km is not None:
            score *= 0.50
            applied_penalties.append(f"Geographic distance clash ({dist_km:.1f} km > 50 km): 0.50x")

        # 3. Severe Temporal Inversion Penalty (0.50x)
        is_temp, diff_days = self.detect_temporal_inversion(lost_item, found_item)
        if is_temp and diff_days is not None:
            score *= 0.50
            applied_penalties.append(f"Temporal inversion penalty (found {abs(diff_days):.1f}d before loss): 0.50x")

        # 4. Dual Brand+Color Conflict Penalty (0.60x)
        if self.detect_dual_attribute_conflict(lost_item, found_item):
            score *= 0.60
            applied_penalties.append("Dual brand + color explicit conflict penalty: 0.60x")

        # 5. Category 'Other' Physical Conflict Penalty (0.20x)
        is_other_clash, other_reason = self.detect_category_other_semantic_conflict(lost_item, found_item)
        if is_other_clash:
            score *= 0.20
            applied_penalties.append(f"Category 'Other' semantic clash penalty: 0.20x ({other_reason})")

        # 6. Document Subtype Conflict Penalty (0.30x)
        is_doc_clash, doc_reason = self.detect_document_subtype_conflict(lost_item, found_item)
        if is_doc_clash:
            score *= 0.30
            applied_penalties.append(f"Document subtype clash penalty: 0.30x ({doc_reason})")

        # 7. Commodity Item Long Temporal Decay (0.50x)
        is_comm_decay, comm_reason = self.detect_commodity_temporal_discount(lost_item, found_item)
        if is_comm_decay:
            score *= 0.50
            applied_penalties.append(f"Commodity item temporal decay: 0.50x ({comm_reason})")

        adjusted_score = round(max(0.0, min(100.0, score)), 2)

        # Update breakdown and reasons
        breakdown_copy = dict(breakdown)
        breakdown_copy["variant_5_penalties"] = applied_penalties
        breakdown_copy["variant_5_raw_base"] = base_final

        extended_reasons = list(reasons)
        if applied_penalties:
            extended_reasons.extend(applied_penalties)

        return adjusted_score, base_raw, conf, breakdown_copy, extended_reasons


# Singleton instance of experimental service
experimental_matching_service = ExperimentalMatchingService()
