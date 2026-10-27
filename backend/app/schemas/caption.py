"""
Pydantic schemas for BLIP Image Captioning, Object Localization, Detailed Attribute Extraction,
and Multi-Photo Item Analysis.
"""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CropBox(BaseModel):
    unit: str = Field("pixel", description="Coordinate unit ('pixel' or '%')")
    x: float = Field(..., description="Top-left X coordinate")
    y: float = Field(..., description="Top-left Y coordinate")
    width: float = Field(..., description="Box width")
    height: float = Field(..., description="Box height")


class DetectedCandidate(BaseModel):
    label: str = Field(..., description="COCO or mapped item category name")
    confidence: float = Field(..., description="Detection confidence score (0.0 - 1.0)")
    box_pixels: List[float] = Field(..., description="[x1, y1, x2, y2] coordinates in pixels")
    box_percent: CropBox = Field(..., description="Normalized percentage box coordinates")
    title_match_score: float = Field(0.0, description="Semantic match score with title")
    is_match: bool = Field(False, description="Whether candidate matches provided item title")
    area_ratio: float = Field(0.0, description="Ratio of object area to total image area")


class LocalizationResponse(BaseModel):
    success: bool = Field(True, description="Whether localization request succeeded")
    detected: bool = Field(False, description="Whether target object was reliably localized")
    label: Optional[str] = Field(None, description="Category label of selected object")
    confidence: Optional[float] = Field(None, description="Confidence of selected object")
    crop_box: Optional[CropBox] = Field(None, description="Padded pixel crop coordinates")
    crop_box_percent: Optional[CropBox] = Field(None, description="Padded percentage crop coordinates for ReactCrop")
    message: str = Field(..., description="Status message or guidance for manual crop")
    candidates: List[DetectedCandidate] = Field(default_factory=list, description="All detected object candidates")


class CaptionRequest(BaseModel):
    image_url: Optional[str] = Field(None, description="URL or relative path of an already uploaded image")
    prompt: Optional[str] = Field(None, description="Optional conditional prompt for caption generation")
    item_title: Optional[str] = Field(None, description="Optional item title hint")
    crop_box: Optional[CropBox] = Field(None, description="Optional crop box coordinates")


class CaptionResponse(BaseModel):
    success: bool = Field(True, description="Whether caption generation succeeded")
    item_category: str = Field("other", description="Classified category")
    brand: str = Field("Unknown", description="Identified brand or 'Unknown'")
    model: str = Field("Not identifiable from this image", description="Identified model or 'Not identifiable from this image'")
    primary_color: Optional[str] = Field(None, description="Dominant primary color")
    secondary_color: Optional[str] = Field(None, description="Secondary accent color")
    case_color: Optional[str] = Field("Unknown", description="Protective case color if distinguishable")
    visible_features: List[str] = Field(default_factory=list, description="List of visible physical features")
    visible_damage: List[str] = Field(default_factory=list, description="List of confirmed scratches, cracks, or damage")
    damage_assessment: str = Field("Unable to assess condition confidently", description="Condition summary")
    visible_text: List[str] = Field(default_factory=list, description="Visible text or logo glyphs")
    description: str = Field(..., description="Object-focused description synthesized from photos")
    caption: str = Field(..., description="Raw caption from fine-tuned BLIP model")
    suggested_title: Optional[str] = Field(None, description="Auto-inferred title for the item")
    suggested_category: Optional[str] = Field("other", description="Auto-classified FindNest category")
    suggested_color: Optional[str] = Field(None, description="Auto-detected color")
    model_name: str = Field("fine-tuned Florence-2", description="Model identifier")
    device: str = Field("cpu", description="Execution device (cuda or cpu)")
    crop_applied: bool = Field(False, description="Whether a localized crop was used for captioning")
    crop_box: Optional[CropBox] = Field(None, description="Coordinates of crop used")
    detected_label: Optional[str] = Field(None, description="Detected object label if auto-localized")
    photos_analyzed: int = Field(1, description="Number of photos analyzed together (1-3)")
    warnings: List[str] = Field(default_factory=list, description="Any warnings such as photo inconsistency")


class CaptionStatusResponse(BaseModel):
    available: bool = Field(..., description="Whether the fine-tuned BLIP model is discovered")
    is_loaded: bool = Field(..., description="Whether the model weights are currently resident in memory")
    detector_loaded: bool = Field(False, description="Whether the object localization model is resident in memory")
    model_path: Optional[str] = Field(None, description="Path where model weights were located")
    device: str = Field("cpu", description="Inference device")
    error: Optional[str] = Field(None, description="Error details if model initialization failed")
