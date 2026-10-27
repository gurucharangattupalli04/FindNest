"""
Backward-compatibility adapter for Florence-2 and legacy BLIP Caption Service.
Imports and aliases Florence2CaptionService as BlipCaptionService.
"""
from app.services.florence2_caption_service import (
    Florence2CaptionService,
    florence2_caption_service,
    FINDNEST_CATEGORIES,
    COMMON_COLORS,
)

# Maintain exact class and singleton names for existing imports
BlipCaptionService = Florence2CaptionService
blip_caption_service = florence2_caption_service

__all__ = [
    "BlipCaptionService",
    "blip_caption_service",
    "FINDNEST_CATEGORIES",
    "COMMON_COLORS",
]
