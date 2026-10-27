"""
Fine-tuned Florence-2 Image Captioning & Visual Content Generation Service.
Loads the fine-tuned Florence-2 transformer model from 'lost_found_florence2' to generate
descriptive captions and smart item metadata (suggested title, category, color) from uploaded images.
Includes backward compatibility fallback for 'lost_found_blip'.
"""
import io
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from PIL import Image

logger = logging.getLogger(__name__)

# Categories recognized by FindNest
FINDNEST_CATEGORIES = [
    ("electronics", ["phone", "laptop", "tablet", "airpods", "headphone", "earphone", "camera", "charger", "gadget", "screen", "mobile", "smartwatch", "watch", "macbook", "ipad", "iphone"]),
    ("wallets", ["wallet", "purse", "billfold", "bifold", "cardholder", "coin purse", "clutch"]),
    ("keys", ["key", "keychain", "keyring", "fob", "car key"]),
    ("bags", ["backpack", "bag", "tote", "handbag", "suitcase", "duffel", "luggage", "knapsack"]),
    ("documents", ["id", "card", "passport", "license", "badge", "book", "notebook", "folder", "document", "paper"]),
    ("clothing", ["jacket", "coat", "hoodie", "shirt", "sweater", "hat", "cap", "gloves", "scarf", "shoes", "sneakers", "boots", "umbrella"]),
    ("jewelry", ["ring", "necklace", "bracelet", "earring", "chain", "jewelry", "jewellery", "gold", "silver"]),
    ("pets", ["dog", "cat", "puppy", "kitten", "pet", "collar", "leash"]),
    ("accessories", ["glasses", "sunglasses", "belt", "tie", "case", "bottle", "water bottle", "mug"]),
]

COMMON_COLORS = [
    "black", "brown", "blue", "navy", "red", "white", "silver", "gold",
    "gray", "grey", "green", "yellow", "orange", "purple", "pink", "tan", "beige"
]


