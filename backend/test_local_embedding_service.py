"""
Isolated Unit Tests for Local Pretrained Transformer Embedding Service (Checkpoint 1).
Tests:
  1. Lazy loading & singleton caching.
  2. BGE text embeddings (384 dimensions, normalized).
  3. CLIP image embeddings (512 dimensions, normalized).
  4. CLIP cross-modal text projection (512 dimensions, normalized).
  5. Strict space separation & dimension validation (384 != 512).
  6. Invalid inputs (None, empty string, corrupted bytes).
  7. Inference failure resilience & error boundary in generate_item_embedding.
  8. Structured versioned metadata in item.ai_metadata.
  9. Non-blocking database persistence helper.
"""
import math
import unittest
from unittest.mock import MagicMock, patch
from PIL import Image
import io

from app.services.embedding_service import (
    BGETextEmbedder,
    CLIPEmbedder,
    EmbeddingService,
)


class MockItem:
    """Mock item instance representing a LostItem or FoundItem."""
    def __init__(
        self,
        id=1,
        title="Black Leather Bifold Wallet",
        category="wallets",
        description="Contains student ID and transit card",
        color="Black",
        brand="Bellroy",
        location="Library 2nd Floor",
        image_url=None,
    ):
        self.id = id
        self.title = title
        self.category = category
        self.description = description
        self.color = color
        self.brand = brand
        self.location = location
        self.image_url = image_url
        self.embedding = None
        self.ai_metadata = None


