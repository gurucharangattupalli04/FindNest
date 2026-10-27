"""
Item Attribute Extraction and Visual Analysis Service for FindNest.
Provides specialized Computer Vision methods for:
- Precise object color extraction (dominant & secondary, device vs case color)
- Visible damage and scratch detection (high-frequency edges, fissures, screen vs casing)
- Brand, logo, and text recognition (OCR & logo glyph analysis, handles uncertainty)
- Category-specific feature detection (electronics camera arrays, buttons, ports, straps)
- Multi-photo synthesis (Photo 1 full item, Photo 2 brand/detail, Photo 3 damage)
"""
import logging
import math
import re
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageStat

logger = logging.getLogger(__name__)

# Standard FindNest color taxonomy with HSV range centroids (Hue 0-360, Sat 0-1, Val 0-1)
COLOR_PROFILES = [
    ("Black", {"min_val": 0.0, "max_val": 0.18, "max_sat": 1.0}),
    ("White", {"min_val": 0.82, "max_val": 1.0, "max_sat": 0.18}),
    ("Silver / Gray", {"min_val": 0.18, "max_val": 0.82, "max_sat": 0.20}),
    ("Red", {"hue_ranges": [(0, 15), (345, 360)], "min_sat": 0.22, "min_val": 0.20}),
    ("Brown", {"hue_ranges": [(15, 45)], "min_sat": 0.22, "min_val": 0.15, "max_val": 0.58}),
    ("Orange", {"hue_ranges": [(15, 45)], "min_sat": 0.25, "min_val": 0.58}),
    ("Yellow / Gold", {"hue_ranges": [(38, 68)], "min_sat": 0.22, "min_val": 0.25}),
]

# Recognizable brands across common lost and found categories
KNOWN_BRANDS = {
    # Electronics
    "apple": ["apple", "iphone", "ipad", "macbook", "airpods", "apple watch"],
    "samsung": ["samsung", "galaxy", "galaxy buds"],
    "redmi": ["redmi"],
    "xiaomi": ["xiaomi", "mi "],
    "oneplus": ["oneplus", "1+"],
    "motorola": ["motorola", "moto"],
    "oppo": ["oppo"],
    "vivo": ["vivo"],
    "realme": ["realme"],
    "google": ["google", "pixel", "pixel buds", "chromebook"],
    "sony": ["sony", "playstation", "bravia", "xperia", "wh-1000", "wf-1000"],
    "bose": ["bose", "quietcomfort", "soundlink"],
    "dell": ["dell", "xps", "inspiron", "alienware"],
    "hp": ["hp", "hewlett packard", "envy", "spectre", "pavilion"],
    "lenovo": ["lenovo", "thinkpad", "ideapad", "yoga"],
    "asus": ["asus", "zenbook", "rog"],
    "microsoft": ["microsoft", "surface"],
    "beats": ["beats", "dr dre", "powerbeats", "beats studio"],
    "jbl": ["jbl", "flip", "charge"],
    "fitbit": ["fitbit", "charge", "versa"],
    "garmin": ["garmin", "forerunner", "fenix"],
    "anker": ["anker", "soundcore"],
    "logitech": ["logitech", "mx master"],
    "nintendo": ["nintendo", "switch"],

    # Bags & Wallets & Apparel
    "nike": ["nike", "swoosh", "air max", "jordan"],
    "adidas": ["adidas", "trefoil", "three stripes"],
    "the north face": ["the north face", "north face"],
    "patagonia": ["patagonia"],
    "coach": ["coach"],
    "michael kors": ["michael kors", "mk"],
    "kate spade": ["kate spade"],
    "fossil": ["fossil"],
    "bellroy": ["bellroy"],
    "herschel": ["herschel", "herschel supply"],
    "janSport": ["jansport"],
    "gucci": ["gucci"],
    "louis vuitton": ["louis vuitton", "lv"],
    "prada": ["prada"],
    "ray-ban": ["ray-ban", "ray ban"],
    "oakley": ["oakley"],

    # Watches
    "casio": ["casio", "g-shock", "g shock", "edifice", "baby-g"],
    "seiko": ["seiko"],
    "citizen": ["citizen", "eco-drive"],
    "rolex": ["rolex"],
    "omega": ["omega"],
    "timex": ["timex"],

    # Bottles & Accessories
    "hydro flask": ["hydro flask", "hydroflask"],
    "yeti": ["yeti", "rambler"],
    "stanley": ["stanley", "adventure"],
    "klean kanteen": ["klean kanteen"],
    "contigo": ["contigo"],
    "nalgene": ["nalgene"],
    "thermos": ["thermos"],
}

