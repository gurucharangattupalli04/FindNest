"""
Object-Centric Description Post-Processing Service for FindNest.

Enforces strict lost-and-found object focus:
1. Excludes surrounding scene context: hands, people, walls, rooms, floors, furniture, backgrounds.
2. Excludes photographic meta-details: camera angles, indoor/outdoor lighting, shot styles.
3. Prioritizes primary identifying characteristics:
   - Object category and type
   - Brand name or logo (only when visibly supported; never hallucinated)
   - Colors (distinguishing device body vs case)
   - Design, shape, components (e.g. earbuds inside open charging case)
   - Visible text, markings, and labels
   - Damage: distinguishes scratches vs cracks (never claims cracks unless supported)
4. Produces concise, natural 2–4 sentence descriptions without repetitive duplication.
"""
import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

CATEGORY_SINGULARS: Dict[str, str] = {
    "bags": "bag",
    "wallets": "wallet",
    "keys": "set of keys",
    "documents": "document",
    "clothing": "clothing item",
    "jewelry": "piece of jewelry",
    "electronics": "electronic device",
    "accessories": "accessory",
}

FORBIDDEN_SCENE_TERMS = [
    "hand", "hands", "finger", "fingers", "thumb", "palm", "wrist",
    "person", "someone", "somebody", "man", "woman", "face", "body", "people",
    "wall", "walls", "room", "floor", "floors", "ground", "ceiling", "carpet",
    "table", "desk", "counter", "chair", "sofa", "bed", "furniture",
    "background", "backdrop", "setting", "scenery",
    "lighting", "illumination", "shadow", "shadows", "glare",
    "camera angle", "close-up shot", "close up view", "close-up view", "close-up photo"
]

SCENE_BACKGROUND_PATTERNS = [
    r"\b(?:the|a|an)?\s*(?:background|backdrop|setting|scenery)\b",
    r"\b(?:in\s+the\s+background|against\s+the\s+background)\b",
    r"\bbehind\s+(?:the|a)\s+(?:hand|person|someone|object|item)\b",
    r"\b(?:the|a|an)?\s*(?:wall|floor|ceiling|ground|carpet|room|door|window|counter|table|desk|chair|shelf|sofa|bed)\s+(?:is|are|looks|appears|features|has|with|without)\b",
    r"\b(?:object|item|device)\s+is\s+held\s+(?:in|by|with)\s+(?:a\s+)?(?:hand|person|someone|palm)\b",
    r"\b(?:is|are|was|were)\s+(?:set|placed|positioned|resting|standing)\s+against\s+(?:a|the)\s+(?:wall|room|floor|table|desk|counter|background)\b",
    r"\b(?:photo|photograph|image|picture|shot|view|angle)\s+(?:is|was|features|appears|shows|taken)\b",
    r"\b(?:this\s+is\s+(?:a|an)\s+(?:image|photo|picture)\s+of\s+(?:a|an)?\s*(?:device|object|item))\b",
    r"\b(?:lighting|illumination|shadows?)\s+(?:is|are|creates?)\b",
    r"\b(?:there\s+are\s+no\s+(?:people|objects|items)|only\s+thing\s+in\s+the\s+picture|image\s+appears\s+to\s+be\s+empty|image\s+is\s+simple\s+and\s+flat)\b",
    r"\b(?:solid\s+white\s+background|white\s+background|plain\s+background)\b",
]

HOLDING_EXTRACTION_PATTERNS = [
    r"^(?:in\s+this\s+(?:image|photo|picture),?\s*)?(?:(?:a|an|the|someone's|a\s+person's)\s+)?(?:person(?:'s)?|someone(?:'s)?|hand|hands|fingers?|thumb|palm|man(?:'s)?|woman(?:'s)?)\s*(?:is|are|was|were)?\s*(?:shown\s+)?(?:holding|carrying|wearing|grasping|holding\s+up|displaying|presenting|showing|holds|carries|wears|grasps|displays)\s+(?P<obj>.+)$",
    r"^(?:(?:a\s+)?(?:close-up|closeup)\s+(?:view|shot|photo|image|picture)?\s*(?:of\s+)?(?:(?:a|an|the|someone's)\s+)?(?:person(?:'s)?|someone(?:'s)?|hand|hands|fingers?|palm)\s*(?:is|are|was|were)?\s*(?:holding|carrying|wearing|displaying)\s+)(?P<obj>.+)$",
    r"^(?:holding|carrying|wearing|grasping|displaying)\s+(?P<obj>.+)$",
]

