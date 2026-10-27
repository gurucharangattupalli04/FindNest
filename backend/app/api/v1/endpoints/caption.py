"""
AI Caption, Object Localization, Detailed Attribute Extraction, and Multi-Photo Analysis Endpoints.
Uses fine-tuned BLIP transformer model ('lost_found_blip'), Faster R-CNN object detector,
and specialized Computer Vision attribute analysis for colors, scratches, brands, and multi-photo synthesis.
"""
import base64
import io
import logging
import os
import re
import urllib.request
from typing import Optional, Tuple

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from PIL import Image

from app.core.config import settings
from app.schemas.caption import (
    CaptionResponse,
    CaptionStatusResponse,
    CropBox,
    LocalizationResponse,
)
from app.services.blip_caption_service import blip_caption_service
from app.services.object_localization_service import object_localization_service
from app.services.item_attribute_service import item_attribute_service

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_FILE_SIZE = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024  # 5MB in bytes

# Magic bytes signatures for allowed image formats
MAGIC_SIGNATURES = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"RIFF": "image/webp",
}


def _validate_and_read_image(
    file_bytes: bytes,
    source_name: str = "uploaded image",
) -> Image.Image:
    """
    Validates file size, magic bytes, and parses into an RGB PIL Image.
    Raises HTTPException on validation failures.
    """
    if not file_bytes or len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{source_name} is empty.",
        )

    if len(file_bytes) > MAX_FILE_SIZE:
        size_mb = len(file_bytes) / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Image size ({size_mb:.1f} MB) exceeds maximum permitted limit ({settings.MAX_UPLOAD_SIZE_MB} MB).",
        )

    # Validate magic bytes
    is_valid_format = False
    for magic, mime in MAGIC_SIGNATURES.items():
        if file_bytes.startswith(magic):
            # Special check for WEBP (RIFF....WEBP)
            if magic == b"RIFF" and file_bytes[8:12] != b"WEBP":
                continue
            is_valid_format = True
            break

    if not is_valid_format:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image format. Allowed formats are JPEG, PNG, and WEBP.",
        )

    try:
        pil_img = Image.open(io.BytesIO(file_bytes))
        pil_img.verify()
        # Re-open after verify() since verify() can invalidate the stream
        pil_img = Image.open(io.BytesIO(file_bytes))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Corrupted or malformed image file: {e}",
        )

    # Convert to RGB mode
    if pil_img.mode != "RGB":
        if pil_img.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", pil_img.size, (255, 255, 255))
            if pil_img.mode == "P":
                pil_img = pil_img.convert("RGBA")
            if "A" in pil_img.mode:
                bg.paste(pil_img, mask=pil_img.split()[-1])
            else:
                bg.paste(pil_img)
            pil_img = bg
        else:
            pil_img = pil_img.convert("RGB")

    return pil_img


async def _resolve_image_input(
    file: Optional[UploadFile],
    image_url: Optional[str],
    source_label: str = "primary photo",
) -> Tuple[Optional[Image.Image], Optional[bytes]]:
    """Helper to extract and validate image bytes from either direct upload or URL/path."""
    image_bytes = None

    if file and file.filename:
        try:
            image_bytes = await file.read()
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to read {source_label}: {e}",
            )
    elif image_url and image_url.strip():
        clean_url = image_url.strip()
        try:
            if clean_url.startswith("data:image/") and ";base64," in clean_url:
                _, b64_data = clean_url.split(";base64,", 1)
                image_bytes = base64.b64decode(b64_data)
            elif clean_url.startswith("/static/") or clean_url.startswith("static/"):
                from app.core.config import BACKEND_DIR
                static_root = (BACKEND_DIR / "static").resolve()
                sub_path = clean_url.replace("/static/", "", 1).replace("static/", "", 1).lstrip("/")
                resolved_file = (static_root / sub_path).resolve()
                if not (resolved_file.is_file() and resolved_file.is_relative_to(static_root)):
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail=f"Local image file not found or inaccessible: {clean_url}",
                    )
                with open(resolved_file, "rb") as f:
                    image_bytes = f.read()
            elif clean_url.startswith(("http://", "https://")):
                import ipaddress
                import socket
                from urllib.parse import urlparse

                parsed_url = urlparse(clean_url)
                hostname = parsed_url.hostname or ""
                # Block localhost, cloud metadata, and link-local hostnames
                if hostname.lower() in ("localhost", "metadata.google.internal", "169.254.169.254"):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Access to internal or metadata network addresses is prohibited.",
                    )
                # Resolve hostname and block private/loopback/link-local IP addresses
                try:
                    ip_addr = ipaddress.ip_address(hostname)
                except ValueError:
                    try:
                        resolved_ips = socket.getaddrinfo(hostname, None)
                        ip_str = resolved_ips[0][4][0]
                        ip_addr = ipaddress.ip_address(ip_str)
                    except Exception:
                        ip_addr = None

                if ip_addr and (ip_addr.is_private or ip_addr.is_loopback or ip_addr.is_link_local):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Access to private or internal network addresses is prohibited.",
                    )

                req = urllib.request.Request(
                    clean_url,
                    headers={"User-Agent": "FindNest-Pipeline/1.0"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    image_bytes = resp.read()
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unrecognized or inaccessible image path: {clean_url}",
                )
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Failed to load image from URL: %s - %s", clean_url, e)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not retrieve {source_label} from provided URL: {e}",
            )
    else:
        return None, None

    pil_img = _validate_and_read_image(image_bytes, source_name=source_label)
    return pil_img, image_bytes