class Florence2CaptionService:
    """Thread-safe singleton service for Florence-2 (and legacy BLIP) transformer inference."""
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super(Florence2CaptionService, cls).__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        self._initialized = True
        self.model = None
        self.processor = None
        self.device = "cpu"
        self.model_path = None
        self.load_error = None
        self.is_florence = True
        self.model_name = "fine-tuned Florence-2 (lost_found_florence2)"
        self._load_lock = threading.Lock()

    def find_model_directory(self) -> Optional[Path]:
        """Locates the lost_found_florence2 or lost_found_blip directory across common relative & absolute paths."""
        candidates = []
        for env_key in ("FLORENCE2_MODEL_DIR", "BLIP_MODEL_DIR"):
            env_path = os.environ.get(env_key)
            if env_path:
                candidates.append(Path(env_path))

        base_dir = Path(__file__).resolve().parent  # app/services
        backend_dir = base_dir.parent.parent        # backend
        repo_root = backend_dir.parent             # Lost-and-found-main
        parent_root = repo_root.parent             # parent of Lost-and-found-main

        # Search Florence-2 first, then BLIP
        for folder_name in ("lost_found_florence2", "lost_found_blip"):
            candidates.extend([
                repo_root / folder_name,
                backend_dir / folder_name,
                parent_root / folder_name,
                Path.cwd() / folder_name,
                Path.cwd() / "Lost-and-found-main" / folder_name,
            ])

        for path in candidates:
            try:
                if path.exists() and (path / "config.json").exists():
                    # Check for model weights
                    if (path / "model.safetensors").exists() or (path / "pytorch_model.bin").exists():
                        return path.resolve()
            except Exception:
                continue

        return None

    def load_model(self) -> bool:
        """Loads processor and fine-tuned Florence-2 (or BLIP) model into memory."""
        if self.model is not None and self.processor is not None:
            return True

        with self._load_lock:
            if self.model is not None and self.processor is not None:
                return True

            model_dir = self.find_model_directory()
            if not model_dir:
                self.load_error = "Could not find 'lost_found_florence2' (or 'lost_found_blip') model directory with weights."
                logger.warning(self.load_error)
                return False

            self.model_path = model_dir
            logger.info("Loading vision-language caption model from: %s", model_dir)

            try:
                import torch
                self.device = "cuda" if torch.cuda.is_available() else "cpu"
                logger.info("Using device: %s for caption model inference", self.device)

                # Check if this is Florence-2 or BLIP
                is_florence = False
                config_path = model_dir / "config.json"
                if "florence" in model_dir.name.lower():
                    is_florence = True
                elif config_path.exists():
                    try:
                        import json
                        with open(config_path, "r", encoding="utf-8") as f:
                            cfg = json.load(f)
                        if "florence" in cfg.get("model_type", "").lower() or any("florence" in a.lower() for a in cfg.get("architectures", [])):
                            is_florence = True
                    except Exception:
                        pass

                if is_florence:
                    logger.info("Detected Florence-2 model architecture.")
                    from transformers import AutoProcessor, AutoModelForCausalLM
                    self.processor = AutoProcessor.from_pretrained(str(model_dir), trust_remote_code=True)
                    model = AutoModelForCausalLM.from_pretrained(str(model_dir), trust_remote_code=True)
                    if self.device == "cuda":
                        self.model = model.to(torch.float16).to(self.device)
                    else:
                        self.model = model.to(torch.float32).to(self.device)
                    self.model.eval()
                    self.is_florence = True
                    self.model_name = "fine-tuned Florence-2 (lost_found_florence2)"
                    self.load_error = None
                    logger.info("Fine-tuned Florence-2 model successfully loaded and ready.")
                    return True
                else:
                    logger.info("Detected BLIP model architecture.")
                    from transformers import BlipProcessor, BlipForConditionalGeneration
                    self.processor = BlipProcessor.from_pretrained(str(model_dir))
                    self.model = BlipForConditionalGeneration.from_pretrained(str(model_dir)).to(self.device)
                    self.model.eval()
                    self.is_florence = False
                    self.model_name = "fine-tuned BLIP (lost_found_blip)"
                    self.load_error = None
                    logger.info("Fine-tuned BLIP model successfully loaded and ready.")
                    return True

            except Exception as e:
                self.load_error = f"Failed to initialize vision-language model: {e}"
                logger.error(self.load_error, exc_info=True)
                return False

    def is_available(self) -> bool:
        """Returns True if local model weights exist or Gemini cloud API key is configured."""
        if self.model is not None:
            return True
        from app.core.config import settings
        if getattr(settings, "GEMINI_API_KEY", None) or os.environ.get("GEMINI_API_KEY"):
            return True
        return self.find_model_directory() is not None

    def _prepare_image(self, image_input: Union[Image.Image, bytes, bytearray, str, Path]) -> Image.Image:
        """Converts diverse image inputs into an RGB PIL Image."""
        if isinstance(image_input, Image.Image):
            img = image_input
        elif isinstance(image_input, (bytes, bytearray)):
            img = Image.open(io.BytesIO(image_input))
        elif isinstance(image_input, (str, Path)):
            img = Image.open(str(image_input))
        else:
            raise ValueError(f"Unsupported image input type: {type(image_input)}")

        # Ensure image is in RGB mode
        if img.mode != "RGB":
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                if "A" in img.mode:
                    bg.paste(img, mask=img.split()[-1])
                else:
                    bg.paste(img)
                img = bg
            else:
                img = img.convert("RGB")
        return img

    def parse_metadata_from_caption(self, caption: str) -> Dict[str, Optional[str]]:
        """
        Extracts structured suggestions (title, category, color) from the generated caption
        to make form filling instantaneous and reliable.
        """
        clean_text = caption.lower()

        # 1. Detect Color
        detected_color = None
        for color in COMMON_COLORS:
            if re.search(rf"\b{color}\b", clean_text):
                detected_color = color.capitalize()
                break

        # 2. Detect Category
        detected_category = None
        for cat_id, keywords in FINDNEST_CATEGORIES:
            for kw in keywords:
                if re.search(rf"\b{kw}\b", clean_text):
                    detected_category = cat_id
                    break
            if detected_category:
                break

        # 3. Clean and construct suggested title
        title_candidate = caption.strip()
        for prefix in [
            "the back of an ", "the back of a ", "the back of the ", "the back of ",
            "the front of an ", "the front of a ", "the front of the ", "the front of ",
            "in this image we can see a ", "in this image we can see an ", "in this image we can see the ", "in this image we can see ",
            "a photo of a ", "a photo of an ", "a photo of the ", "a photo of ",
            "an image of a ", "an image of an ", "an image of the ", "an image of ",
            "a picture of a ", "a picture of an ", "a picture of the ", "a picture of ",
            "a close up of a ", "a close up of an ", "a close up of ",
            "a closeup of a ", "a closeup of an ", "a closeup of ",
            "there is a ", "there is an ", "this is a ", "this is an ",
            "a ", "an ", "the "
        ]:
            if title_candidate.lower().startswith(prefix):
                title_candidate = title_candidate[len(prefix):]
                break

        # Split on sentence end or relative clauses if too long
        title_first_part = re.split(
            r"[,;.]|(?:\s+(?:is shown|lying|sitting|placed|resting|held|on|in|with|against)\s+)",
            title_candidate,
            maxsplit=1
        )[0].strip()

        if len(title_first_part) >= 3:
            suggested_title = " ".join(word.capitalize() for word in title_first_part.split()[:5])
        else:
            suggested_title = " ".join(word.capitalize() for word in title_candidate.split()[:4])

        return {
            "suggested_title": suggested_title or None,
            "suggested_category": detected_category or "other",
            "suggested_color": detected_color or None,
        }

    def generate_caption(
        self,
        image_input: Union[Image.Image, bytes, bytearray, str, Path],
        prompt: Optional[str] = None,
        item_title: Optional[str] = None,
        crop_box: Optional[Union[Dict[str, Any], List[float]]] = None,
    ) -> Dict[str, Any]:
        """
        Generates a rich, accurate description and smart form metadata for an uploaded image.
        Supports object crop region and item title contextual guidance without forcing incorrect titles.
        """
        # Process and normalize image
        pil_image = self._prepare_image(image_input)

        from app.core.config import settings
        gemini_key = getattr(settings, "GEMINI_API_KEY", None) or os.environ.get("GEMINI_API_KEY")

        # If local model weights are absent or loading fails, seamlessly use Google Gemini Cloud Vision if key is provided
        if not self.model and not self.find_model_directory():
            if gemini_key:
                logger.info("[CaptionService] Local model not present. Using Google Gemini Cloud Vision...")
                return self._generate_gemini_caption(pil_image, prompt, item_title, crop_box)

        if not self.load_model():
            if gemini_key:
                logger.info("[CaptionService] Local model load failed. Falling back to Google Gemini Cloud Vision...")
                return self._generate_gemini_caption(pil_image, prompt, item_title, crop_box)
            raise RuntimeError(
                self.load_error or "Vision-language transformer model could not be loaded."
            )

        import torch

        crop_applied = False
        applied_crop_box = None

        # Apply crop if coordinates provided
        if crop_box:
            try:
                from app.services.object_localization_service import object_localization_service
                orig_size = pil_image.size
                pil_image = object_localization_service.crop_image(pil_image, crop_box)
                crop_applied = True
                applied_crop_box = crop_box
                logger.info("Image successfully cropped from %s to %s for inference.", orig_size, pil_image.size)
            except Exception as e:
                logger.warning("Failed to apply crop box: %s. Using original image.", e)

        raw_caption = ""
        ocr_labels: List[str] = []
        detected_brand: Optional[str] = None
        detected_model: Optional[str] = None

        if self.is_florence:
            # Florence-2 inference
            # Default task token: <MORE_DETAILED_CAPTION> or <DETAILED_CAPTION>
            if prompt and prompt.startswith("<") and prompt.endswith(">"):
                task = prompt
            elif prompt and prompt.strip():
                task = prompt.strip()
            else:
                task = "<MORE_DETAILED_CAPTION>"

            inputs = self.processor(text=task, images=pil_image, return_tensors="pt").to(self.device)
            with torch.no_grad():
                output_tokens = self.model.generate(
                    input_ids=inputs["input_ids"],
                    pixel_values=inputs["pixel_values"],
                    max_new_tokens=512,
                    num_beams=3,
                    repetition_penalty=1.15,
                    no_repeat_ngram_size=3,
                    early_stopping=True,
                )
                prediction = self.processor.batch_decode(output_tokens, skip_special_tokens=False)[0]
                try:
                    parsed = self.processor.post_process_generation(
                        prediction,
                        task=task,
                        image_size=(pil_image.width, pil_image.height)
                    )
                    if isinstance(parsed, dict) and task in parsed:
                        raw_caption = parsed[task]
                    elif isinstance(parsed, dict) and parsed:
                        raw_caption = list(parsed.values())[0]
                    else:
                        raw_caption = str(parsed)
                except Exception:
                    raw_caption = self.processor.batch_decode(output_tokens, skip_special_tokens=True)[0].strip()

            # Run OCR to detect any printed text labels, logos, model numbers, and specifications
            try:
                ocr_inputs = self.processor(text="<OCR_WITH_REGION>", images=pil_image, return_tensors="pt").to(self.device)
                with torch.no_grad():
                    ocr_tokens = self.model.generate(
                        input_ids=ocr_inputs["input_ids"],
                        pixel_values=ocr_inputs["pixel_values"],
                        max_new_tokens=256,
                        num_beams=3,
                        early_stopping=True,
                    )
                ocr_pred = self.processor.batch_decode(ocr_tokens, skip_special_tokens=False)[0]
                ocr_parsed = self.processor.post_process_generation(
                    ocr_pred,
                    task="<OCR_WITH_REGION>",
                    image_size=(pil_image.width, pil_image.height)
                )
                if isinstance(ocr_parsed, dict) and "<OCR_WITH_REGION>" in ocr_parsed:
                    raw_labels = ocr_parsed["<OCR_WITH_REGION>"].get("labels", [])
                    cleaned_labels = []
                    for lbl in raw_labels:
                        c_lbl = re.sub(r"</?[a-zA-Z0-9_]+>", "", str(lbl)).strip()
                        c_lbl = re.sub(r"\s+", " ", c_lbl).strip()
                        if c_lbl and len(c_lbl) >= 2 and c_lbl not in cleaned_labels:
                            cleaned_labels.append(c_lbl)
                    ocr_labels = cleaned_labels
            except Exception as ocr_err:
                logger.debug("Florence-2 OCR extraction skipped or failed: %s", ocr_err)

        else:
            # Fallback BLIP inference
            final_prompt = prompt.strip() if (prompt and prompt.strip()) else None
            if final_prompt:
                inputs = self.processor(images=pil_image, text=final_prompt, return_tensors="pt").to(self.device)
            else:
                inputs = self.processor(images=pil_image, return_tensors="pt").to(self.device)

            with torch.no_grad():
                output_tokens = self.model.generate(
                    **inputs,
                    max_new_tokens=128,
                    min_length=8,
                    num_beams=3,
                    repetition_penalty=1.25,
                    no_repeat_ngram_size=2,
                    early_stopping=True,
                )
                raw_caption = self.processor.decode(output_tokens[0], skip_special_tokens=True).strip()

        # Clean caption using object description service to ensure strictly object-centric output
        from app.services.object_description_service import object_description_service

        filtered_sentences = object_description_service.filter_raw_sentences(str(raw_caption))
        if filtered_sentences:
            clean_caption = filtered_sentences[0]
        else:
            clean_fallback = object_description_service.strip_scene_suffixes(
                object_description_service.clean_leading_filler(str(raw_caption))
            )
            clean_caption = clean_fallback if clean_fallback else "Item photographed for identification."

        if not clean_caption.endswith((".", "!", "?")):
            clean_caption += "."
        clean_caption = clean_caption[0].upper() + clean_caption[1:]

        # Detect brand and model from OCR labels and caption text
        combined_text = f"{clean_caption} {raw_caption} {' '.join(ocr_labels)}".lower()
        from app.services.item_attribute_service import KNOWN_BRANDS, ELECTRONICS_MODELS, BRAND_DISPLAY_NAMES
        for b_name, aliases in KNOWN_BRANDS.items():
            for alias in aliases:
                if re.search(rf"\b{re.escape(alias)}\b", combined_text):
                    detected_brand = BRAND_DISPLAY_NAMES.get(b_name.lower(), b_name.title())
                    break
            if detected_brand:
                break

        if detected_brand:
            b_key = detected_brand.lower()
            if b_key in ELECTRONICS_MODELS:
                for m_name, triggers in ELECTRONICS_MODELS[b_key]:
                    for trig in triggers:
                        if re.search(rf"\b{re.escape(trig)}\b", combined_text):
                            detected_model = m_name.title()
                            break
                    if detected_model:
                        break

        # Check for explicit product family or model in OCR labels and caption text
        if not detected_model:
            combined_labels_text = " ".join(ocr_labels).lower()
            if "tuf gaming" in combined_labels_text or ("tuf" in combined_labels_text and detected_brand == "Asus"):
                detected_model = "TUF Gaming"
            elif "rog" in combined_labels_text and detected_brand == "Asus":
                detected_model = "ROG"
            elif "thinkpad" in combined_labels_text:
                detected_model = "ThinkPad"
            elif "legion" in combined_labels_text:
                detected_model = "Legion"
            elif "alienware" in combined_labels_text:
                detected_model = "Alienware"
            elif "xps" in combined_labels_text:
                detected_model = "XPS"
            elif "macbook pro" in combined_labels_text:
                detected_model = "MacBook Pro"
            elif "macbook air" in combined_labels_text:
                detected_model = "MacBook Air"
            else:
                for lbl in ocr_labels:
                    lbl_clean = lbl.strip()
                    m = re.search(r"\b(?:model|mod|type)\s*[:#]?\s*([a-z0-9\-]+)", lbl_clean, re.I)
                    if m:
                        detected_model = m.group(1).upper()
                        break

        # Parse smart metadata
        meta = self.parse_metadata_from_caption(clean_caption)

        # Synthesize strictly object-centric description (2-4 sentences)
        formatted_desc = object_description_service.synthesize_object_description(
            base_caption=raw_caption if filtered_sentences else clean_caption,
            category=meta.get("suggested_category") or "other",
            primary_color=meta.get("suggested_color") or "Unknown",
            brand=detected_brand or "Unknown",
            model=detected_model or "Not identifiable from this image",
            visible_damage=[],
            visible_features=[],
            visible_text=ocr_labels,
            ocr_labels=ocr_labels,
            title=meta.get("suggested_title") or item_title,
        )

        # Enhance suggested title if brand or model is detected
        if detected_brand and detected_model:
            if detected_model.lower().startswith(detected_brand.lower()):
                meta["suggested_title"] = detected_model.strip()
            else:
                meta["suggested_title"] = f"{detected_brand} {detected_model}".strip()
        elif detected_brand and meta["suggested_category"] and meta["suggested_category"] != "other":
            cat_singular = meta["suggested_category"].rstrip("s")
            meta["suggested_title"] = f"{detected_brand} {cat_singular.capitalize()}".strip()

        # If user already provided an item title, keep it as suggested_title if caption parsing didn't find one better
        if item_title and item_title.strip() and not meta["suggested_title"]:
            meta["suggested_title"] = item_title.strip()

        return {
            "success": True,
            "caption": clean_caption,
            "description": formatted_desc,
            "suggested_title": meta["suggested_title"],
            "suggested_category": meta["suggested_category"],
            "suggested_color": meta["suggested_color"],
            "brand": detected_brand,
            "model": detected_model,
            "ocr_labels": ocr_labels,
            "model_name": self.model_name,
            "device": self.device,
            "crop_applied": crop_applied,
            "crop_box": applied_crop_box,
        }

    def _generate_gemini_caption(
        self,
        pil_image: Image.Image,
        prompt: Optional[str] = None,
        item_title: Optional[str] = None,
        crop_box: Optional[Union[Dict[str, Any], List[float]]] = None,
    ) -> Dict[str, Any]:
        """
        Uses Google Gemini Cloud Vision API (google.genai) to generate rich,
        accurate, object-focused image descriptions and attributes for lost/found items.
        Preserves complete functionality on memory-constrained cloud environments (e.g. Render 512MB RAM).
        """
        import json
        from google import genai
        from app.core.config import settings

        api_key = getattr(settings, "GEMINI_API_KEY", None) or os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not configured and local Florence-2 model weights not present.")

        client = genai.Client(api_key=api_key)

        crop_applied = False
        applied_crop_box = None
        target_img = pil_image

        if crop_box:
            try:
                from app.services.object_localization_service import object_localization_service
                target_img = object_localization_service.crop_image(pil_image, crop_box)
                crop_applied = True
                applied_crop_box = crop_box
            except Exception as e:
                logger.warning("Failed to apply crop box in Gemini caption: %s", e)

        system_prompt = (
            "You are FindNest's AI lost-and-found object recognition system. "
            "Examine this image of a lost or found item. "
            "Produce an accurate, objective, object-focused description for community lost-and-found recovery.\n\n"
            "Requirements:\n"
            "1. Focus strictly on the lost/found item itself.\n"
            "2. Do NOT mention hands holding the object, room backgrounds, floors, tables, lighting, or photo angles.\n"
            "3. Identify the item type, category, brand (only if visibly recognizable; never guess), and primary colors.\n"
            "4. Describe specific physical details: materials, ports, markings, stickers, or visible scratches/wear.\n\n"
            "Respond ONLY in valid JSON matching this schema:\n"
            "{\n"
            '  "title": "Short descriptive item title (e.g. Space Gray iPad Air in Black Folio Case)",\n'
            '  "category": "one of: electronics, wallets, keys, bags, documents, clothing, jewelry, pets, accessories, other",\n'
            '  "color": "primary color name",\n'
            '  "brand": "brand name if visible, or null",\n'
            '  "model": "model name or number if visible, or null",\n'
            '  "description": "2-3 concise, natural, object-focused sentences describing the item"\n'
            "}"
        )

        try:
            # Resilient model selection: gemini-2.5-flash -> gemini-flash-latest -> gemini-2.5-flash-lite
            last_err = None
            response = None
            for m_candidate in ("gemini-3.5-flash", "gemini-3.8-flash", "gemini-2.5-pro", "gemini-flash-latest"):
                try:
                    response = client.models.generate_content(
                        model=m_candidate,
                        contents=[target_img, system_prompt]
                    )
                    if response and response.text:
                        break
                except Exception as cand_err:
                    last_err = cand_err
                    continue

            if not response or not response.text:
                raise last_err or RuntimeError("No response received from Gemini model candidate list.")

            raw_text = response.text.strip()
            cleaned_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.MULTILINE).strip()
            parsed = json.loads(cleaned_text)

            title = parsed.get("title") or (item_title.strip() if item_title else "Item")
            cat = parsed.get("category", "other").lower()
            color = parsed.get("color", "").lower()
            brand = parsed.get("brand")
            model = parsed.get("model")
            desc = parsed.get("description", raw_text)

            from app.services.object_description_service import object_description_service
            formatted_desc = object_description_service.synthesize_object_description(
                base_caption=desc,
                category=cat,
                primary_color=color or "Unknown",
                brand=brand or "Unknown",
                model=model or "Not identifiable from this image",
                title=title,
            )

            return {
                "success": True,
                "caption": desc,
                "description": formatted_desc,
                "suggested_title": title,
                "suggested_category": cat,
                "suggested_color": color,
                "brand": brand,
                "model": model,
                "ocr_labels": [],
                "model_name": "Google Gemini 2.0 Flash (Cloud Vision)",
                "device": "cloud-api",
                "crop_applied": crop_applied,
                "crop_box": applied_crop_box,
            }
        except Exception as err:
            logger.error("[CaptionService] Gemini cloud inference failed: %s", err)
            raise RuntimeError(f"Cloud vision inference failed: {err}")


# Global singleton instances
florence2_caption_service = Florence2CaptionService()
blip_caption_service = florence2_caption_service
