"""
Smart AI Matching Service for FindNest.
Implements the 5-factor hybrid scoring engine:
  1. Multimodal Local Transformer Embedding similarity (50%)
     - BGE 384-dim dense text embedding space (BAAI/bge-small-en-v1.5)
     - CLIP 512-dim visual and cross-modal embedding space (openai/clip-vit-base-patch32)
  2. Category compatibility (20%)
  3. Geographic / Location distance (15%)
  4. Brand & Color alignment (10%)
  5. Temporal proximity (5%)

Fallback weights when embeddings are missing or invalid:
  Category (40%), Location (30%), Brand+Color (20%), Temporal (10%).

Strict Incompatibility:
  0.2 multiplier applied only for strictly incompatible categories.

Thresholds:
  High >= 75%, Medium 50–74.99%, Low 35–49.99%, below 35% filtered out.
Deterministic tie-breaking on (-score, -id).

Note on Scoring Interpretation:
  Similarity scores and match scores represent normalized feature similarity
  indices in [0.0, 1.0] and [0.0, 100.0%]. They are geometric and heuristic
  ranking indices, not Bayesian match probabilities.
"""
import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple, Union
from sqlalchemy.orm import Session

from app.models.enums import ItemCategory, ItemStatus
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.schemas.matching import (
    ItemMatchResult,
    ItemMatchesResponse,
    MatchConfidence,
    ScoreBreakdown,
)

logger = logging.getLogger(__name__)

# Primary hybrid scoring weights (with embedding similarity)
WEIGHT_EMBEDDING = 0.50
WEIGHT_CATEGORY = 0.20
WEIGHT_LOCATION = 0.15
WEIGHT_BRAND_COLOR = 0.10
WEIGHT_TEMPORAL = 0.05

# Fallback scoring weights (proportional redistribution when embeddings are missing or invalid)
FALLBACK_WEIGHT_CATEGORY = 0.40
FALLBACK_WEIGHT_LOCATION = 0.30
FALLBACK_WEIGHT_BRAND_COLOR = 0.20
FALLBACK_WEIGHT_TEMPORAL = 0.10

# Multimodal fusion weights within the embedding similarity factor
# Case A: Multimodal (Both items have photos)
FUSION_WEIGHT_TEXT_MULTIMODAL = 0.60
FUSION_WEIGHT_IMAGE_MULTIMODAL = 0.40

# Case B: Cross-modal (One item has photo, one text-only)
FUSION_WEIGHT_TEXT_CROSSMODAL = 0.70
FUSION_WEIGHT_CROSS_CROSSMODAL = 0.30

# Vector dimension definitions for strict space isolation
BGE_TEXT_DIMENSIONS = 384
CLIP_EMBEDDING_DIMENSIONS = 512

# Thresholds
THRESHOLD_FILTER = 35.0   # Matches below 35% are filtered out
THRESHOLD_HIGH = 75.0     # Score >= 75%
THRESHOLD_MEDIUM = 50.0   # 50% <= Score < 75%

# Related cross-category pairs that have partial compatibility (not strictly incompatible)
RELATED_CATEGORY_PAIRS = {
    ("accessories", "bags"),
    ("accessories", "wallets"),
    ("accessories", "electronics"),
    ("bags", "wallets"),
    ("documents", "wallets"),
}