@router.get(
    "/status",
    response_model=CaptionStatusResponse,
    summary="Get BLIP and Object Localization Model Status",
    description="Returns the operational status of the local fine-tuned BLIP transformer and object detector.",
)
async def get_caption_status() -> CaptionStatusResponse:
    """Returns whether both models are discovered and resident in memory."""
    model_dir = blip_caption_service.find_model_directory()
    is_available = model_dir is not None
    is_loaded = blip_caption_service.model is not None
    detector_loaded = object_localization_service.model is not None

    return CaptionStatusResponse(
        available=is_available,
        is_loaded=is_loaded,
        detector_loaded=detector_loaded,
        model_path=str(model_dir) if model_dir else None,
        device=blip_caption_service.device,
        error=blip_caption_service.load_error or object_localization_service.load_error,
    )


@router.post(
    "/detect",
    response_model=LocalizationResponse,
    status_code=status.HTTP_200_OK,
    summary="Detect and Localize Target Item",
    description="Locates the primary target item in an image using title hint guidance and returns proposed crop coordinates.",
    responses={
        200: {"description": "Object localization completed"},
        400: {"description": "Invalid image or missing input"},
        500: {"description": "Inference error during localization"},
    },
)
async def detect_object(
    file: Optional[UploadFile] = File(None, description="Image file to analyze"),
    image_url: Optional[str] = Form(None, description="Image URL or relative path"),
    title: Optional[str] = Form(None, description="Item title to guide object selection"),
    confidence_threshold: Optional[float] = Form(None, description="Configurable confidence threshold (0.1 - 0.95)"),
    padding_ratio: Optional[float] = Form(None, description="Context padding ratio (0.0 - 0.35)"),
) -> LocalizationResponse:
    """
    Analyzes an uploaded image, detects candidate objects, uses the title hint
    to match the most relevant item, and returns the proposed crop box with context padding.
    """
    pil_image, _ = await _resolve_image_input(file, image_url, source_label="detection image")
    if not pil_image:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide an image file or valid image_url for detection.",
        )

    # Validate threshold bounds if passed
    min_conf = confidence_threshold
    if min_conf is not None:
        min_conf = max(0.1, min(0.95, float(min_conf)))

    pad_r = padding_ratio
    if pad_r is not None:
        pad_r = max(0.0, min(0.35, float(pad_r)))

    try:
        detection_result = object_localization_service.detect_objects(
            image=pil_image,
            item_title=title,
            min_confidence=min_conf,
            padding_ratio=pad_r,
        )
        return LocalizationResponse(**detection_result)
    except Exception as e:
        logger.error("Object localization failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Object localization failed: {e}",
        )