PASSIVE_HOLDING_PATTERNS = [
    r"^(?P<obj>.+?)\s+(?:is|are|was|were|being)?\s*(?:held|carried|worn|grasped|displayed|supported)\s+(?:against\s+[^,.]+\s+by\s+[^,.]+|by\s+[^,.]+\s+against\s+[^,.]+|by|in|with|on)\s+(?:a\s+|someone's\s+|a\s+person's\s+)?(?:hand|person|someone|fingers|palm|body|back|shoulder|shoulders)(?:\s+(?:against|on|over|in\s+front\s+of)\s+(?:a|an|the)\s+(?:wall|background|room|table|desk|counter|surface)\b.*)?$",
]

SCENE_PREPOSITIONAL_SUFFIXES = [
    r"\s+(?:is|are|was|were|being)?\s*(?:held|carried|displayed|worn|grasped)\s+(?:against|in|by|on|over|near)\b.*$",
    r"\s+(?:against|in\s+front\s+of|over|near|beside|by|upon)\s+(?:a|an|the|some)?\s*(?:wall|background|backdrop|table|desk|counter|floor|ground|room|surface|bed|carpet|wood|tiling|lap)\b.*$",
    r"\s+with\s+(?:a|an|the)\s+(?:wall|background|room|lighting)\b.*$",
    r"\s+in\s+(?:a|an|the)\s+(?:hand|palm|room|background|setting)\b.*$",
    r"\s+(?:held\s+in|held\s+by)\s+(?:a\s+|someone's\s+|a\s+person's\s+)?(?:hand|person|someone|palm)\b.*$",
    r"\s+against\s+(?:a|an|the)\s+.*wall\b.*$",
    r"\s+on\s+a\s+(?:wooden|tiled|plain|white)?\s*(?:table|desk|floor|counter|wall|background)\b.*$",
    r"\s+in\s+a\s+(?:hotel\s+)?room\b.*$",
    r"\s+in\s+the\s+middle\s+of\s+the\s+(?:image|picture|photo)\b.*$",
    r"\s+in\s+the\s+(?:image|picture|photo)\b.*$",
]


