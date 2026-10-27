"""
Object Localization and Target Cropping Service for FindNest.
Uses torchvision Faster R-CNN MobileNetV3 (cached locally) to detect and localize
lost/found items within uploaded images, with intelligent title matching and
fallback strategies for small or unrecognized objects.
"""
import logging
import re
import threading
from typing import Any, Dict, List, Optional, Tuple, Union

from PIL import Image

from app.core.config import settings

logger = logging.getLogger(__name__)

# COCO Category mappings to common Lost and Found synonyms and user query keywords
COCO_SYNONYMS = {
    "backpack": ["backpack", "bag", "rucksack", "knapsack", "pack", "schoolbag", "bookbag"],
    "handbag": ["handbag", "purse", "bag", "tote", "clutch", "pouch", "pocketbook", "wallet", "wristlet"],
    "suitcase": ["suitcase", "luggage", "bag", "duffel", "duffle", "carryon", "valise", "trunk"],
    "cell phone": ["phone", "iphone", "android", "mobile", "cellphone", "smartphone", "cellular"],
    "bottle": ["bottle", "water bottle", "flask", "thermos", "tumbler", "mug", "cup", "canteen", "hydroflask"],
    "book": ["book", "notebook", "novel", "textbook", "journal", "diary", "planner", "binder"],
    "laptop": ["laptop", "macbook", "computer", "notebook", "thinkpad", "chromebook", "pc"],
    "umbrella": ["umbrella", "parasol"],
    "tie": ["tie", "necktie", "bowtie"],
    "clock": ["clock", "watch", "smartwatch", "timepiece", "rolex", "iwatch", "apple watch"],
    "mouse": ["mouse", "computer mouse"],
    "keyboard": ["keyboard", "keypad"],
    "remote": ["remote", "controller", "clicker"],
    "scissors": ["scissors", "shears"],
    "sports ball": ["ball", "basketball", "soccer ball", "football", "baseball", "tennis ball"],
    "cup": ["cup", "mug", "coffee mug", "glass", "tumbler"],
}

# Background / environment categories that shouldn't normally be chosen as the target lost item
BACKGROUND_CLASSES = {
    "__background__", "person", "chair", "couch", "bed", "dining table", "toilet",
    "sink", "refrigerator", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench"
}

# Common small objects that standard general detectors rarely have classes for
SMALL_OR_SPECIALIZED_ITEMS = {
    "key", "keys", "keychain", "key fob", "earbud", "earbuds", "earphone", "earphones",
    "airpod", "airpods", "headphone", "headphones", "ring", "earring", "necklace", "bracelet",
    "jewelry", "jewellery", "card", "id card", "credit card", "passport", "license", "badge",
    "wallet", "glasses", "sunglasses", "usb", "flash drive", "charger", "cable"
}


