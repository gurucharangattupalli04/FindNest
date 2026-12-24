"""
AI Embedding service for FindNest.
Uses local pretrained transformer models:
  - BAAI/bge-small-en-v1.5 (384 dimensions) for dense text embeddings.
  - openai/clip-vit-base-patch32 (512 dimensions) for image and cross-modal embeddings.

Guarantees:
  - Strict separation between BGE 384-dim text space and CLIP 512-dim joint space.
  - Lazy initialization and thread-safe singleton caching.
  - Safe, non-blocking execution: model or input failures never prevent item creation or updates.
  - Zero paid API calls.
"""
import io
import logging
import mimetypes
import os
import threading
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from PIL import Image

from app.db.repositories import found_item_repo, lost_item_repo
from app.models.lost_item import LostItem
from app.core.config import settings

logger = logging.getLogger(__name__)


# =============================================================================
# 1. BGE Text Embedder (BAAI/bge-small-en-v1.5 - 384 dims)
# =============================================================================

class BGETextEmbedder:
    """
    Singleton wrapper for BAAI/bge-small-en-v1.5 dense text embeddings.
    Provides thread-safe lazy loading and L2-normalized 384-dimensional vectors.
    """
    def __init__(self, model_id: Optional[str] = None, device: Optional[str] = None):
        self.model_id = model_id or getattr(settings, "TEXT_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
        self.device = device or getattr(settings, "EMBEDDING_DEVICE", "cpu")
        self.expected_dim = getattr(settings, "TEXT_EMBEDDING_DIMENSIONS", 384)
        self._tokenizer = None
        self._model = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        """Lazy thread-safe initialization of BGE model and tokenizer."""
        if self._model is not None and self._tokenizer is not None:
            return
        with self._lock:
            if self._model is None or self._tokenizer is None:
                logger.info(f"[BGETextEmbedder] Loading local model '{self.model_id}' on device '{self.device}'...")
                try:
                    import torch
                    from transformers import AutoTokenizer, AutoModel

                    tokenizer = AutoTokenizer.from_pretrained(self.model_id)
                    model = AutoModel.from_pretrained(self.model_id)
                    model.eval()
                    model.to(self.device)

                    self._tokenizer = tokenizer
                    self._model = model
                    logger.info(f"[BGETextEmbedder] Model '{self.model_id}' successfully loaded.")
                except Exception as exc:
                    logger.error(f"[BGETextEmbedder] Failed to load model '{self.model_id}': {exc}", exc_info=True)
                    raise

    @staticmethod
    def _mean_pooling(model_output, attention_mask):
        """Computes attention-weighted mean pooling across token embeddings."""
        import torch
        token_embeddings = model_output[0]  # First element contains hidden states
        input_mask_expanded = attention_mask.unsqueeze(-1).expand(token_embeddings.size()).float()
        return torch.sum(token_embeddings * input_mask_expanded, 1) / torch.clamp(input_mask_expanded.sum(1), min=1e-9)

    def encode_text(self, text: Optional[str]) -> Optional[List[float]]:
        """
        Encodes a single text string into a normalized 384-dim BGE vector.
        Returns list of floats or None if text is empty/invalid.
        """
        if not text or not isinstance(text, str) or not text.strip():
            return None

        self._ensure_loaded()
        import torch
        import torch.nn.functional as F

        try:
            clean_text = text.strip()
            encoded = self._tokenizer(
                clean_text,
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt"
            )
            encoded = {k: v.to(self.device) for k, v in encoded.items()}

            with torch.no_grad():
                model_output = self._model(**encoded)
                sentence_embeddings = self._mean_pooling(model_output, encoded["attention_mask"])
                sentence_embeddings = F.normalize(sentence_embeddings, p=2, dim=1)

            vector = sentence_embeddings[0].cpu().tolist()
            if len(vector) != self.expected_dim:
                logger.warning(
                    f"[BGETextEmbedder] Dimension mismatch: expected {self.expected_dim}, got {len(vector)}"
                )
            return [float(x) for x in vector]
        except Exception as exc:
            logger.error(f"[BGETextEmbedder] Error encoding text: {exc}", exc_info=True)
            raise


# =============================================================================
# 2. CLIP Embedder (openai/clip-vit-base-patch32 - 512 dims)
# =============================================================================

class CLIPEmbedder:
    """
    Singleton wrapper for openai/clip-vit-base-patch32 visual and cross-modal embeddings.
    Embeds both photos and text into the same joint 512-dimensional latent space.
    """
    def __init__(self, model_id: Optional[str] = None, device: Optional[str] = None):
        self.model_id = model_id or getattr(settings, "IMAGE_EMBEDDING_MODEL", "openai/clip-vit-base-patch32")
        self.device = device or getattr(settings, "EMBEDDING_DEVICE", "cpu")
        self.expected_dim = getattr(settings, "IMAGE_EMBEDDING_DIMENSIONS", 512)
        self._processor = None
        self._model = None
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        """Lazy thread-safe initialization of CLIP processor and model."""
        if self._model is not None and self._processor is not None:
            return
        with self._lock:
            if self._model is None or self._processor is None:
                logger.info(f"[CLIPEmbedder] Loading local CLIP model '{self.model_id}' on device '{self.device}'...")
                try:
                    from transformers import CLIPProcessor, CLIPModel

                    processor = CLIPProcessor.from_pretrained(self.model_id)
                    model = CLIPModel.from_pretrained(self.model_id)
                    model.eval()
                    model.to(self.device)

                    self._processor = processor
                    self._model = model
                    logger.info(f"[CLIPEmbedder] Model '{self.model_id}' successfully loaded.")
                except Exception as exc:
                    logger.error(f"[CLIPEmbedder] Failed to load CLIP model '{self.model_id}': {exc}", exc_info=True)
                    raise

    def encode_image(self, image_data: Union[Image.Image, bytes]) -> Optional[List[float]]:
        """
        Encodes a PIL Image or image bytes into a normalized 512-dim visual vector.
        """
        if image_data is None:
            return None

        self._ensure_loaded()
        import torch
        import torch.nn.functional as F

        try:
            if isinstance(image_data, bytes):
                image = Image.open(io.BytesIO(image_data)).convert("RGB")
            elif isinstance(image_data, Image.Image):
                image = image_data.convert("RGB")
            else:
                return None

            # Guard against degenerate tiny images (e.g. 1x1 stubs) confusing channel detection
            if image.width < 10 or image.height < 10:
                image = image.resize((224, 224), Image.Resampling.BICUBIC)

            inputs = self._processor(images=image, return_tensors="pt")
            inputs = {k: v.to(self.device) for k, v in inputs.items()}

            with torch.no_grad():
                image_features = self._model.get_image_features(**inputs)
                image_features = F.normalize(image_features, p=2, dim=1)

            vector = image_features[0].cpu().tolist()
            if len(vector) != self.expected_dim:
                logger.warning(
                    f"[CLIPEmbedder] Dimension mismatch: expected {self.expected_dim}, got {len(vector)}"
                )
            return [float(x) for x in vector]
        except Exception as exc:
            logger.error(f"[CLIPEmbedder] Error encoding image: {exc}", exc_info=True)
            raise

    def encode_text_projection(self, text: Optional[str]) -> Optional[List[float]]:
        """
        Projects text into the 512-dim CLIP joint latent space for cross-modal text-image matching.
        """
        if not text or not isinstance(text, str) or not text.strip():
            return None

        self._ensure_loaded()
        import torch
        import torch.nn.functional as F

        try:
            clean_text = text.strip()
            inputs = self._processor(
                text=clean_text,
                return_tensors="pt",
                padding=True,
                truncation=True,
                max_length=77  # CLIP context limit
            )
            inputs = {k: v.to(self.device) for k, v in inputs.items()}

            with torch.no_grad():
                text_features = self._model.get_text_features(**inputs)
                text_features = F.normalize(text_features, p=2, dim=1)

            vector = text_features[0].cpu().tolist()
            if len(vector) != self.expected_dim:
                logger.warning(
                    f"[CLIPEmbedder] Dimension mismatch: expected {self.expected_dim}, got {len(vector)}"
                )
            return [float(x) for x in vector]
        except Exception as exc:
            logger.error(f"[CLIPEmbedder] Error encoding cross-modal text projection: {exc}", exc_info=True)
            raise


# =============================================================================
# 3. Main Embedding Service
# =============================================================================

class EmbeddingService:
    """
    High-level embedding orchestrator for FindNest reports and semantic search.
    Coordinates local BGE and CLIP models with fallback resilience and versioned metadata.
    """
    def __init__(
        self,
        bge_embedder: Optional[BGETextEmbedder] = None,
        clip_embedder: Optional[CLIPEmbedder] = None,
    ):
        self.bge_embedder = bge_embedder or BGETextEmbedder()
        self.clip_embedder = clip_embedder or CLIPEmbedder()

    def build_text_prompt(self, item: Any) -> str:
        """
        Builds a comprehensive, structured text prompt from item fields.
        Includes title, category, description, color, brand, and location.
        """
        category_val = getattr(item, "category", None)
        if hasattr(category_val, "value"):
            category_str = category_val.value
        elif category_val:
            category_str = str(category_val)
        else:
            category_str = "Unspecified"

        lines = [
            f"Title: {item.title}",
            f"Category: {category_str}",
            f"Description: {item.description or 'No description provided'}",
        ]
        if getattr(item, "color", None):
            lines.append(f"Color: {item.color}")
        if getattr(item, "brand", None):
            lines.append(f"Brand: {item.brand}")
        if getattr(item, "location", None):
            lines.append(f"Location: {item.location}")

        return "\n".join(lines)

    def _detect_mime_type(self, content: bytes, filename: str = "") -> str:
        """Detects image MIME type from magic byte signatures or extension."""
        if content.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        elif content.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        elif content.startswith(b"RIFF") and len(content) >= 12 and content[8:12] == b"WEBP":
            return "image/webp"

        guessed, _ = mimetypes.guess_type(filename)
        if guessed in ("image/jpeg", "image/png", "image/webp"):
            return guessed

        ext = Path(filename).suffix.lower()
        if ext in (".jpg", ".jpeg"):
            return "image/jpeg"
        elif ext == ".png":
            return "image/png"
        elif ext == ".webp":
            return "image/webp"

        return "image/jpeg"

    def load_image_bytes(self, image_url: Optional[str]) -> Optional[Tuple[bytes, str]]:
        """
        Loads image bytes and MIME type from local disk or remote URL.
        Returns (image_bytes, mime_type) or None if not accessible.
        """
        if not image_url or not isinstance(image_url, str) or not image_url.strip():
            return None

        url = image_url.strip()

        # 1. Local filesystem / static uploads
        if not (url.startswith("http://") or url.startswith("https://")):
            clean_path = url.split("?")[0].lstrip("/")
            filename = Path(clean_path).name

            potential_paths = [
                Path(settings.UPLOAD_DIR) / filename,
                Path("backend") / settings.UPLOAD_DIR / filename,
                Path(clean_path),
                Path("backend") / clean_path,
            ]
            for p in potential_paths:
                if p.is_file():
                    try:
                        data = p.read_bytes()
                        mime = self._detect_mime_type(data, filename)
                        return data, mime
                    except Exception as exc:
                        logger.warning(f"Failed to read local image {p}: {exc}")
                        return None
            return None

        # 2. Remote URL (e.g. Firebase Storage, Cloud CDN)
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "FindNest-AI-Agent/1.0"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = resp.read()
                max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
                if len(data) > max_bytes:
                    logger.warning(f"Remote image exceeds {settings.MAX_UPLOAD_SIZE_MB}MB limit.")
                    return None
                header_mime = resp.headers.get_content_type()
                mime = header_mime if header_mime in ("image/jpeg", "image/png", "image/webp") else self._detect_mime_type(data, url)
                return data, mime
        except Exception as exc:
            logger.warning(f"Failed to fetch remote image from {url}: {exc}")
            return None

    def generate_text_embedding(self, text: Optional[str]) -> Optional[List[float]]:
        """Encodes text using local BGE model (384 dimensions)."""
        return self.bge_embedder.encode_text(text)

    def generate_image_embedding(self, image_data: Union[Image.Image, bytes]) -> Optional[List[float]]:
        """Encodes image using local CLIP model (512 dimensions)."""
        return self.clip_embedder.encode_image(image_data)

    def generate_cross_modal_text_embedding(self, text: Optional[str]) -> Optional[List[float]]:
        """Projects text into the 512-dim CLIP joint latent space."""
        return self.clip_embedder.encode_text_projection(text)

    def generate_item_embedding(self, item: Any) -> Optional[List[float]]:
        """
        Generates local transformer embeddings for an item instance:
          1. BGE 384-dim dense text vector from structured metadata.
          2. CLIP 512-dim visual vector from photo (if available).
          3. CLIP 512-dim text projection vector for cross-modal similarity.

        Stores the primary text vector in item.embedding and multi-space vectors in item.ai_metadata.
        Never throws on inference errors: records failure safely in ai_metadata and returns None.
        """
        try:
            local_flag = os.environ.get("LOCAL_EMBEDDINGS_ENABLED", "").strip().lower()
            is_cloud = os.environ.get("RENDER", "").strip().lower() in ("true", "1")
            if local_flag in ("0", "false", "no") or (is_cloud and local_flag not in ("1", "true", "yes")):
                item.embedding = None
                existing_meta = getattr(item, "ai_metadata", None)
                meta = dict(existing_meta) if isinstance(existing_meta, dict) else {}
                meta.update({
                    "status": "skipped",
                    "reason": "local_embeddings_disabled_on_cloud" if is_cloud else "local_embeddings_disabled",
                    "needs_reindex": True,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
                item.ai_metadata = meta
                logger.info("[EmbeddingService] Skipping local BGE/CLIP embedding generation (cloud/disabled).")
                return None

            text_prompt = self.build_text_prompt(item)
            bge_vec = self.generate_text_embedding(text_prompt)

            if not bge_vec:
                item.embedding = None
                item.ai_metadata = {
                    "status": "failed",
                    "error": "Failed to generate BGE text embedding",
                    "needs_reindex": True,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
                return None

            # Process photo if present
            clip_img_vec = None
            image_url = getattr(item, "image_url", None)
            if image_url:
                img_data = self.load_image_bytes(image_url)
                if img_data:
                    data_bytes, _ = img_data
                    try:
                        clip_img_vec = self.generate_image_embedding(data_bytes)
                    except Exception as clip_err:
                        logger.warning(f"[EmbeddingService] Failed to generate CLIP image embedding: {clip_err}")

            # Pre-compute cross-modal CLIP text projection
            clip_txt_vec = None
            try:
                clip_txt_vec = self.generate_cross_modal_text_embedding(text_prompt)
            except Exception as clip_txt_err:
                logger.warning(f"[EmbeddingService] Failed to generate CLIP text projection: {clip_txt_err}")

            # Assign primary vector and structured versioned metadata
            item.embedding = bge_vec
            item.ai_metadata = {
                "embedding_version": "v2_local_bge_clip",
                "model_text": self.bge_embedder.model_id,
                "model_vision": self.clip_embedder.model_id,
                "dimensions": {
                    "text": len(bge_vec),
                    "image": len(clip_img_vec) if clip_img_vec else None,
                    "clip_text": len(clip_txt_vec) if clip_txt_vec else None,
                },
                "embeddings": {
                    "bge_text": bge_vec,
                    "clip_image": clip_img_vec,
                    "clip_text": clip_txt_vec,
                },
                "has_image": clip_img_vec is not None,
                "has_text": True,
                "status": "completed",
                "embedded_at": datetime.now(timezone.utc).isoformat(),
            }
            logger.info(f"Generated local embeddings for item (text={len(bge_vec)}d, image={len(clip_img_vec) if clip_img_vec else 0}d).")
            return bge_vec
        except Exception as exc:
            logger.error(f"[EmbeddingService] Error generating local embeddings for item: {exc}", exc_info=True)
            item.embedding = None
            item.ai_metadata = {
                "status": "failed",
                "error": str(exc),
                "needs_reindex": True,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            return None

    def generate_and_store_embedding(self, db: Any, item: Any) -> Any:
        """
        Computes local embedding for an item and immediately persists it to Cloud Firestore.
        Safe against any exceptions to prevent breaking item flows.
        """
        try:
            self.generate_item_embedding(item)
            if isinstance(item, LostItem):
                lost_item_repo.save(db, item)
            else:
                found_item_repo.save(db, item)
        except Exception as exc:
            logger.warning(f"Error persisting local embedding to Firestore: {exc}")
        return item


# Global singleton instance
embedding_service = EmbeddingService()