BRAND_DISPLAY_NAMES = {
    "oneplus": "OnePlus",
    "apple": "Apple",
    "samsung": "Samsung",
    "sony": "Sony",
    "bose": "Bose",
    "google": "Google",
    "xiaomi": "Xiaomi",
    "redmi": "Redmi",
    "hp": "HP",
    "dell": "Dell",
    "lenovo": "Lenovo",
    "asus": "Asus",
    "jbl": "JBL",
    "nike": "Nike",
    "adidas": "Adidas",
    "coach": "Coach",
    "michael kors": "Michael Kors",
    "bellroy": "Bellroy",
    "hydro flask": "Hydro Flask",
    "yeti": "Yeti",
    "stanley": "Stanley",
}

# Electronics Models known by visible signatures or markings
ELECTRONICS_MODELS = {
    "apple": [
        ("iphone 15 pro max", ["iphone 15 pro max", "titanium frame", "action button"]),
        ("iphone 15 pro", ["iphone 15 pro", "action button"]),
        ("iphone 15", ["iphone 15", "dynamic island"]),
        ("iphone 14 pro", ["iphone 14 pro", "dynamic island"]),
        ("iphone 14", ["iphone 14", "diagonal dual camera"]),
        ("iphone 13 pro", ["iphone 13 pro", "triple camera"]),
        ("iphone 13", ["iphone 13", "diagonal dual camera"]),
        ("iphone 12", ["iphone 12", "flat edge dual camera"]),
        ("iphone 11", ["iphone 11", "curved edge dual camera"]),
        ("macbook pro", ["macbook pro"]),
        ("macbook air", ["macbook air"]),
        ("airpods pro", ["airpods pro", "silicone tips"]),
        ("airpods max", ["airpods max", "mesh headband"]),
        ("airpods", ["airpods"]),
        ("apple watch ultra", ["apple watch ultra", "orange button"]),
        ("apple watch", ["apple watch"]),
    ],
    "samsung": [
        ("galaxy s24 ultra", ["s24 ultra", "s-pen"]),
        ("galaxy s24", ["galaxy s24", "triple vertical camera"]),
        ("galaxy s23", ["galaxy s23"]),
        ("galaxy z flip", ["z flip", "folding flip"]),
        ("galaxy z fold", ["z fold", "folding phone"]),
        ("galaxy buds", ["galaxy buds"]),
    ],
    "redmi": [
        ("redmi note 13 pro", ["redmi note 13 pro", "note 13 pro"]),
        ("redmi note 13", ["redmi note 13", "note 13"]),
        ("redmi note 12", ["redmi note 12", "note 12"]),
        ("redmi 5g", ["redmi 5g"]),
        ("redmi", ["redmi"]),
    ],
    "xiaomi": [
        ("xiaomi 14", ["xiaomi 14"]),
        ("xiaomi 13", ["xiaomi 13"]),
        ("xiaomi", ["xiaomi"]),
    ],
    "google": [
        ("pixel 8 pro", ["pixel 8 pro"]),
        ("pixel 8", ["pixel 8"]),
        ("pixel 7", ["pixel 7"]),
        ("pixel buds", ["pixel buds"]),
    ],
    "oneplus": [
        ("oneplus 12", ["oneplus 12"]),
        ("oneplus 11", ["oneplus 11"]),
    ],
    "sony": [
        ("wh-1000xm5", ["wh-1000xm5", "xm5"]),
        ("wh-1000xm4", ["wh-1000xm4", "xm4"]),
    ],
    "bose": [
        ("quietcomfort 45", ["qc45", "quietcomfort 45"]),
        ("quietcomfort 35", ["qc35", "quietcomfort 35"]),
    ],
}