class ObjectLocalizationService:
    """Thread-safe singleton service for Faster R-CNN object detection & target cropping."""
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super(ObjectLocalizationService, cls).__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self.model = None
        self.categories = []
        self.device = "cpu"
        self.load_error = None
        self._load_lock = threading.Lock()

    def load_model(self) -> bool:
        """Loads torchvision Faster R-CNN MobileNetV3 detection model into memory."""
        if self.model is not None:
            return True

        with self._load_lock:
            if self.model is not None:
                return True

            try:
                import torch
                import torchvision.models.detection as d

                self.device = "cuda" if torch.cuda.is_available() else "cpu"
                logger.info("Initializing Faster R-CNN MobileNetV3 on device: %s", self.device)

                weights = d.FasterRCNN_MobileNet_V3_Large_320_FPN_Weights.DEFAULT
                self.categories = weights.meta.get("categories", [])
                self.model = d.fasterrcnn_mobilenet_v3_large_320_fpn(weights=weights).to(self.device)
                self.model.eval()
                self.load_error = None
                logger.info("Faster R-CNN MobileNetV3 successfully loaded with %d categories.", len(self.categories))
                return True
            except Exception as e:
                self.load_error = f"Failed to load Faster R-CNN detection model: {e}"
                logger.error(self.load_error, exc_info=True)
                return False

    def is_available(self) -> bool:
        """Returns True if the detector is loaded or can be loaded."""
        if self.model is not None:
            return True
        try:
            import torchvision.models.detection
            return True
        except ImportError:
            return False

    def _normalize_text(self, text: str) -> List[str]:
        """Tokenizes and cleans text for word matching."""
        if not text:
            return []
        tokens = re.findall(r"\b[a-zA-Z0-9]+\b", text.lower())
        return [t for t in tokens if len(t) > 1]

    def _calculate_title_match(self, label: str, title: Optional[str]) -> Tuple[float, bool]:
        """
        Calculates semantic match score between a candidate detected label and item title.
        Returns: (match_score: float [0..1], is_explicit_match: bool)
        """
        if not title or not title.strip():
            return 0.0, False

        title_tokens = set(self._normalize_text(title))
        if not title_tokens:
            return 0.0, False

        label_lower = label.lower()
        label_tokens = set(self._normalize_text(label_lower))

        # Direct token intersection
        if title_tokens & label_tokens:
            return 1.0, True

        # Check synonyms
        synonyms = COCO_SYNONYMS.get(label_lower, [])
        for syn in synonyms:
            syn_tokens = set(self._normalize_text(syn))
            if syn_tokens & title_tokens or syn in title.lower():
                return 0.9, True

        # Substring search
        for t in title_tokens:
            if t in label_lower or label_lower in t:
                return 0.75, True

        return 0.0, False

    def _title_suggests_unsupported_small_object(self, title: Optional[str]) -> bool:
        """Checks if the item title specifically refers to small/specialized objects not in COCO."""
        if not title:
            return False
        title_lower = title.lower()
        for item in SMALL_OR_SPECIALIZED_ITEMS:
            # Word boundary search
            if re.search(rf"\b{re.escape(item)}\b", title_lower):
                return True
        return False

    def detect_objects(
        self,
        image: Image.Image,
        item_title: Optional[str] = None,
        min_confidence: Optional[float] = None,
        padding_ratio: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Runs object detection on the input image, matches with title hint,
        and returns the proposed crop box or fallback notification.
        """
        if not self.load_model():
            return {
                "success": False,
                "detected": False,
                "label": None,
                "confidence": None,
                "crop_box": None,
                "crop_box_percent": None,
                "message": self.load_error or "Detection model unavailable.",
                "candidates": [],
            }

        conf_threshold = min_confidence if min_confidence is not None else settings.OBJECT_DETECTION_CONFIDENCE_THRESHOLD
        pad_ratio = padding_ratio if padding_ratio is not None else settings.OBJECT_DETECTION_PADDING_RATIO

        # Ensure image is RGB
        if image.mode != "RGB":
            image = image.convert("RGB")

        orig_w, orig_h = image.size
        if orig_w < 10 or orig_h < 10:
            return {
                "success": False,
                "detected": False,
                "label": None,
                "confidence": None,
                "crop_box": None,
                "crop_box_percent": None,
                "message": "Image dimensions too small.",
                "candidates": [],
            }

        import torch
        import torchvision.transforms.functional as F

        tensor_img = F.to_tensor(image).unsqueeze(0).to(self.device)

        with torch.no_grad():
            outputs = self.model(tensor_img)[0]

        boxes = outputs["boxes"].cpu()
        labels = outputs["labels"].cpu()
        scores = outputs["scores"].cpu()

        candidates: List[Dict[str, Any]] = []

        for box, label_idx, score in zip(boxes, labels, scores):
            sc = float(score.item())
            if sc < 0.20:  # Skip very low confidence noise
                continue

            idx = int(label_idx.item())
            class_name = self.categories[idx] if idx < len(self.categories) else f"class_{idx}"

            # Convert box to [xmin, ymin, xmax, ymax] clamped
            x1, y1, x2, y2 = box.tolist()
            x1 = max(0.0, min(float(x1), float(orig_w)))
            y1 = max(0.0, min(float(y1), float(orig_h)))
            x2 = max(0.0, min(float(x2), float(orig_w)))
            y2 = max(0.0, min(float(y2), float(orig_h)))

            w = max(0.0, x2 - x1)
            h = max(0.0, y2 - y1)

            if w < 10 or h < 10:
                continue

            match_score, is_match = self._calculate_title_match(class_name, item_title)

            percent_crop = {
                "unit": "%",
                "x": round((x1 / orig_w) * 100, 2),
                "y": round((y1 / orig_h) * 100, 2),
                "width": round((w / orig_w) * 100, 2),
                "height": round((h / orig_h) * 100, 2),
            }

            candidates.append({
                "label": class_name,
                "confidence": round(sc, 4),
                "box_pixels": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
                "box_percent": percent_crop,
                "title_match_score": match_score,
                "is_match": is_match,
                "area_ratio": (w * h) / (orig_w * orig_h),
            })

        # Sort candidates
        # If title is provided: prioritize candidates that match the title, then confidence
        # If title is not provided: prioritize non-background items, then confidence
        has_title = bool(item_title and item_title.strip())
        title_targets_small_object = self._title_suggests_unsupported_small_object(item_title)

        matching_candidates = [c for c in candidates if c["is_match"] and c["confidence"] >= conf_threshold]
        valid_candidates = [c for c in candidates if c["confidence"] >= conf_threshold and c["label"] not in BACKGROUND_CLASSES]

        selected_candidate = None

        if has_title:
            if matching_candidates:
                # Pick best matching candidate by confidence & title score
                matching_candidates.sort(key=lambda c: (c["title_match_score"], c["confidence"]), reverse=True)
                selected_candidate = matching_candidates[0]
            elif title_targets_small_object:
                # The user explicitly asked for keys, earbuds, wallet, jewelry, etc.
                # Standard detector may not detect it or may have detected background objects (table, chair, person).
                # Fallback: do NOT falsely crop an irrelevant background object!
                logger.info("Title '%s' targets a small/specialized item not reliably detectable by COCO detector.", item_title)
                return {
                    "success": True,
                    "detected": False,
                    "label": None,
                    "confidence": None,
                    "crop_box": None,
                    "crop_box_percent": None,
                    "message": f"Could not reliably detect '{item_title}'. Small or specialized items (such as keys, earbuds, or wallets) are best localized using manual crop.",
                    "candidates": candidates[:5],
                }
            else:
                # Title was provided, but none of the detected candidates matched the title.
                # If there are candidates detected, check if they are prominent objects
                if valid_candidates:
                    # Title conflict: image has an object (e.g. backpack), but user said "Water bottle"
                    # Do not pretend the backpack is a water bottle!
                    return {
                        "success": True,
                        "detected": False,
                        "label": None,
                        "confidence": None,
                        "crop_box": None,
                        "crop_box_percent": None,
                        "message": f"Detected objects do not match item title '{item_title}'. Please verify the item or adjust crop manually.",
                        "candidates": candidates[:5],
                    }
                else:
                    return {
                        "success": True,
                        "detected": False,
                        "label": None,
                        "confidence": None,
                        "crop_box": None,
                        "crop_box_percent": None,
                        "message": f"No object matching '{item_title}' detected with sufficient confidence ({conf_threshold:.0%}).",
                        "candidates": candidates[:5],
                    }
        else:
            # No title hint provided: pick highest confidence non-background object
            if valid_candidates:
                valid_candidates.sort(key=lambda c: c["confidence"], reverse=True)
                selected_candidate = valid_candidates[0]
            elif candidates and any(c["confidence"] >= conf_threshold for c in candidates):
                # Only background candidates exist
                high_conf = [c for c in candidates if c["confidence"] >= conf_threshold]
                high_conf.sort(key=lambda c: c["confidence"], reverse=True)
                selected_candidate = high_conf[0]

        if not selected_candidate or selected_candidate["confidence"] < conf_threshold:
            return {
                "success": True,
                "detected": False,
                "label": None,
                "confidence": None,
                "crop_box": None,
                "crop_box_percent": None,
                "message": f"No distinct object localized with confidence above threshold ({conf_threshold:.0%}). Use manual crop to select your item.",
                "candidates": candidates[:5],
            }

        # Compute padded crop box to provide sufficient surrounding context
        x1, y1, x2, y2 = selected_candidate["box_pixels"]
        w = x2 - x1
        h = y2 - y1

        pad_x = w * pad_ratio
        pad_y = h * pad_ratio

        crop_x1 = max(0.0, x1 - pad_x)
        crop_y1 = max(0.0, y1 - pad_y)
        crop_x2 = min(float(orig_w), x2 + pad_x)
        crop_y2 = min(float(orig_h), y2 + pad_y)

        crop_w = crop_x2 - crop_x1
        crop_h = crop_y2 - crop_y1

        pixel_crop = {
            "unit": "pixel",
            "x": round(crop_x1, 1),
            "y": round(crop_y1, 1),
            "width": round(crop_w, 1),
            "height": round(crop_h, 1),
        }

        percent_crop = {
            "unit": "%",
            "x": round((crop_x1 / orig_w) * 100, 2),
            "y": round((crop_y1 / orig_h) * 100, 2),
            "width": round((crop_w / orig_w) * 100, 2),
            "height": round((crop_h / orig_h) * 100, 2),
        }

        return {
            "success": True,
            "detected": True,
            "label": selected_candidate["label"],
            "confidence": selected_candidate["confidence"],
            "crop_box": pixel_crop,
            "crop_box_percent": percent_crop,
            "message": f"Successfully localized {selected_candidate['label']} ({selected_candidate['confidence']:.0%} confidence).",
            "candidates": candidates[:5],
        }

    def crop_image(
        self,
        image: Image.Image,
        crop_box: Union[Dict[str, Any], List[float]],
    ) -> Image.Image:
        """
        Safely crops an image according to pixel or percentage crop coordinates.
        Clamps to image boundaries and ensures minimum dimensions.
        """
        orig_w, orig_h = image.size

        if hasattr(crop_box, "model_dump"):
            crop_box = crop_box.model_dump()
        elif hasattr(crop_box, "dict"):
            crop_box = crop_box.dict()

        if isinstance(crop_box, (list, tuple)) and len(crop_box) == 4:
            x1, y1, x2, y2 = crop_box
        elif isinstance(crop_box, dict):
            unit = str(crop_box.get("unit", "pixel")).lower()
            x = float(crop_box.get("x", 0))
            y = float(crop_box.get("y", 0))
            w = float(crop_box.get("width", orig_w))
            h = float(crop_box.get("height", orig_h))

            if unit in ("%", "percent"):
                # Convert percent (0..100) to pixels
                x1 = (x / 100.0) * orig_w
                y1 = (y / 100.0) * orig_h
                x2 = x1 + (w / 100.0) * orig_w
                y2 = y1 + (h / 100.0) * orig_h
            else:
                x1 = x
                y1 = y
                x2 = x + w
                y2 = y + h
        elif hasattr(crop_box, "x") and hasattr(crop_box, "width"):
            unit = str(getattr(crop_box, "unit", "pixel")).lower()
            x = float(getattr(crop_box, "x", 0))
            y = float(getattr(crop_box, "y", 0))
            w = float(getattr(crop_box, "width", orig_w))
            h = float(getattr(crop_box, "height", orig_h))
            if unit in ("%", "percent"):
                x1 = (x / 100.0) * orig_w
                y1 = (y / 100.0) * orig_h
                x2 = x1 + (w / 100.0) * orig_w
                y2 = y1 + (h / 100.0) * orig_h
            else:
                x1, y1, x2, y2 = x, y, x + w, y + h
        else:
            raise ValueError(f"Invalid crop box specification: {crop_box}")

        # Clamp safely within image bounds
        x1 = max(0.0, min(float(x1), float(orig_w - 5)))
        y1 = max(0.0, min(float(y1), float(orig_h - 5)))
        x2 = max(x1 + 5.0, min(float(x2), float(orig_w)))
        y2 = max(y1 + 5.0, min(float(y2), float(orig_h)))

        # Enforce minimum dimension
        if (x2 - x1) < 10 or (y2 - y1) < 10:
            logger.warning("Crop coordinates too small, returning original image.")
            return image

        return image.crop((int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))))

    def localize_target(
        self,
        image: Image.Image,
        title: Optional[str] = None,
        min_confidence: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Convenience alias for detect_objects."""
        return self.detect_objects(image, item_title=title, min_confidence=min_confidence)


# Global singleton instance
object_localization_service = ObjectLocalizationService()