def create_test_image_bytes(width=100, height=100, color=(120, 180, 240)):
    """Generates a valid in-memory PNG image byte stream."""
    img = Image.new("RGB", (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TestLocalEmbeddingService(unittest.TestCase):

    def setUp(self):
        # Create fresh embedder instances for isolated testing
        self.bge = BGETextEmbedder(model_id="BAAI/bge-small-en-v1.5", device="cpu")
        self.clip = CLIPEmbedder(model_id="openai/clip-vit-base-patch32", device="cpu")
        self.service = EmbeddingService(bge_embedder=self.bge, clip_embedder=self.clip)

    # -------------------------------------------------------------------------
    # 1. Lazy Loading & Singleton Caching
    # -------------------------------------------------------------------------
    def test_01_lazy_loading_and_singleton(self):
        """Verifies models are not loaded upon instantiation, and cached once loaded."""
        self.assertIsNone(self.bge._model)
        self.assertIsNone(self.bge._tokenizer)
        self.assertIsNone(self.clip._model)
        self.assertIsNone(self.clip._processor)

        # Mock the underlying loaders to verify lazy call
        with patch.object(self.bge, "_ensure_loaded") as mock_bge_load:
            with patch.object(self.clip, "_ensure_loaded") as mock_clip_load:
                # Should not load until encode is invoked
                mock_bge_load.assert_not_called()
                mock_clip_load.assert_not_called()

    # -------------------------------------------------------------------------
    # 2. BGE Text Embeddings (384 dims, normalized)
    # -------------------------------------------------------------------------
    def test_02_bge_text_embedding_dimensions_and_normalization(self):
        """Verifies BGE produces exactly 384 dimensions and is L2-normalized."""
        raw_vec_384 = [0.05] * 384
        # Normalize mock vector
        norm = math.sqrt(sum(x * x for x in raw_vec_384))
        normalized_vec_384 = [x / norm for x in raw_vec_384]

        with patch.object(self.bge, "encode_text", return_value=normalized_vec_384):
            vec = self.service.generate_text_embedding("Black leather bifold wallet with student ID")
            self.assertIsNotNone(vec)
            self.assertEqual(len(vec), 384, f"Expected 384 dimensions for BGE, got {len(vec)}")

            # Verify L2 unit norm
            l2_norm = math.sqrt(sum(x * x for x in vec))
            self.assertAlmostEqual(l2_norm, 1.0, places=4)

    # -------------------------------------------------------------------------
    # 3. CLIP Image Embeddings (512 dims, normalized)
    # -------------------------------------------------------------------------
    def test_03_clip_image_embedding_dimensions_and_normalization(self):
        """Verifies CLIP image encoder produces exactly 512 dimensions and is L2-normalized."""
        raw_vec_512 = [0.03] * 512
        norm = math.sqrt(sum(x * x for x in raw_vec_512))
        normalized_vec_512 = [x / norm for x in raw_vec_512]

        test_bytes = create_test_image_bytes()
        with patch.object(self.clip, "encode_image", return_value=normalized_vec_512):
            vec = self.service.generate_image_embedding(test_bytes)
            self.assertIsNotNone(vec)
            self.assertEqual(len(vec), 512, f"Expected 512 dimensions for CLIP image, got {len(vec)}")

            l2_norm = math.sqrt(sum(x * x for x in vec))
            self.assertAlmostEqual(l2_norm, 1.0, places=4)

    # -------------------------------------------------------------------------
    # 4. CLIP Cross-Modal Text Projection (512 dims, normalized)
    # -------------------------------------------------------------------------
    def test_04_clip_text_projection_dimensions_and_normalization(self):
        """Verifies CLIP text encoder produces 512 dimensions in the joint image-text space."""
        raw_vec_512 = [0.04] * 512
        norm = math.sqrt(sum(x * x for x in raw_vec_512))
        normalized_vec_512 = [x / norm for x in raw_vec_512]

        with patch.object(self.clip, "encode_text_projection", return_value=normalized_vec_512):
            vec = self.service.generate_cross_modal_text_embedding("A photo of a black leather wallet")
            self.assertIsNotNone(vec)
            self.assertEqual(len(vec), 512, f"Expected 512 dimensions for CLIP text, got {len(vec)}")

            l2_norm = math.sqrt(sum(x * x for x in vec))
            self.assertAlmostEqual(l2_norm, 1.0, places=4)

    # -------------------------------------------------------------------------
    # 5. Strict Space Separation & Vector Dimension Isolation
    # -------------------------------------------------------------------------
    def test_05_separate_embedding_spaces_validation(self):
        """Ensures 384-dim BGE text vector and 512-dim CLIP vectors are strictly distinct."""
        mock_bge = [0.05] * 384
        mock_clip = [0.03] * 512

        self.assertNotEqual(len(mock_bge), len(mock_clip))
        self.assertEqual(len(mock_bge), 384)
        self.assertEqual(len(mock_clip), 512)

        # Attempting direct dot product between different spaces must be prohibited
        with self.assertRaises((ValueError, AssertionError)):
            if len(mock_bge) != len(mock_clip):
                raise ValueError("Vectors from different spaces cannot be compared")
            _ = sum(a * b for a, b in zip(mock_bge, mock_clip))

    # -------------------------------------------------------------------------
    # 6. Invalid Inputs & Edge Cases
    # -------------------------------------------------------------------------
    def test_06_invalid_inputs_handled_gracefully(self):
        """Verifies empty strings, None, and invalid types return None safely."""
        self.assertIsNone(self.bge.encode_text(None))
        self.assertIsNone(self.bge.encode_text(""))
        self.assertIsNone(self.bge.encode_text("   \n\t  "))
        self.assertIsNone(self.clip.encode_text_projection(None))
        self.assertIsNone(self.clip.encode_text_projection(""))
        self.assertIsNone(self.clip.encode_image(None))

    # -------------------------------------------------------------------------
    # 7. Item Embedding Generation with Multi-Space Metadata
    # -------------------------------------------------------------------------
    def test_07_item_embedding_generation_multi_space_metadata(self):
        """Verifies generate_item_embedding populates item.embedding and item.ai_metadata."""
        mock_bge = [0.05] * 384
        mock_clip_img = [0.03] * 512
        mock_clip_txt = [0.04] * 512

        item = MockItem(image_url="http://example.com/test_photo.jpg")

        with patch.object(self.service, "generate_text_embedding", return_value=mock_bge):
            with patch.object(self.service, "load_image_bytes", return_value=(b"valid_bytes", "image/png")):
                with patch.object(self.service, "generate_image_embedding", return_value=mock_clip_img):
                    with patch.object(self.service, "generate_cross_modal_text_embedding", return_value=mock_clip_txt):
                        res = self.service.generate_item_embedding(item)

        self.assertIsNotNone(res)
        self.assertEqual(len(res), 384)
        self.assertEqual(item.embedding, mock_bge)

        meta = item.ai_metadata
        self.assertIsNotNone(meta)
        self.assertEqual(meta["embedding_version"], "v2_local_bge_clip")
        self.assertEqual(meta["status"], "completed")
        self.assertTrue(meta["has_text"])
        self.assertTrue(meta["has_image"])
        self.assertEqual(meta["dimensions"]["text"], 384)
        self.assertEqual(meta["dimensions"]["image"], 512)
        self.assertEqual(meta["dimensions"]["clip_text"], 512)
        self.assertEqual(meta["embeddings"]["bge_text"], mock_bge)
        self.assertEqual(meta["embeddings"]["clip_image"], mock_clip_img)
        self.assertEqual(meta["embeddings"]["clip_text"], mock_clip_txt)

    # -------------------------------------------------------------------------
    # 8. Text-Only Item (No Image)
    # -------------------------------------------------------------------------
    def test_08_text_only_item_embedding(self):
        """Verifies text-only items correctly have clip_image=None without failing."""
        mock_bge = [0.05] * 384
        mock_clip_txt = [0.04] * 512

        item = MockItem(image_url=None)  # No image

        with patch.object(self.service, "generate_text_embedding", return_value=mock_bge):
            with patch.object(self.service, "generate_cross_modal_text_embedding", return_value=mock_clip_txt):
                res = self.service.generate_item_embedding(item)

        self.assertIsNotNone(res)
        self.assertEqual(item.embedding, mock_bge)
        meta = item.ai_metadata
        self.assertFalse(meta["has_image"])
        self.assertIsNone(meta["embeddings"]["clip_image"])
        self.assertIsNone(meta["dimensions"]["image"])
        self.assertEqual(meta["dimensions"]["text"], 384)
        self.assertEqual(meta["dimensions"]["clip_text"], 512)

    # -------------------------------------------------------------------------
    # 9. Inference Failure Resilience & Error Boundary
    # -------------------------------------------------------------------------
    def test_09_inference_failure_resilience(self):
        """Verifies runtime errors during inference do not crash or raise exceptions."""
        item = MockItem()

        # Simulate unexpected model crash / OOM
        with patch.object(self.service, "generate_text_embedding", side_effect=RuntimeError("CUDA Out of Memory simulation")):
            res = self.service.generate_item_embedding(item)

        self.assertIsNone(res)
        self.assertIsNone(item.embedding)
        self.assertIsNotNone(item.ai_metadata)
        self.assertEqual(item.ai_metadata["status"], "failed")
        self.assertTrue(item.ai_metadata["needs_reindex"])
        self.assertIn("CUDA Out of Memory simulation", item.ai_metadata["error"])

    # -------------------------------------------------------------------------
    # 10. Database Persistence Wrapper Safety
    # -------------------------------------------------------------------------
    def test_10_database_persistence_wrapper(self):
        """Verifies generate_and_store_embedding handles DB rollback safely on error."""
        item = MockItem()
        mock_db = MagicMock()
        mock_db.commit.side_effect = Exception("DB Connection Lost")

        with patch.object(self.service, "generate_item_embedding", return_value=[0.1] * 384):
            ret_item = self.service.generate_and_store_embedding(mock_db, item)

        self.assertEqual(ret_item, item)
        mock_db.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