class MatchingService:
    @staticmethod
    def cosine_similarity(
        vec1: Optional[List[float]],
        vec2: Optional[List[float]],
    ) -> Optional[float]:
        """
        Computes cosine similarity between two float vectors.
        Strictly validates that vector dimensions match and elements are numeric.
        Returns a float in [0.0, 1.0], or None if vectors are missing/invalid/mismatched/non-numeric.
        Note: The returned score is a geometric feature similarity index, not a match probability.
        """
        if not vec1 or not vec2:
            return None
        if len(vec1) != len(vec2):
            return None

        try:
            dot = 0.0
            norm1 = 0.0
            norm2 = 0.0
            for a, b in zip(vec1, vec2):
                fa = float(a)
                fb = float(b)
                if math.isnan(fa) or math.isnan(fb) or math.isinf(fa) or math.isinf(fb):
                    return None
                dot += fa * fb
                norm1 += fa * fa
                norm2 += fb * fb

            if norm1 <= 0.0 or norm2 <= 0.0:
                return None

            cos = dot / (math.sqrt(norm1) * math.sqrt(norm2))
            if math.isnan(cos) or math.isinf(cos):
                return None
            # Clamp against floating point inaccuracies and negative cosine
            cos_clamped = max(-1.0, min(1.0, cos))
            return round(max(0.0, cos_clamped), 4)
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    @staticmethod
    def haversine_distance_km(
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
    ) -> float:
        """Computes great-circle distance between two GPS coordinates in kilometers."""
        earth_radius_km = 6371.0
        d_lat = math.radians(lat2 - lat1)
        d_lon = math.radians(lon2 - lon1)
        a = (
            math.sin(d_lat / 2.0) ** 2
            + math.cos(math.radians(lat1))
            * math.cos(math.radians(lat2))
            * math.sin(d_lon / 2.0) ** 2
        )
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
        return earth_radius_km * c

    def compute_category_score(
        self,
        cat1: Any,
        cat2: Any,
    ) -> Tuple[float, bool, List[str]]:
        """
        Calculates category compatibility score and checks for strict incompatibility.
        Returns (score, is_strictly_incompatible, reasons).
        """
        v1 = cat1.value if hasattr(cat1, "value") else str(cat1).lower()
        v2 = cat2.value if hasattr(cat2, "value") else str(cat2).lower()

        # Exact category match
        if v1 == v2:
            display_name = v1.capitalize()
            return 1.0, False, [f"Exact category match: {display_name}"]

        # Either item is categorized as 'other' -> compatible, partial score
        if v1 == "other" or v2 == "other":
            return 0.5, False, ["Compatible category (unspecified/other)"]

        # Check curated related category pairs
        sorted_pair = (min(v1, v2), max(v1, v2))
        if sorted_pair in RELATED_CATEGORY_PAIRS:
            return 0.4, False, [f"Related categories ({v1} & {v2})"]

        # Distinct, strictly incompatible categories (e.g. electronics vs pets)
        return 0.0, True, []

    def compute_location_score(
        self,
        loc1: str,
        lat1: Optional[float],
        lon1: Optional[float],
        loc2: str,
        lat2: Optional[float],
        lon2: Optional[float],
    ) -> Tuple[float, List[str]]:
        """
        Calculates geographic / text location alignment.
        Combines Haversine GPS distance when coordinates are present and text similarity.
        """
        reasons: List[str] = []
        geo_score: Optional[float] = None

        if lat1 is not None and lon1 is not None and lat2 is not None and lon2 is not None:
            dist_km = self.haversine_distance_km(lat1, lon1, lat2, lon2)
            if dist_km <= 1.0:
                geo_score = 1.0
                reasons.append(f"Nearby location (within {dist_km:.1f} km)")
            elif dist_km <= 5.0:
                geo_score = 1.0 - 0.3 * ((dist_km - 1.0) / 4.0)  # 1.0 -> 0.7
                reasons.append(f"Close vicinity ({dist_km:.1f} km)")
            elif dist_km <= 20.0:
                geo_score = 0.7 - 0.4 * ((dist_km - 5.0) / 15.0)  # 0.7 -> 0.3
                reasons.append(f"Same area ({dist_km:.1f} km)")
            elif dist_km <= 50.0:
                geo_score = 0.3 - 0.2 * ((dist_km - 20.0) / 30.0)  # 0.3 -> 0.1
            else:
                geo_score = 0.0

        # Text matching
        text_score = 0.0
        t1 = (loc1 or "").strip().lower()
        t2 = (loc2 or "").strip().lower()

        if t1 and t2:
            if t1 == t2:
                text_score = 1.0
                if not reasons:
                    reasons.append(f"Identical location ('{loc1}')")
            elif t1 in t2 or t2 in t1:
                text_score = 0.85
                if not reasons:
                    reasons.append(f"Matching area ('{loc1}')")
            else:
                # Token intersection
                stop_words = {"the", "in", "at", "near", "floor", "building", "room", "zone", "and", "of"}
                tokens1 = {w for w in t1.replace(",", " ").replace("-", " ").split() if w not in stop_words}
                tokens2 = {w for w in t2.replace(",", " ").replace("-", " ").split() if w not in stop_words}
                if tokens1 and tokens2:
                    overlap = tokens1.intersection(tokens2)
                    if overlap:
                        jaccard = len(overlap) / len(tokens1.union(tokens2))
                        text_score = min(0.75, 0.35 + 0.65 * jaccard)
                        if not reasons:
                            reasons.append(f"Common location keyword ({', '.join(list(overlap)[:2])})")

        if geo_score is not None and text_score > 0:
            final_loc = max(geo_score, text_score)
        elif geo_score is not None:
            final_loc = geo_score
        else:
            final_loc = text_score

        return round(final_loc, 4), reasons

    def compute_brand_color_score(
        self,
        brand1: Optional[str],
        color1: Optional[str],
        brand2: Optional[str],
        color2: Optional[str],
        meta1: Optional[Dict[str, Any]] = None,
        meta2: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, List[str]]:
        """
        Calculates combined brand, model, color, and distinctive attribute similarity.
        Integrates AI-extracted and user-confirmed metadata (model, secondary color, case color, damage, features).
        """
        reasons: List[str] = []
        meta1 = meta1 or {}
        meta2 = meta2 or {}

        # 1. Brand Component
        b1 = (brand1 or meta1.get("brand") or "").strip().lower()
        b2 = (brand2 or meta2.get("brand") or "").strip().lower()
        if b1 and b2 and b1 != "unknown" and b2 != "unknown":
            if b1 == b2:
                brand_score = 1.0
                reasons.append(f"Matching brand ({brand1 or meta1.get('brand')})")
            elif b1 in b2 or b2 in b1:
                brand_score = 0.8
                reasons.append(f"Similar brand ({brand1 or meta1.get('brand')})")
            else:
                brand_score = 0.0
        else:
            brand_score = 0.4  # Neutral score when brand is unspecified

        # 2. Model Component (if identifiable)
        m1 = (meta1.get("model") or "").strip().lower()
        m2 = (meta2.get("model") or "").strip().lower()
        model_bonus = 0.0
        if m1 and m2 and "not identifiable" not in m1 and "not identifiable" not in m2:
            if m1 == m2:
                model_bonus = 0.15
                reasons.append(f"Matching model ({meta1.get('model')})")
            elif m1 in m2 or m2 in m1:
                model_bonus = 0.08
                reasons.append(f"Similar model specification ({meta1.get('model')})")
            else:
                # Explicitly conflicting models (e.g. iPhone 15 vs iPhone 12)
                brand_score = max(0.0, brand_score - 0.25)

        # 3. Color Component (Primary + Secondary + Case Color)
        c1 = (color1 or meta1.get("primary_color") or "").strip().lower()
        c2 = (color2 or meta2.get("primary_color") or "").strip().lower()
        if c1 and c2 and c1 != "unknown" and c2 != "unknown":
            if c1 == c2:
                color_score = 1.0
                reasons.append(f"Matching color ({color1 or meta1.get('primary_color')})")
            elif c1 in c2 or c2 in c1:
                color_score = 0.8
                reasons.append(f"Similar color tone ({color1 or meta1.get('primary_color')})")
            else:
                color_score = 0.0
        else:
            color_score = 0.4  # Neutral score when color is unspecified

        # Case / Accessory Color Alignment
        case1 = (meta1.get("case_color") or "").strip().lower()
        case2 = (meta2.get("case_color") or "").strip().lower()
        if case1 and case2 and case1 != "unknown" and case2 != "unknown":
            if case1 == case2:
                color_score = min(1.0, color_score + 0.1)
                reasons.append(f"Matching case color ({meta1.get('case_color')})")

        # 4. Distinctive Features & Marks Alignment
        feats1 = set(f.lower() for f in meta1.get("visible_features", []))
        feats2 = set(f.lower() for f in meta2.get("visible_features", []))
        if feats1 and feats2:
            common_feats = feats1.intersection(feats2)
            if common_feats:
                reasons.append(f"Matching distinctive features ({', '.join(list(common_feats)[:2])})")

        # 5. Confirmed Damage Alignment
        dmg1 = set(d.lower() for d in meta1.get("visible_damage", []))
        dmg2 = set(d.lower() for d in meta2.get("visible_damage", []))
        if dmg1 and dmg2:
            common_dmg = dmg1.intersection(dmg2)
            if common_dmg:
                reasons.append(f"Confirmed damage characteristics match ({', '.join(list(common_dmg)[:1])})")

        total = 0.5 * brand_score + 0.5 * color_score + model_bonus
        return round(min(1.0, total), 4), reasons


    def compute_temporal_score(
        self,
        date_lost: datetime,
        date_found: datetime,
    ) -> Tuple[float, List[str]]:
        """
        Calculates temporal proximity between loss and discovery dates.
        Normalizes timezones safely.
        """
        reasons: List[str] = []

        # Normalize timezones if one is aware and one is naive
        dl = date_lost if date_lost.tzinfo is not None else date_lost.replace(tzinfo=timezone.utc)
        df = date_found if date_found.tzinfo is not None else date_found.replace(tzinfo=timezone.utc)

        delta_days = (df - dl).total_seconds() / 86400.0

        if delta_days >= 0:
            if delta_days <= 1.0:
                score = 1.0
                reasons.append("Found within 24 hours of loss")
            elif delta_days <= 7.0:
                score = 1.0 - 0.1 * ((delta_days - 1.0) / 6.0)  # 1.0 -> 0.9
                reasons.append(f"Found {max(1, int(round(delta_days)))} days after loss")
            elif delta_days <= 30.0:
                score = 0.9 - 0.4 * ((delta_days - 7.0) / 23.0)  # 0.9 -> 0.5
                reasons.append(f"Dates align within {int(round(delta_days))} days")
            elif delta_days <= 90.0:
                score = 0.5 - 0.3 * ((delta_days - 30.0) / 60.0)  # 0.5 -> 0.2
            else:
                score = 0.1
        else:
            # Item found slightly before loss reported (user reporting timestamp margin)
            abs_delta = abs(delta_days)
            if abs_delta <= 2.0:
                score = 0.7
                reasons.append("Dates match within 2-day margin")
            elif abs_delta <= 7.0:
                score = 0.3
            else:
                score = 0.0

        return round(score, 4), reasons

    def extract_item_embeddings(self, item: Any) -> Dict[str, Any]:
        """
        Extracts and validates structured embeddings from an item instance.
        Enforces strict separation between BGE text (384d) and CLIP (512d) spaces.
        Handles single and multiple image embeddings, text projections, and legacy vectors.
        """
        result: Dict[str, Any] = {
            "bge_text": None,
            "clip_image": None,
            "clip_text": None,
            "additional_clip_images": [],
        }

        def _is_valid(vec: Any, expected_dim: int) -> bool:
            if not isinstance(vec, list) or len(vec) != expected_dim:
                return False
            for x in vec:
                if not isinstance(x, (int, float)) or math.isnan(x) or math.isinf(x):
                    return False
            return True

        # 1. Check structured ai_metadata
        ai_metadata = getattr(item, "ai_metadata", None)
        if isinstance(ai_metadata, dict):
            embeddings = ai_metadata.get("embeddings")
            if isinstance(embeddings, dict):
                # BGE text (must be 384 dimensions)
                bge = embeddings.get("bge_text")
                if _is_valid(bge, BGE_TEXT_DIMENSIONS):
                    result["bge_text"] = bge

                # CLIP image (must be 512 dimensions)
                clip_img = embeddings.get("clip_image")
                if _is_valid(clip_img, CLIP_EMBEDDING_DIMENSIONS):
                    result["clip_image"] = clip_img

                # CLIP text projection (must be 512 dimensions)
                clip_txt = embeddings.get("clip_text")
                if _is_valid(clip_txt, CLIP_EMBEDDING_DIMENSIONS):
                    result["clip_text"] = clip_txt

                # Additional CLIP images for multi-image items
                add_imgs = embeddings.get("additional_clip_images", [])
                if isinstance(add_imgs, list):
                    for img in add_imgs:
                        if _is_valid(img, CLIP_EMBEDDING_DIMENSIONS):
                            result["additional_clip_images"].append(img)

        # 2. Check item.embedding column if BGE text not yet located
        raw_emb = getattr(item, "embedding", None)
        if isinstance(raw_emb, list):
            if _is_valid(raw_emb, BGE_TEXT_DIMENSIONS) and result["bge_text"] is None:
                result["bge_text"] = raw_emb

        return result

    def compute_multimodal_embedding_similarity(
        self,
        item1: Any,
        item2: Any,
    ) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], str, List[str]]:
        """
        Computes multi-space embedding similarity between two items:
          - Text similarity in 384-dim BGE space
          - Visual similarity in 512-dim CLIP visual space (supports single and multiple images)
          - Cross-modal similarity in 512-dim CLIP joint text-image space
        Combines sub-scores via calibrated fusion weights based on available modalities.
        Never directly compares 384-dim and 512-dim vectors.

        Returns: (combined_sim, text_sim, image_sim, cross_sim, modality, reasons)
        Note: The similarity scores are normalized feature similarity indices in [0, 1],
        not match probabilities.
        """
        e1 = self.extract_item_embeddings(item1)
        e2 = self.extract_item_embeddings(item2)

        reasons: List[str] = []
        text_sim: Optional[float] = None
        image_sim: Optional[float] = None
        cross_sim: Optional[float] = None
        combined_sim: Optional[float] = None
        modality: str = "fallback"

        # 1. BGE Text Similarity (384-dim vs 384-dim)
        if e1["bge_text"] and e2["bge_text"]:
            text_sim = self.cosine_similarity(e1["bge_text"], e2["bge_text"])

        # 2. CLIP Image Similarity (512-dim vs 512-dim)
        imgs1 = ([e1["clip_image"]] if e1["clip_image"] else []) + e1["additional_clip_images"]
        imgs2 = ([e2["clip_image"]] if e2["clip_image"] else []) + e2["additional_clip_images"]

        if imgs1 and imgs2:
            max_img_sim = 0.0
            for img1 in imgs1:
                for img2 in imgs2:
                    sim = self.cosine_similarity(img1, img2)
                    if sim is not None and sim > max_img_sim:
                        max_img_sim = sim
            image_sim = max_img_sim

        # 3. CLIP Cross-Modal Similarity (512-dim image vs 512-dim text projection)
        if imgs1 and not imgs2 and e2["clip_text"]:
            max_cross = 0.0
            for img1 in imgs1:
                sim = self.cosine_similarity(img1, e2["clip_text"])
                if sim is not None and sim > max_cross:
                    max_cross = sim
            cross_sim = max_cross
        elif imgs2 and not imgs1 and e1["clip_text"]:
            max_cross = 0.0
            for img2 in imgs2:
                sim = self.cosine_similarity(img2, e1["clip_text"])
                if sim is not None and sim > max_cross:
                    max_cross = sim
            cross_sim = max_cross

        # 4. Fusion and Modality Determination
        if text_sim is not None and image_sim is not None:
            # Case A: Multimodal (Both have photos)
            combined_sim = round(
                FUSION_WEIGHT_TEXT_MULTIMODAL * text_sim
                + FUSION_WEIGHT_IMAGE_MULTIMODAL * image_sim,
                4
            )
            modality = "multimodal_bge_clip"
            pct = round(combined_sim * 100)
            if combined_sim >= 0.75:
                reasons.append(f"Strong AI text & visual similarity ({pct}%)")
            elif combined_sim >= 0.50:
                reasons.append(f"Moderate AI text & visual similarity ({pct}%)")
            else:
                reasons.append(f"Partial AI text & visual similarity ({pct}%)")

        elif image_sim is not None and text_sim is None:
            # Image-only (edge case)
            combined_sim = image_sim
            modality = "image_clip"
            pct = round(combined_sim * 100)
            if combined_sim >= 0.70:
                reasons.append(f"Strong AI visual match ({pct}%)")
            else:
                reasons.append(f"AI visual similarity ({pct}%)")

        elif text_sim is not None and cross_sim is not None:
            # Case B: Cross-modal (One has photo, one text-only)
            combined_sim = round(
                FUSION_WEIGHT_TEXT_CROSSMODAL * text_sim
                + FUSION_WEIGHT_CROSS_CROSSMODAL * cross_sim,
                4
            )
            modality = "cross_modal_clip"
            pct = round(combined_sim * 100)
            if combined_sim >= 0.75:
                reasons.append(f"Strong AI cross-modal photo-to-text match ({pct}%)")
            elif combined_sim >= 0.50:
                reasons.append(f"Moderate AI cross-modal photo-to-text match ({pct}%)")
            else:
                reasons.append(f"Partial AI cross-modal photo-to-text match ({pct}%)")

        elif text_sim is not None:
            # Case C: Text-only
            combined_sim = text_sim
            modality = "text_bge"
            pct = round(combined_sim * 100)
            if combined_sim >= 0.75:
                reasons.append(f"Strong AI text semantic match ({pct}%)")
            elif combined_sim >= 0.50:
                reasons.append(f"Moderate AI text semantic match ({pct}%)")
            else:
                reasons.append(f"Partial AI text semantic match ({pct}%)")

        else:
            # Case D: Missing, incompatible, or invalid vectors -> fallback to 4-factor scoring
            combined_sim = None
            modality = "fallback"

        return combined_sim, text_sim, image_sim, cross_sim, modality, reasons

    def score_pair(
        self,
        lost_item: LostItem,
        found_item: FoundItem,
    ) -> Tuple[float, float, MatchConfidence, ScoreBreakdown, List[str]]:
        """
        Executes the full hybrid scoring engine on a LostItem and FoundItem pair.
        Integrates multimodal BGE + CLIP embedding similarity with spatial, categorical,
        brand/color, and temporal alignment.

        Returns (final_score_pct, raw_score_pct, confidence, breakdown, reasons).
        Note: The score is a normalized ranking similarity index (0 to 100), not a match probability.
        """
        reasons: List[str] = []

        # 1. Multimodal Local Transformer Embedding Similarity
        emb_sim, text_sim, img_sim, cross_sim, modality, emb_reasons = (
            self.compute_multimodal_embedding_similarity(lost_item, found_item)
        )
        is_fallback = (emb_sim is None)
        reasons.extend(emb_reasons)

        # 2. Category Score & Strict Incompatibility
        cat_score, is_strictly_incompatible, cat_reasons = self.compute_category_score(
            lost_item.category, found_item.category
        )
        reasons.extend(cat_reasons)

        # 3. Location Score
        loc_score, loc_reasons = self.compute_location_score(
            lost_item.location,
            lost_item.latitude,
            lost_item.longitude,
            found_item.location,
            found_item.latitude,
            found_item.longitude,
        )
        reasons.extend(loc_reasons)

        # 4. Brand & Color Score (with AI attribute integration)
        bc_score, bc_reasons = self.compute_brand_color_score(
            lost_item.brand,
            lost_item.color,
            found_item.brand,
            found_item.color,
            meta1=lost_item.ai_metadata,
            meta2=found_item.ai_metadata,
        )
        reasons.extend(bc_reasons)

        # 5. Temporal Score
        temp_score, temp_reasons = self.compute_temporal_score(
            lost_item.date_lost,
            found_item.date_found,
        )
        reasons.extend(temp_reasons)

        # Hybrid Weighting
        if not is_fallback:
            raw_score = (
                WEIGHT_EMBEDDING * emb_sim
                + WEIGHT_CATEGORY * cat_score
                + WEIGHT_LOCATION * loc_score
                + WEIGHT_BRAND_COLOR * bc_score
                + WEIGHT_TEMPORAL * temp_score
            )
        else:
            raw_score = (
                FALLBACK_WEIGHT_CATEGORY * cat_score
                + FALLBACK_WEIGHT_LOCATION * loc_score
                + FALLBACK_WEIGHT_BRAND_COLOR * bc_score
                + FALLBACK_WEIGHT_TEMPORAL * temp_score
            )

        # Apply 0.2 penalty multiplier only for strictly incompatible categories
        if is_strictly_incompatible:
            final_score = raw_score * 0.2
            reasons.append("Category strictly incompatible (0.2x penalty applied)")
        else:
            final_score = raw_score

        raw_score_pct = round(raw_score * 100.0, 2)
        final_score_pct = round(final_score * 100.0, 2)

        # Determine confidence tier
        if final_score_pct >= THRESHOLD_HIGH:
            confidence = MatchConfidence.HIGH
        elif final_score_pct >= THRESHOLD_MEDIUM:
            confidence = MatchConfidence.MEDIUM
        else:
            confidence = MatchConfidence.LOW

        breakdown = ScoreBreakdown(
            embedding_similarity=emb_sim,
            text_similarity=text_sim,
            image_similarity=img_sim,
            cross_modal_similarity=cross_sim,
            embedding_modality=modality,
            category_score=cat_score,
            location_score=loc_score,
            brand_color_score=bc_score,
            temporal_score=temp_score,
            is_fallback=is_fallback,
            strictly_incompatible=is_strictly_incompatible,
            raw_score=raw_score_pct,
            final_score=final_score_pct,
        )

        return final_score_pct, raw_score_pct, confidence, breakdown, reasons

    def find_matches_for_lost_item(
        self,
        db: Session,
        lost_item: LostItem,
        limit: int = 10,
    ) -> ItemMatchesResponse:
        """
        Finds and ranks matching active FoundItems for a specified LostItem.
        Filters matches strictly below 35% threshold.
        Deterministic sort by (-final_score, -found_item.id).
        """
        # Only ACTIVE opposite-type items are considered
        active_found_items = (
            db.query(FoundItem)
            .filter(FoundItem.status == ItemStatus.ACTIVE)
            .all()
        )

        total_analyzed = len(active_found_items)
        scored_matches: List[Tuple[float, int, ItemMatchResult]] = []

        for candidate in active_found_items:
            final_pct, raw_pct, confidence, breakdown, reasons = self.score_pair(
                lost_item, candidate
            )

            # Filter below 35%
            if final_pct >= THRESHOLD_FILTER:
                # Sanitize item: exclude raw embedding vector
                candidate_dict = {
                    "id": candidate.id,
                    "title": candidate.title,
                    "category": candidate.category,
                    "description": candidate.description,
                    "color": candidate.color,
                    "brand": candidate.brand,
                    "location": candidate.location,
                    "storage_location": candidate.storage_location,
                    "latitude": candidate.latitude,
                    "longitude": candidate.longitude,
                    "date_found": candidate.date_found,
                    "contact_name": candidate.contact_name,
                    "contact_phone": None,  # Redacted: private contact info protected
                    "contact_email": None,  # Redacted: private contact info protected
                    "image_url": candidate.image_url,
                    "status": candidate.status,
                    "is_featured": candidate.is_featured,
                    "user_id": candidate.user_id,
                    "ai_metadata": candidate.ai_metadata,
                    "created_at": candidate.created_at,
                    "updated_at": candidate.updated_at,
                }
                match_result = ItemMatchResult(
                    matched_item=candidate_dict,
                    score=final_pct,
                    confidence=confidence,
                    breakdown=breakdown,
                    reasons=reasons,
                )
                # Sort tuple: (-score, -id) for deterministic ordering
                scored_matches.append((final_pct, candidate.id, match_result))

        # Sort deterministically
        scored_matches.sort(key=lambda x: (-x[0], -x[1]))
        top_matches = [m[2] for m in scored_matches[:limit]]

        return ItemMatchesResponse(
            source_item_id=lost_item.id,
            source_item_type="lost",
            source_item_title=lost_item.title,
            total_candidates_analyzed=total_analyzed,
            matches_count=len(top_matches),
            threshold_applied=THRESHOLD_FILTER,
            matches=top_matches,
        )

    def find_matches_for_found_item(
        self,
        db: Session,
        found_item: FoundItem,
        limit: int = 10,
    ) -> ItemMatchesResponse:
        """
        Finds and ranks matching active LostItems for a specified FoundItem.
        Filters matches strictly below 35% threshold.
        Deterministic sort by (-final_score, -lost_item.id).
        """
        # Only ACTIVE opposite-type items are considered
        active_lost_items = (
            db.query(LostItem)
            .filter(LostItem.status == ItemStatus.ACTIVE)
            .all()
        )

        total_analyzed = len(active_lost_items)
        scored_matches: List[Tuple[float, int, ItemMatchResult]] = []

        for candidate in active_lost_items:
            final_pct, raw_pct, confidence, breakdown, reasons = self.score_pair(
                candidate, found_item
            )

            # Filter below 35%
            if final_pct >= THRESHOLD_FILTER:
                # Sanitize item: exclude raw embedding vector
                candidate_dict = {
                    "id": candidate.id,
                    "title": candidate.title,
                    "category": candidate.category,
                    "description": candidate.description,
                    "color": candidate.color,
                    "brand": candidate.brand,
                    "location": candidate.location,
                    "latitude": candidate.latitude,
                    "longitude": candidate.longitude,
                    "date_lost": candidate.date_lost,
                    "reward": candidate.reward,
                    "contact_name": candidate.contact_name,
                    "contact_phone": None,  # Redacted: private contact info protected
                    "contact_email": None,  # Redacted: private contact info protected
                    "image_url": candidate.image_url,
                    "status": candidate.status,
                    "is_featured": candidate.is_featured,
                    "user_id": candidate.user_id,
                    "ai_metadata": candidate.ai_metadata,
                    "created_at": candidate.created_at,
                    "updated_at": candidate.updated_at,
                }
                match_result = ItemMatchResult(
                    matched_item=candidate_dict,
                    score=final_pct,
                    confidence=confidence,
                    breakdown=breakdown,
                    reasons=reasons,
                )
                # Sort tuple: (-score, -id) for deterministic ordering
                scored_matches.append((final_pct, candidate.id, match_result))

        # Sort deterministically
        scored_matches.sort(key=lambda x: (-x[0], -x[1]))
        top_matches = [m[2] for m in scored_matches[:limit]]

        return ItemMatchesResponse(
            source_item_id=found_item.id,
            source_item_type="found",
            source_item_title=found_item.title,
            total_candidates_analyzed=total_analyzed,
            matches_count=len(top_matches),
            threshold_applied=THRESHOLD_FILTER,
            matches=top_matches,
        )


matching_service = MatchingService()