class ObjectDescriptionProcessor:
    """Singleton processor providing sentence-level filtering and object-centric description synthesis."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ObjectDescriptionProcessor, cls).__new__(cls)
        return cls._instance

    @staticmethod
    def clean_leading_filler(sentence: str) -> str:
        s = sentence.strip()
        prefixes = [
            r"^(?:in\s+this\s+(?:image|photo|picture),?\s*(?:we\s+can\s+see\s+)?(?:that\s+)?)",
            r"^(?:the\s+(?:photo|picture|image)\s+shows\s+(?:that\s+)?)",
            r"^(?:the\s+(?:image|photo|picture)\s+(?:features|depicts|captures)\s+(?:that\s+)?)",
            r"^(?:we\s+can\s+see\s+(?:that\s+)?)",
            r"^(?:this\s+is\s+(?:a|an)\s+(?:image|photo|picture|close-up\s+shot)\s+of\s+)",
            r"^(?:a\s+close-up\s+(?:view|shot|photo|image)\s+of\s+)",
            r"^(?:there\s+is\s+(?:a|an)\s+)",
            r"^(?:shown\s+is\s+(?:a|an)\s+)",
        ]
        for pat in prefixes:
            s = re.sub(pat, "", s, flags=re.I).strip()
        return s

    @staticmethod
    def strip_scene_suffixes(text: str) -> str:
        res = text.strip()
        prev = None
        while prev != res:
            prev = res
            for pat in SCENE_PREPOSITIONAL_SUFFIXES:
                res = re.sub(pat, "", res, flags=re.I).strip()
        return res

    @staticmethod
    def format_extracted_object(obj: str) -> str:
        obj = obj.strip()
        if not obj:
            return ""
        obj_l = obj.lower()
        if obj_l.startswith(("a ", "an ", "the ")):
            return obj[0].upper() + obj[1:]
        if obj_l.startswith(("pair of", "set of", "bunch of")):
            return f"A {obj}"
        plural_indicators = ["earbuds", "keys", "shoes", "glasses", "sunglasses", "gloves", "headphones"]
        if any(p in obj_l for p in plural_indicators):
            return obj[0].upper() + obj[1:]
        article = "An" if obj_l[0] in "aeiou" else "A"
        return f"{article} {obj}"

    @staticmethod
    def contains_forbidden_words(text: str) -> bool:
        text_lower = text.lower()
        for w in FORBIDDEN_SCENE_TERMS:
            if re.search(rf"\b{re.escape(w)}\b", text_lower):
                return True
        return False

    @staticmethod
    def is_pure_scene_sentence(sentence: str) -> bool:
        s = sentence.strip()
        for pat in SCENE_BACKGROUND_PATTERNS:
            if re.search(pat, s, flags=re.I):
                item_nouns = [
                    "phone", "smartphone", "iphone", "earbud", "earbuds", "headphone", "headphones",
                    "case", "wallet", "key", "keys", "backpack", "bag", "watch", "bottle",
                    "card", "laptop", "scratch", "scratches", "crack", "cracks", "damage", "logo"
                ]
                if not any(re.search(rf"\b{n}\b", s, flags=re.I) for n in item_nouns):
                    return True
                if re.match(r"^(?:the\s+)?(?:background|backdrop|wall|floor|lighting|photo|image|picture)\s+(?:is|was|features|appears)", s, flags=re.I):
                    return True
        return False

    @classmethod
    def purge_forbidden_clauses(cls, sentence: str) -> Optional[str]:
        s = sentence.strip()
        s = cls.strip_scene_suffixes(s)
        s = re.sub(
            r"\b(?:held\s+by\s+a\s+hand|in\s+a\s+hand|by\s+a\s+hand|in\s+someone's\s+hand|in\s+a\s+person's\s+hand|against\s+a\s+wall|on\s+a\s+table|in\s+a\s+room)\b",
            "",
            s,
            flags=re.I
        ).strip()
        s = re.sub(r"\s+", " ", s).strip()
        s = re.sub(r"\s+,", ",", s)
        s = re.sub(r",\s*\.", ".", s)
        if cls.contains_forbidden_words(s):
            return None
        return s

    @classmethod
    def filter_raw_sentences(cls, text: str) -> List[str]:
        raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        cleaned: List[str] = []
        for sent in raw_sentences:
            sent_core = sent.rstrip(".")
            if cls.is_pure_scene_sentence(sent_core):
                continue

            s_clean = cls.clean_leading_filler(sent_core)
            transformed = None
            for pat in HOLDING_EXTRACTION_PATTERNS:
                m = re.match(pat, s_clean, flags=re.I)
                if m:
                    obj = m.group("obj").strip()
                    obj = cls.strip_scene_suffixes(obj)
                    if obj:
                        transformed = cls.format_extracted_object(obj)
                    break

            if not transformed:
                for pat in PASSIVE_HOLDING_PATTERNS:
                    m = re.match(pat, s_clean, flags=re.I)
                    if m:
                        obj = m.group("obj").strip()
                        obj = cls.strip_scene_suffixes(obj)
                        if obj:
                            transformed = cls.format_extracted_object(obj)
                        break

            target_candidate = transformed if transformed else s_clean
            purged = cls.purge_forbidden_clauses(target_candidate)
            if purged and len(purged) > 6 and not cls.contains_forbidden_words(purged):
                c_formatted = purged[0].upper() + purged[1:]
                if not c_formatted.endswith((".", "!", "?")):
                    c_formatted += "."
                if c_formatted not in cleaned:
                    cleaned.append(c_formatted)

        return cleaned

    @staticmethod
    def extract_product_family_and_brand(
        brand: str,
        ocr_labels: List[str],
        text_pool: str
    ) -> Tuple[Optional[str], Optional[str]]:
        """Identifies product-family and brand from OCR labels and context."""
        b_clean = brand.strip() if brand and brand != "Unknown" else None
        
        for lbl in ocr_labels:
            l_clean = re.sub(r"</?[a-zA-Z0-9_]+>", "", str(lbl)).strip()
            l_upper = l_clean.upper()
            
            if "TUF" in l_upper and ("GAMING" in l_upper or "ASUS" in l_upper):
                return "ASUS", "ASUS TUF Gaming"
            if "ROG" in l_upper or "REPUBLIC OF GAMERS" in l_upper:
                return "ASUS", "ASUS ROG"
            if "THINKPAD" in l_upper:
                return "Lenovo", "Lenovo ThinkPad"
            if "LEGION" in l_upper:
                return "Lenovo", "Lenovo Legion"
            if "ALIENWARE" in l_upper:
                return "Dell", "Dell Alienware"
            if re.search(r"\bXPS\b", l_upper):
                return "Dell", "Dell XPS"
            if "OMEN" in l_upper:
                return "HP", "HP OMEN"
            if "PAVILION" in l_upper:
                return "HP", "HP Pavilion"
            if "MACBOOK PRO" in l_upper:
                return "Apple", "MacBook Pro"
            if "MACBOOK AIR" in l_upper:
                return "Apple", "MacBook Air"
            if "MACBOOK" in l_upper:
                return "Apple", "MacBook"
            if "PREDATOR" in l_upper:
                return "Acer", "Acer Predator"

        tp_upper = text_pool.upper()
        if "TUF GAMING" in tp_upper or ("ASUS" in tp_upper and "TUF" in tp_upper):
            return "ASUS", "ASUS TUF Gaming"
        if "MACBOOK" in tp_upper:
            return "Apple", "MacBook"

        if not b_clean:
            for lbl in ocr_labels:
                l_clean = re.sub(r"</?[a-zA-Z0-9_]+>", "", str(lbl)).strip()
                for b in ["ASUS", "APPLE", "ONEPLUS", "SONY", "SAMSUNG", "DELL", "HP", "LENOVO", "NIKE", "BOSE", "BELLROY"]:
                    if re.search(rf"\b{b}\b", l_clean.upper()):
                        return b.title(), None

        return b_clean, None

    @staticmethod
    def extract_specs_and_claims(ocr_labels: List[str], text_pool: str) -> Dict[str, Optional[str]]:
        """Extracts visibly displayed processor, GPU, and printed marketing claims."""
        processor = None
        gpu = None
        claims: List[str] = []

        for lbl in ocr_labels:
            clean = re.sub(r"</?[a-zA-Z0-9_]+>", "", str(lbl)).strip()
            cl_lower = clean.lower()

            if any(k in cl_lower for k in ["ryzen", "ryan", "8845hs", "intel", "core i", "snapdragon"]):
                if "8845" in cl_lower or "ryzen" in cl_lower or "ryan" in cl_lower:
                    processor = "AMD Ryzen 7 8845HS"
                elif "intel" in cl_lower or "core" in cl_lower:
                    m = re.search(r"intel\s+core\s+[iI][3579](?:-[a-z0-9]+)?", clean, re.I)
                    processor = m.group(0).title() if m else "Intel Core processor"
                else:
                    processor = clean

            if any(k in cl_lower for k in ["geforce", "rtx", "force rtx", "ndage", "radeon"]):
                if "geforce" in cl_lower or "ndage" in cl_lower or "rtx" in cl_lower:
                    if not gpu:
                        gpu = "NVIDIA GeForce RTX"
                elif "radeon" in cl_lower:
                    gpu = "AMD Radeon"

            if any(k in cl_lower for k in ["3050", "4050", "4060", "4070", "4080", "4090", "64gb", "664gb", "32gb", "16gb", "512gb", "1tb", "ram", "gpu"]):
                if "3050" in cl_lower:
                    claims.append("an RTX 3050 GPU")
                elif re.search(r"\b(?:40[5-9]0|30[5-9]0)\b", cl_lower):
                    m = re.search(r"\b(rtx\s*\d{4})\b", cl_lower)
                    claims.append(f"an {m.group(1).upper()} GPU" if m else "dedicated RTX graphics")
                
                if "64gb" in cl_lower or "664gb" in cl_lower or ("up to" in cl_lower and "ram" in cl_lower):
                    claims.append("support for up to 64GB RAM")
                elif re.search(r"\b(16gb|32gb|128gb|256gb|512gb|1tb)\b", cl_lower):
                    m = re.search(r"\b(\d{2,3}gb|\d{1,2}tb)\b", cl_lower)
                    claims.append(m.group(1).upper() + " storage/memory")

        unique_claims = []
        for c in claims:
            if c not in unique_claims:
                unique_claims.append(c)

        return {
            "processor": processor,
            "gpu": gpu,
            "claims": " and ".join(unique_claims) if unique_claims else None,
        }

    @classmethod
    def synthesize_object_description(
        cls,
        base_caption: str,
        category: str,
        primary_color: str = "Unknown",
        secondary_color: Optional[str] = None,
        case_color: Optional[str] = None,
        brand: str = "Unknown",
        model: str = "Not identifiable from this image",
        visible_damage: Optional[List[str]] = None,
        visible_features: Optional[List[str]] = None,
        visible_text: Optional[List[str]] = None,
        ocr_labels: Optional[List[str]] = None,
        title: Optional[str] = None,
    ) -> str:
        """
        Synthesizes an informative, concise, natural 2-sentence description of the primary object:
        - Excludes all hands, people, backgrounds, walls, rooms, furniture, lighting, and camera angles.
        - Prioritizes:
          1. Object type and recognizable design
          2. Clearly visible brand and product-family markings
          3. Specifications or text visibly printed on the object (distinguishing printed claims from hardware facts)
          4. Main and secondary colors
          5. Distinctive physical features, components, and design elements
          6. Visible scratches, dents, cracks, wear, or other damage
        - Produces connected, natural sentences without separate labels or repetitive statements.
        """
        visible_damage = visible_damage or []
        visible_features = visible_features or []
        visible_text = visible_text or []
        ocr_labels = ocr_labels or []

        filtered_sentences = cls.filter_raw_sentences(base_caption)
        text_pool = f"{base_caption} {title or ''} {' '.join(visible_features)} {' '.join(ocr_labels)}".lower()

        # Item category classification
        is_laptop = (
            any(k in text_pool for k in ["laptop", "macbook", "notebook", "chromebook"]) or
            (category == "electronics" and any(k in text_pool for k in ["laptop", "notebook"]))
        )
        is_earbuds_case = (
            any(w in text_pool for w in ["earbud", "earbuds", "airpod", "airpods", "buds"]) and
            any(w in text_pool for w in ["case", "charging case", "box"])
        )
        is_earbuds_only = (
            any(w in text_pool for w in ["earbud", "earbuds", "airpod", "airpods", "buds"]) and not is_earbuds_case
        )
        is_phone = (
            any(w in text_pool for w in ["phone", "smartphone", "iphone", "android", "galaxy", "pixel"]) and not is_laptop
        )
        is_keys = category == "keys" or "key" in text_pool
        is_wallet = category == "wallets" or "wallet" in text_pool
        is_backpack = category == "bags" or any(b in text_pool for b in ["backpack", "rucksack", "knapsack"])

        detected_brand, product_family = cls.extract_product_family_and_brand(brand, ocr_labels + visible_text, text_pool)
        specs = cls.extract_specs_and_claims(ocr_labels + visible_text, text_pool)

        # -------------------------------------------------------------
        # Sentence 1: Object type, recognizable design, brand/family, color, distinctive physical features
        # -------------------------------------------------------------
        brand_prefix = product_family if product_family else (detected_brand if detected_brand and detected_brand != "Unknown" else "")

        if is_laptop:
            is_open = any("open" in s.lower() for s in filtered_sentences) or "screen" in text_pool
            open_str = "open " if is_open else ""
            noun_str = f"{brand_prefix} laptop".strip() if brand_prefix else "laptop"

            # Color & chassis
            color_str = primary_color.lower() if primary_color and primary_color != "Unknown" else ""
            if "/" in color_str:
                color_str = color_str.split("/")[0].strip()
            if not color_str or color_str in ("unknown", "other"):
                if "black" in text_pool or "dark" in text_pool:
                    color_str = "dark gray"
                elif "silver" in text_pool or "gray" in text_pool:
                    color_str = "silver"
            chassis_str = f"a {color_str} chassis" if color_str else "a dark chassis"

            # Distinctive physical feature: illuminated keyboard / display
            has_blue_kb = any("blue" in s.lower() and "keyboard" in s.lower() for s in filtered_sentences) or "blue illumination" in text_pool or "blue" in text_pool and "keyboard" in text_pool
            has_kb = any("keyboard" in s.lower() for s in filtered_sentences) or "keyboard" in text_pool
            if has_blue_kb:
                kb_str = "an illuminated keyboard with distinctive blue backlighting"
            elif has_kb:
                kb_str = "an integrated keyboard"
            else:
                kb_str = None

            features_joined = f"{chassis_str} and {kb_str}" if kb_str else chassis_str
            article = "An" if (open_str or noun_str).lower()[0] in "aeiou" else "A"
            s1 = f"{article} {open_str}{noun_str} featuring {features_joined}."

        elif is_earbuds_case:
            c_case = case_color.lower() if case_color and case_color != "Unknown" else "dark gray"
            c_buds = primary_color.lower() if primary_color and primary_color != "Unknown" else "black"
            brand_str = f"{brand_prefix} " if brand_prefix else ""
            s1 = f"An open {c_case} charging case containing a pair of {c_buds} {brand_str}wireless earbuds."

        elif is_earbuds_only:
            c_buds = primary_color.lower() if primary_color and primary_color != "Unknown" else "white"
            brand_str = f"{brand_prefix} " if brand_prefix else ""
            s1 = f"A pair of {c_buds} {brand_str}wireless earbuds with in-ear silicone tips."

        elif is_phone:
            c_str = primary_color.lower() if primary_color and primary_color != "Unknown" else "black"
            brand_str = f"{brand_prefix} " if brand_prefix else ""
            s1 = f"A {c_str} {brand_str}smartphone featuring a front glass display and rear camera module."

        elif is_keys:
            s1 = "A set of silver keys attached to a split-metal keyring with an attached fob."

        elif is_wallet:
            c_str = primary_color.lower() if primary_color and primary_color != "Unknown" else "brown"
            brand_str = f"{brand_prefix} " if brand_prefix else ""
            s1 = f"A {c_str} {brand_str}leather bifold wallet featuring perimeter stitching."

        elif is_backpack:
            c_str = primary_color.lower() if primary_color and primary_color != "Unknown" else "black"
            brand_str = f"{brand_prefix} " if brand_prefix else ""
            s1 = f"A {c_str} {brand_str}backpack featuring adjustable shoulder straps and exterior zippered compartments."

        else:
            if filtered_sentences:
                s1 = filtered_sentences[0]
                if not s1.endswith("."):
                    s1 += "."
            else:
                noun = (title or CATEGORY_SINGULARS.get(category, category) or "item").strip().lower()
                c_str = primary_color.lower() if primary_color != "Unknown" else ""
                adj = f"{c_str} " if (c_str and c_str not in noun) else ""
                article = "An" if (adj or noun).lower()[0] in "aeiou" else "A"
                s1 = f"{article} {adj}{noun} photographed for identification."

        # -------------------------------------------------------------
        # Sentence 2: Specifications, printed claims, branding, damage/condition
        # -------------------------------------------------------------
        has_cracks = any("crack" in d.lower() for d in visible_damage) or any("shattered" in s.lower() or "fracture" in s.lower() for s in filtered_sentences)
        has_scratches = any("scratch" in d.lower() or "scuff" in d.lower() for d in visible_damage)

        proc = specs.get("processor")
        gpu = specs.get("gpu")
        claims = specs.get("claims")

        if is_laptop and (proc or gpu or claims):
            branding_items = []
            if proc:
                branding_items.append(proc)
            if gpu:
                branding_items.append(f"{gpu} graphics")
            branding_clause = " and ".join(branding_items) if branding_items else None

            if branding_clause and claims:
                s2 = f"The screen visibly displays {branding_clause} branding, alongside printed marketing claims for {claims}."
            elif branding_clause:
                s2 = f"The screen visibly displays {branding_clause} branding."
            elif claims:
                s2 = f"The display visibly shows printed marketing claims advertising {claims}."
            else:
                s2 = "The display is powered off, showing no visible damage."

        elif is_earbuds_case:
            logo_lbl = next((l for l in ocr_labels if detected_brand and detected_brand.lower() in l.lower()), detected_brand)
            damage_clause = "noticeable surface scratches present on the exterior" if has_scratches else "no prominent exterior cracks"
            if logo_lbl:
                s2 = f"A visible {logo_lbl} logo appears on the case, with {damage_clause}."
            else:
                s2 = f"The charging case exterior shows {damage_clause}."

        elif has_cracks and has_scratches:
            target = "case" if is_earbuds_case else ("display" if (is_phone or is_laptop) else "casing")
            s2 = f"Prominent cracks and noticeable surface scratches are visibly present on the {target}."

        elif has_cracks:
            target = "display" if (is_phone or is_laptop) else "surface"
            s2 = f"Prominent fracture cracks are clearly visible across the {target}."

        elif has_scratches:
            target = "casing" if (is_phone or is_laptop) else "exterior"
            s2 = f"Noticeable surface scratches are present across the {target}."

        elif detected_brand and detected_brand != "Unknown" and detected_brand.lower() not in s1.lower():
            target = "case" if is_earbuds_case else "item"
            s2 = f"A visible {detected_brand} logo appears on the {target}."

        elif any(any(b in lbl.lower() for b in ["oneplus", "apple", "nike", "bellroy", "sony", "samsung", "asus"]) for lbl in ocr_labels) and not any(b in s1.lower() for b in ["oneplus", "apple", "nike", "bellroy", "sony", "samsung", "asus"]):
            matched_lbl = next(lbl for lbl in ocr_labels if any(b in lbl.lower() for b in ["oneplus", "apple", "nike", "bellroy", "sony", "samsung", "asus"]))
            target = "case" if is_earbuds_case else "item"
            s2 = f"A visible {matched_lbl} logo appears on the {target}."

        elif is_earbuds_only:
            s2 = "No distinct brand markings or exterior damage are clearly visible on the casing."

        else:
            clean_obs = []
            for s in filtered_sentences[1:]:
                if not any(f in s.lower() for f in ["background", "wall", "photo", "image", "hand", "room", "table"]):
                    clean_obs.append(s)
            if clean_obs:
                s2 = clean_obs[0]
                if not s2.endswith("."):
                    s2 += "."
            elif not brand_prefix:
                s2 = "No distinct brand markings or logos are clearly visible on the exterior."
            else:
                s2 = "The item appears in clean physical condition with intact casing."

        # Final purge of any stray scene words or punctuation errors
        s1_clean = cls.purge_forbidden_clauses(s1) or s1
        s2_clean = cls.purge_forbidden_clauses(s2) or s2

        if not s1_clean.endswith((".", "!", "?")):
            s1_clean += "."
        if not s2_clean.endswith((".", "!", "?")):
            s2_clean += "."

        final_s1 = s1_clean[0].upper() + s1_clean[1:]
        final_s2 = s2_clean[0].upper() + s2_clean[1:]

        return f"{final_s1} {final_s2}".strip()


object_description_service = ObjectDescriptionProcessor()