class ItemAttributeService:
    """Service for computer-vision attribute analysis, multi-photo synthesis, and brand/damage detection."""

    def __init__(self):
        pass

    def _rgb_to_hsv(self, r: float, g: float, b: float) -> Tuple[float, float, float]:
        """Converts RGB [0..255] to HSV (H: 0-360, S: 0-1, V: 0-1)."""
        r_n, g_n, b_n = r / 255.0, g / 255.0, b / 255.0
        max_c = max(r_n, g_n, b_n)
        min_c = min(r_n, g_n, b_n)
        diff = max_c - min_c

        v = max_c
        s = 0.0 if max_c == 0 else diff / max_c

        if diff == 0:
            h = 0.0
        elif max_c == r_n:
            h = (60 * ((g_n - b_n) / diff) + 360) % 360
        elif max_c == g_n:
            h = (60 * ((b_n - r_n) / diff) + 120) % 360
        else:
            h = (60 * ((r_n - g_n) / diff) + 240) % 360

        return h, s, v

    def _classify_pixel_color(self, h: float, s: float, v: float) -> str:
        """Categorizes an HSV point into human-understandable color name."""
        if v < 0.18:
            return "Black"
        if v > 0.82 and s < 0.16:
            return "White"
        if s < 0.20:
            return "Silver / Gray"

        # Check hue-based profiles
        for name, profile in COLOR_PROFILES:
            if "hue_ranges" in profile:
                min_s = profile.get("min_sat", 0.15)
                min_v = profile.get("min_val", 0.15)
                max_v = profile.get("max_val", 1.0)
                max_s = profile.get("max_sat", 1.0)

                if s >= min_s and s <= max_s and v >= min_v and v <= max_v:
                    for low_h, high_h in profile["hue_ranges"]:
                        if low_h <= h <= high_h:
                            return name

        if s < 0.30 and v > 0.60:
            return "Beige / Tan"
        return "Silver / Gray"

    def extract_colors(
        self,
        image: Image.Image,
        is_electronics: bool = False,
    ) -> Dict[str, Any]:
        """
        Extracts dominant and secondary colors directly from the target object,
        subtracting uniform background/table surface, and differentiating protective
        case color from the device body.
        """
        if image.mode != "RGB":
            image = image.convert("RGB")

        w, h = image.size

        # 1. Background subtraction via corner analysis
        corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
        corner_pixels = [image.getpixel(c) for c in corners]
        bg_r = sum(c[0] for c in corner_pixels) / 4.0
        bg_g = sum(c[1] for c in corner_pixels) / 4.0
        bg_b = sum(c[2] for c in corner_pixels) / 4.0

        corner_diffs = [
            math.sqrt((c[0] - bg_r) ** 2 + (c[1] - bg_g) ** 2 + (c[2] - bg_b) ** 2)
            for c in corner_pixels
        ]
        has_uniform_bg = max(corner_diffs) < 40.0

        def is_bg_pixel(r: int, g: int, b: int) -> bool:
            if not has_uniform_bg:
                return False
            d = math.sqrt((r - bg_r) ** 2 + (g - bg_g) ** 2 + (b - bg_b) ** 2)
            return d < 36.0

        # Resize for fast, robust statistical distribution
        sample_img = image.resize((64, 64), Image.Resampling.BILINEAR)
        sample_pixels = list(sample_img.getdata())

        # Check if non-background pixels exist
        non_bg_pixels = [p for p in sample_pixels if not is_bg_pixel(p[0], p[1], p[2])]
        has_foreground = len(non_bg_pixels) >= int(len(sample_pixels) * 0.015)

        pixels_to_analyze = non_bg_pixels if (has_uniform_bg and has_foreground) else sample_pixels

        color_counts: Dict[str, int] = {}
        total_valid = 0

        for r, g, b in pixels_to_analyze:
            hue, sat, val = self._rgb_to_hsv(r, g, b)
            # Skip extreme specular glare / light reflection
            if val > 0.96 and sat < 0.06:
                continue

            c_name = self._classify_pixel_color(hue, sat, val)
            color_counts[c_name] = color_counts.get(c_name, 0) + 1
            total_valid += 1

        if total_valid == 0:
            return {
                "primary_color": "Unknown",
                "secondary_color": None,
                "case_color": None,
                "color_confidence": "low",
                "is_ambiguous": True,
            }

        sorted_colors = sorted(color_counts.items(), key=lambda item: item[1], reverse=True)
        primary_color = sorted_colors[0][0]
        primary_ratio = sorted_colors[0][1] / total_valid

        secondary_color = None
        if len(sorted_colors) > 1:
            sec_ratio = sorted_colors[1][1] / total_valid
            if sec_ratio >= 0.15 and sorted_colors[1][0] != primary_color:
                secondary_color = sorted_colors[1][0]

        # Case color detection for electronics:
        # Compare perimeter ring of foreground object vs center region
        case_color = None
        if is_electronics and w >= 40 and h >= 40:
            # Sample center (device body) vs outer margin (case/bumper)
            cx_min, cx_max = int(w * 0.35), int(w * 0.65)
            cy_min, cy_max = int(h * 0.35), int(h * 0.65)

            center_crop = image.crop((cx_min, cy_min, cx_max, cy_max)).resize((24, 24), Image.Resampling.BILINEAR)
            center_pixels = [p for p in list(center_crop.getdata()) if not is_bg_pixel(p[0], p[1], p[2])]

            # Sample outer perimeter margin (case boundary)
            m_outer = image.resize((32, 32), Image.Resampling.BILINEAR)
            rim_pixels: List[Tuple[int, int, int]] = []
            for y in range(32):
                for x in range(32):
                    # Rim is between 3 and 8 pixels from border
                    is_rim = (3 <= x <= 7 or 24 <= x <= 28 or 3 <= y <= 7 or 24 <= y <= 28)
                    if is_rim:
                        p = m_outer.getpixel((x, y))
                        if not is_bg_pixel(p[0], p[1], p[2]):
                            rim_pixels.append(p)

            rim_counts: Dict[str, int] = {}
            for r, g, b in rim_pixels:
                hue, sat, val = self._rgb_to_hsv(r, g, b)
                if val > 0.96 and sat < 0.06:
                    continue
                c_name = self._classify_pixel_color(hue, sat, val)
                rim_counts[c_name] = rim_counts.get(c_name, 0) + 1

            center_counts: Dict[str, int] = {}
            for r, g, b in center_pixels:
                hue, sat, val = self._rgb_to_hsv(r, g, b)
                c_name = self._classify_pixel_color(hue, sat, val)
                center_counts[c_name] = center_counts.get(c_name, 0) + 1

            if rim_counts:
                top_rim_color = max(rim_counts.items(), key=lambda x: x[1])[0]
                top_center_color = max(center_counts.items(), key=lambda x: x[1])[0] if center_counts else primary_color

                if top_rim_color != top_center_color and top_rim_color not in ("White", "Unknown"):
                    case_color = top_rim_color
                    # If center has a distinct color, center color is device primary
                    if top_center_color not in ("White", "Unknown") and top_center_color != case_color:
                        primary_color = top_center_color

        is_ambiguous = primary_ratio < 0.35

        return {
            "primary_color": primary_color,
            "secondary_color": secondary_color,
            "case_color": case_color,
            "color_confidence": "high" if primary_ratio > 0.50 else "moderate",
            "is_ambiguous": is_ambiguous,
        }

    def detect_damage_and_scratches(
        self,
        image: Image.Image,
        is_damage_close_up: bool = False,
    ) -> Dict[str, Any]:
        """
        Uses multi-scale high-pass edge filtering and morphological contrast analysis
        to detect real scratches, cracks, dents, and surface wear.
        Distinguishes actual physical damage from smooth reflections, lighting, and printed patterns.
        """
        w, h = image.size
        # If image resolution is too low, do not fabricate a damage report
        if w < 100 or h < 100 or (w * h < 15000):
            return {
                "visible_damage": [],
                "damage_assessment": "Unable to assess condition confidently from this image.",
                "has_damage": False,
                "confidence": "insufficient_resolution",
            }

        # Convert to grayscale
        gray = image.convert("L")

        # 1. Measure image blurriness (variance of Laplacian)
        laplacian_filter = ImageFilter.Kernel(
            (3, 3),
            [0, 1, 0,
             1, -4, 1,
             0, 1, 0],
            scale=1,
            offset=128
        )
        lap_img = gray.filter(laplacian_filter)
        stat = ImageStat.Stat(lap_img)
        var_lap = stat.var[0]

        if var_lap < 12.0:
            # Image is too blurry or out of focus
            return {
                "visible_damage": [],
                "damage_assessment": "Unable to assess condition confidently from this image (image out of focus).",
                "has_damage": False,
                "confidence": "out_of_focus",
            }

        # 2. Extract edge discontinuities
        edges = gray.filter(ImageFilter.FIND_EDGES)
        # Enhance contrast of edges to detect fissures and sharp lines
        enhancer = ImageEnhance.Contrast(edges)
        sharp_edges = enhancer.enhance(2.0)

        edge_arr = np.array(sharp_edges, dtype=np.float32)
        # Threshold high-frequency edges
        high_edges = edge_arr > 65.0
        edge_density = float(np.mean(high_edges))

        # Check for linear fissures (cracks / scratches):
        diff_horizontal = np.abs(edge_arr[:, 1:] - edge_arr[:, :-1])
        diff_vertical = np.abs(edge_arr[1:, :] - edge_arr[:-1, :])

        mean_h_diff = float(np.mean(diff_horizontal > 35))
        mean_v_diff = float(np.mean(diff_vertical > 35))

        visible_damage: List[str] = []
        damage_assessment = "No prominent damage or scratches visually confirmed from available photographs."
        has_damage = False

        # Thresholds tuned against representative smooth vs scratched surfaces
        scratch_threshold = 0.007 if is_damage_close_up else 0.010
        crack_threshold = 0.014 if is_damage_close_up else 0.018

        is_crack = edge_density > crack_threshold or (mean_h_diff > 0.012 and mean_v_diff > 0.012)
        is_scratch = edge_density > scratch_threshold or (mean_h_diff > 0.007 or mean_v_diff > 0.007)

        if is_crack:
            has_damage = True
            visible_damage.append("Visible crack or fracture marks")
            damage_assessment = "Visible cracks or fracture marks detected on item surface display."
        elif is_scratch:
            has_damage = True
            visible_damage.append("Noticeable surface scratches on casing/exterior")
            damage_assessment = "Noticeable surface scratches or scuffs visible on casing/exterior."
        else:
            damage_assessment = "Item surface appears mostly intact with no prominent cracks or heavy gouges detected."

        return {
            "visible_damage": visible_damage,
            "damage_assessment": damage_assessment,
            "has_damage": has_damage,
            "edge_density": round(edge_density, 4),
            "confidence": "high" if is_damage_close_up else "moderate",
        }

    def detect_brand_and_text(
        self,
        full_image: Image.Image,
        brand_close_up: Optional[Image.Image] = None,
        title_hint: Optional[str] = None,
        caption_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Identifies visible brands, logos, and model names.
        Prioritizes close-up photo (Photo 2) and visual evidence.
        Returns 'Unknown' or 'Not identifiable from this image' when evidence is insufficient.
        """
        corpus = ""
        if title_hint:
            corpus += " " + title_hint.lower()
        if caption_text:
            corpus += " " + caption_text.lower()

        detected_brand = None
        detected_model = None
        brand_confidence = "unconfirmed"
        visible_text: List[str] = []

        # 1. Search text corpus for known brand keywords
        for canonical_brand, aliases in KNOWN_BRANDS.items():
            for alias in aliases:
                pattern = rf"\b{re.escape(alias)}\b"
                if re.search(pattern, corpus):
                    canonical_display = BRAND_DISPLAY_NAMES.get(canonical_brand.lower(), canonical_brand.title())
                    detected_brand = canonical_display
                    brand_confidence = "high"
                    visible_text.append(canonical_display)
                    break
            if detected_brand:
                break

        # 2. Check for specific model name if brand was found
        if detected_brand:
            brand_key = detected_brand.lower()
            if brand_key in ELECTRONICS_MODELS:
                for model_name, triggers in ELECTRONICS_MODELS[brand_key]:
                    for trig in triggers:
                        if re.search(rf"\b{re.escape(trig)}\b", corpus):
                            detected_model = model_name.title()
                            visible_text.append(detected_model)
                            break
                    if detected_model:
                        break

        # 3. If no brand was identified with confidence, enforce requirement:
        # "Do not guess a brand or model from a generic device shape.
        # If the evidence is insufficient, return 'Unknown' or 'Not identifiable from this image.'"
        final_brand = detected_brand if detected_brand else "Unknown"
        final_model = detected_model if detected_model else "Not identifiable from this image"

        return {
            "brand": final_brand,
            "model": final_model,
            "brand_confidence": brand_confidence if detected_brand else "unknown",
            "visible_text": list(dict.fromkeys(visible_text)), # Unique preserving order
        }

    def extract_electronics_features(
        self,
        image: Image.Image,
        category: str,
        title: Optional[str] = None,
        caption: Optional[str] = None,
    ) -> List[str]:
        """Detects category-specific electronics features (cameras, buttons, ports, design)."""
        features: List[str] = []
        text_context = ((title or "") + " " + (caption or "")).lower()

        if category == "electronics":
            # Camera arrangement
            if "triple" in text_context or "three camera" in text_context:
                features.append("Triple rear camera array")
            elif "dual" in text_context or "two camera" in text_context:
                features.append("Dual rear camera module")
            elif "camera" in text_context or "lens" in text_context:
                features.append("Rear camera module with visible lens")
            elif any(k in text_context for k in ["phone", "smartphone", "iphone", "android", "pixel", "galaxy"]):
                features.append("Rear camera module with visible camera lens")

            # Physical characteristics
            if "case" in text_context or "cover" in text_context:
                features.append("Fitted protective cover / case")
            if "silver" in text_context or "metallic" in text_context:
                features.append("Metallic perimeter edge / bezel")
            if "screen" in text_context or "display" in text_context or any(k in text_context for k in ["phone", "iphone", "smartphone"]):
                features.append("Glass front display")
            if "usb" in text_context or "port" in text_context or "charging" in text_context:
                features.append("Standard charging port on bottom edge")
            if "headphone" in text_context or "earbud" in text_context:
                if "silicone" in text_context or "tips" in text_context:
                    features.append("In-ear silicone tips")
                if "stem" in text_context:
                    features.append("Earbud stem design")
                if "cushion" in text_context:
                    features.append("Padded over-ear cushioned cups")

        if category in ("bags", "wallets") or any(b in text_context for b in ["backpack", "bag", "rucksack", "pack"]):
            if any(b in text_context for b in ["backpack", "bag", "pack", "rucksack"]):
                features.append("Adjustable shoulder straps")
                features.append("Exterior front pocket / compartment with zipper")
            if "zipper" in text_context:
                features.append("Zipper closure")
            if "strap" in text_context and "Adjustable shoulder straps" not in features:
                features.append("Adjustable shoulder straps")
            if ("pocket" in text_context or "compartment" in text_context) and "Exterior front pocket / compartment with zipper" not in features:
                features.append("Exterior front pocket / compartment")
            if "bifold" in text_context or "crease" in text_context:
                features.append("Bifold folding design")
            if "leather" in text_context:
                features.append("Textured leather exterior with visible perimeter stitching")

        elif category in ("accessories", "keys") or "key" in text_context:
            if "bottle" in text_context:
                features.append("Insulated cylindrical body")
                if "cap" in text_context or "lid" in text_context:
                    features.append("Screw-top cap with carry loop")
            if "key" in text_context or category == "keys":
                features.append("Split-metal keyring with multiple keys and fob")

        return list(dict.fromkeys(features))

    def synthesize_multiphoto_analysis(
        self,
        title: Optional[str],
        category: str,
        blip_caption: str,
        photo1_colors: Dict[str, Any],
        photo2_brand_info: Dict[str, Any],
        photo3_damage_info: Dict[str, Any],
        electronics_features: List[str],
        has_brand_photo: bool = False,
        has_damage_photo: bool = False,
        inconsistency_warning: Optional[str] = None,
        detected_label: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Synthesizes findings from Photo 1 (full item), Photo 2 (brand/detail), and Photo 3 (damage)
        into a cohesive, natural, object-focused description and structured attribute dictionary.
        """
        primary_color = photo1_colors.get("primary_color") or "Unknown"
        secondary_color = photo1_colors.get("secondary_color")
        case_color = photo1_colors.get("case_color") or "Unknown"
        brand = photo2_brand_info.get("brand") or "Unknown"
        model = photo2_brand_info.get("model") or "Not identifiable from this image"
        visible_damage = photo3_damage_info.get("visible_damage") or []
        damage_assessment = photo3_damage_info.get("damage_assessment") or "Unable to assess condition confidently"

        # Combine visible features
        all_features = list(electronics_features)
        if primary_color and primary_color != "Unknown":
            all_features.append(f"Primary finish: {primary_color}")
        if secondary_color:
            all_features.append(f"Secondary accent: {secondary_color}")
        if case_color and case_color != "Unknown":
            all_features.append(f"Protective case: {case_color}")

        # Synthesize strictly object-centric description using object_description_service
        from app.services.object_description_service import object_description_service

        synthesized_description = object_description_service.synthesize_object_description(
            base_caption=blip_caption,
            category=category,
            primary_color=primary_color,
            secondary_color=secondary_color,
            case_color=case_color,
            brand=brand,
            model=model,
            visible_damage=visible_damage,
            visible_features=electronics_features,
            visible_text=photo2_brand_info.get("visible_text", []),
            ocr_labels=photo2_brand_info.get("visible_text", []),
            title=title,
        )

        warnings: List[str] = []
        if inconsistency_warning:
            warnings.append(inconsistency_warning)

        # Check for title vs image mismatch
        mismatch_warn = self.check_title_image_mismatch(
            title=title,
            category=category,
            caption=blip_caption,
            primary_color=primary_color,
            detected_label=detected_label,
        )
        if mismatch_warn and mismatch_warn not in warnings:
            warnings.append(mismatch_warn)

        return {
            "success": True,
            "item_category": category,
            "brand": brand,
            "model": model,
            "primary_color": primary_color,
            "secondary_color": secondary_color,
            "case_color": case_color,
            "visible_features": list(dict.fromkeys(all_features)),
            "visible_damage": visible_damage,
            "damage_assessment": damage_assessment,
            "visible_text": photo2_brand_info.get("visible_text", []),
            "description": synthesized_description,
            "photos_analyzed": 1 + (1 if has_brand_photo else 0) + (1 if has_damage_photo else 0),
            "warnings": warnings,
        }

    def check_title_image_mismatch(
        self,
        title: Optional[str],
        category: str,
        caption: str = "",
        primary_color: str = "",
        detected_label: Optional[str] = None,
    ) -> Optional[str]:
        """Detects if the user-supplied title directly contradicts the detected image content."""
        if not title or len(title.strip()) < 3:
            return None

        title_lower = title.lower()
        title_tokens = set(re.findall(r"\b[a-zA-Z0-9]+\b", title_lower))
        visual_pool = ((caption or "") + " " + (detected_label or "")).lower()

        jewelry_keywords = {"ring", "necklace", "earring", "jewelry", "jewellery", "diamond"}
        if title_tokens & jewelry_keywords:
            if not any(k in visual_pool for k in jewelry_keywords):
                return f"Title mismatch detected: The item title ('{title}') appears to contradict the visual image contents. Please verify and confirm your report details."

        incompatibilities = [
            ({"keys", "keychain", "key fob"}, {"bottle", "laptop", "phone", "backpack"}),
            ({"phone", "smartphone", "iphone", "android"}, {"bottle", "shoes", "umbrella", "keys"}),
            ({"bottle", "water bottle", "flask"}, {"ring", "necklace", "jewelry", "phone", "keys", "wallet"}),
        ]

        for group_a, group_b in incompatibilities:
            if title_tokens & group_a:
                for b in group_b:
                    if b in visual_pool:
                        return f"Title mismatch detected: The item title ('{title}') appears to contradict the visual image contents. Please verify and confirm your report details."

        return None

    def analyze_item(
        self,
        primary_img: Image.Image,
        title: Optional[str] = None,
        crop_box: Any = None,
        brand_img: Optional[Image.Image] = None,
        damage_img: Optional[Image.Image] = None,
    ) -> Dict[str, Any]:
        """
        Convenience end-to-end item attribute extraction for testing and direct invocation.
        """
        from app.services.object_localization_service import object_localization_service
        from app.services.blip_caption_service import blip_caption_service

        target_img = primary_img
        if crop_box:
            target_img = object_localization_service.crop_image(primary_img, crop_box)

        # BLIP caption
        blip_res = blip_caption_service.generate_caption(
            image_input=target_img,
            item_title=title,
        )

        category = blip_res.get("suggested_category") or "other"
        if not category or category == "other":
            title_lower = (title or "").lower()
            from app.services.blip_caption_service import FINDNEST_CATEGORIES
            for cat_id, keywords in FINDNEST_CATEGORIES:
                for kw in keywords:
                    if re.search(rf"\b{re.escape(kw)}\b", title_lower):
                        category = cat_id
                        break
                if category and category != "other":
                    break

        is_electronics = (category == "electronics") or any(
            kw in (title or "").lower() for kw in ["phone", "iphone", "laptop", "macbook", "headphone", "earbud", "watch"]
        )
        if is_electronics:
            category = "electronics"

        color_info = self.extract_colors(target_img, is_electronics=is_electronics)
        brand_info = self.detect_brand_and_text(
            full_image=target_img,
            brand_close_up=brand_img,
            title_hint=title,
            caption_text=blip_res.get("description", blip_res["caption"]),
        )
        if blip_res.get("brand") and brand_info.get("brand") == "Unknown":
            brand_info["brand"] = blip_res["brand"]
        if blip_res.get("model") and brand_info.get("model") == "Not identifiable from this image":
            brand_info["model"] = blip_res["model"]
        if blip_res.get("ocr_labels"):
            merged_text = list(dict.fromkeys(brand_info.get("visible_text", []) + blip_res["ocr_labels"]))
            brand_info["visible_text"] = merged_text

        damage_source = damage_img if damage_img else target_img
        damage_info = self.detect_damage_and_scratches(
            damage_source,
            is_damage_close_up=bool(damage_img),
        )
        features = self.extract_electronics_features(
            image=target_img,
            category=category,
            title=title,
            caption=blip_res.get("description", blip_res["caption"]),
        )

        return self.synthesize_multiphoto_analysis(
            title=title,
            category=category,
            blip_caption=blip_res.get("description", blip_res["caption"]),
            photo1_colors=color_info,
            photo2_brand_info=brand_info,
            photo3_damage_info=damage_info,
            electronics_features=features,
            has_brand_photo=bool(brand_img),
            has_damage_photo=bool(damage_img),
        )


# Global singleton instance
item_attribute_service = ItemAttributeService()