@router.post(
    "/generate",
    response_model=CaptionResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate Smart Image Caption and Attributes",
    description="Analyzes full item, brand close-up, and damage photos to generate an object-focused description and structured attributes.",
)
@router.post(
    "/analyze",
    response_model=CaptionResponse,
    status_code=status.HTTP_200_OK,
    summary="Analyze Multi-Photo Item and Generate Attributes",
    include_in_schema=True,
)
async def generate_caption(
    file: Optional[UploadFile] = File(None, description="Photo 1: Full-item photo (required)"),
    file_brand: Optional[UploadFile] = File(None, description="Photo 2: Brand/detail close-up (optional)"),
    file_damage: Optional[UploadFile] = File(None, description="Photo 3: Marks/damage close-up (optional)"),
    image_url: Optional[str] = Form(None, description="Photo 1 URL or relative path"),
    image_url_brand: Optional[str] = Form(None, description="Photo 2 URL or relative path"),
    image_url_damage: Optional[str] = Form(None, description="Photo 3 URL or relative path"),
    title: Optional[str] = Form(None, description="Item title to condition and guide description"),
    prompt: Optional[str] = Form(None, description="Optional custom prompt conditioning"),
    crop_x: Optional[float] = Form(None, description="Crop top-left X coordinate"),
    crop_y: Optional[float] = Form(None, description="Crop top-left Y coordinate"),
    crop_width: Optional[float] = Form(None, description="Crop width"),
    crop_height: Optional[float] = Form(None, description="Crop height"),
    crop_unit: Optional[str] = Form("percent", description="Crop coordinate unit ('percent' or 'pixel')"),
    auto_localize: Optional[bool] = Form(False, description="Whether to auto-detect and crop if no crop specified"),
) -> CaptionResponse:
    """
    Complete AI Item Identification:
    1. Photo 1 (Full item): Object localization, shape/appearance, primary & secondary colors, fine-tuned BLIP caption.
    2. Photo 2 (Brand close-up): Logo, brand name, and model extraction without fabricating facts.
    3. Photo 3 (Damage close-up): Scratch, crack, dent, and mark assessment distinguishing defects from reflections.
    4. Synthesizes findings into one cohesive object-focused description and structured attribute set.
    """
    # 1. Resolve Photo 1 (Full item)
    photo1_img, _ = await _resolve_image_input(file, image_url, source_label="Photo 1 (Full item)")
    if not photo1_img:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide an item photo to analyze.",
        )

    # 2. Resolve Photo 2 (Brand / Detail close-up)
    photo2_img, _ = await _resolve_image_input(file_brand, image_url_brand, source_label="Photo 2 (Brand/detail)")

    # 3. Resolve Photo 3 (Damage close-up)
    photo3_img, _ = await _resolve_image_input(file_damage, image_url_damage, source_label="Photo 3 (Damage)")

    # Check model availability
    if not blip_caption_service.is_available():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The fine-tuned vision-language model is not available. Verify that 'lost_found_florence2' folder exists.",
        )

    # 4. Parse client crop coordinates or perform auto-localization on Photo 1
    crop_box = None
    detected_label = None

    if crop_x is not None and crop_y is not None and crop_width is not None and crop_height is not None:
        unit = (crop_unit or "percent").strip().lower()
        if unit in ("%", "percent"):
            if not (crop_x <= 1 and crop_y <= 1 and crop_width >= 98 and crop_height >= 98):
                crop_box = {
                    "unit": "%",
                    "x": max(0.0, float(crop_x)),
                    "y": max(0.0, float(crop_y)),
                    "width": max(1.0, float(crop_width)),
                    "height": max(1.0, float(crop_height)),
                }
        else:
            crop_box = {
                "unit": "pixel",
                "x": max(0.0, float(crop_x)),
                "y": max(0.0, float(crop_y)),
                "width": max(5.0, float(crop_width)),
                "height": max(5.0, float(crop_height)),
            }

    if not crop_box and auto_localize:
        try:
            loc = object_localization_service.detect_objects(photo1_img, item_title=title)
            if loc.get("detected") and loc.get("crop_box"):
                crop_box = loc["crop_box"]
                detected_label = loc.get("label")
        except Exception as e:
            logger.warning("Auto-localization failed during caption generation: %s", e)

    # Apply crop to Photo 1 for focused analysis
    target_crop_img = photo1_img
    crop_applied = False
    if crop_box:
        try:
            target_crop_img = object_localization_service.crop_image(photo1_img, crop_box)
            crop_applied = True
        except Exception as e:
            logger.warning("Crop application failed: %s", e)

    # 5. Generate fine-tuned BLIP caption on the cropped target object
    try:
        blip_result = blip_caption_service.generate_caption(
            image_input=target_crop_img,
            prompt=prompt,
            item_title=title,
            crop_box=None, # Already cropped to target_crop_img
        )
    except Exception as e:
        logger.error("BLIP caption inference failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Image caption generation failed: {e}",
        )

    # 6. Computer Vision Attribute Extraction
    category = blip_result.get("suggested_category") or "other"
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

    # 6a. Color extraction (dominant, secondary, case vs device)
    color_info = item_attribute_service.extract_colors(target_crop_img, is_electronics=is_electronics)

    # 6b. Brand & text recognition (from Photo 2 close-up and target crop)
    brand_info = item_attribute_service.detect_brand_and_text(
        full_image=target_crop_img,
        brand_close_up=photo2_img,
        title_hint=title,
        caption_text=blip_result.get("description", blip_result["caption"]),
    )
    # Merge Florence-2 detections if present
    if blip_result.get("brand") and brand_info.get("brand") == "Unknown":
        brand_info["brand"] = blip_result["brand"]
    if blip_result.get("model") and brand_info.get("model") == "Not identifiable from this image":
        brand_info["model"] = blip_result["model"]
    if blip_result.get("ocr_labels"):
        merged_text = list(dict.fromkeys(brand_info.get("visible_text", []) + blip_result["ocr_labels"]))
        brand_info["visible_text"] = merged_text

    # 6c. Damage and scratch assessment (from Photo 3 or target crop)
    damage_source_img = photo3_img if photo3_img else target_crop_img
    damage_info = item_attribute_service.detect_damage_and_scratches(
        damage_source_img,
        is_damage_close_up=bool(photo3_img),
    )

    # 6d. Category-specific features
    features = item_attribute_service.extract_electronics_features(
        image=target_crop_img,
        category=category,
        title=title,
        caption=blip_result.get("description", blip_result["caption"]),
    )

    # 6e. Cross-photo consistency check
    inconsistency_warning = None
    if photo2_img:
        photo2_colors = item_attribute_service.extract_colors(photo2_img)
        # Check if Photo 2 completely contradicts Photo 1 (e.g. bright blue vs pitch black in daylight)
        if not color_info["is_ambiguous"] and not photo2_colors["is_ambiguous"]:
            if color_info["primary_color"] not in (photo2_colors["primary_color"], photo2_colors["secondary_color"]):
                if photo2_colors["primary_color"] not in ("Silver / Gray", "White", "Black"):
                    inconsistency_warning = "Photo 2 color tones differ from Photo 1. Please verify that all uploaded photos show the same item."

    # 7. Synthesize into one unified object-focused description & attributes
    synth = item_attribute_service.synthesize_multiphoto_analysis(
        title=title,
        category=category,
        blip_caption=blip_result.get("description", blip_result["caption"]),
        photo1_colors=color_info,
        photo2_brand_info=brand_info,
        photo3_damage_info=damage_info,
        electronics_features=features,
        has_brand_photo=bool(photo2_img),
        has_damage_photo=bool(photo3_img),
        inconsistency_warning=inconsistency_warning,
        detected_label=detected_label,
    )

    formatted_crop_box = None
    if crop_box and isinstance(crop_box, dict):
        formatted_crop_box = CropBox(**crop_box)

    return CaptionResponse(
        success=True,
        item_category=synth["item_category"],
        brand=synth["brand"],
        model=synth["model"],
        primary_color=synth["primary_color"],
        secondary_color=synth["secondary_color"],
        case_color=synth["case_color"],
        visible_features=synth["visible_features"],
        visible_damage=synth["visible_damage"],
        damage_assessment=synth["damage_assessment"],
        description=synth["description"] if (photo2_img or photo3_img) else blip_result.get("description", blip_result["caption"]),
        caption=blip_result["caption"],
        suggested_title=title if title and title.strip() else blip_result.get("suggested_title"),
        suggested_category=synth["item_category"],
        suggested_color=synth["primary_color"] if synth["primary_color"] != "Unknown" else blip_result.get("suggested_color"),
        model_name=f"{blip_caption_service.model_name} + CV Attribute Engine",
        device=blip_caption_service.device,
        crop_applied=crop_applied,
        crop_box=formatted_crop_box,
        detected_label=detected_label,
        photos_analyzed=synth["photos_analyzed"],
        warnings=synth["warnings"],
    )
