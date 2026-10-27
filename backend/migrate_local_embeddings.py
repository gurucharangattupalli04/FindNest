"""
FindNest Checkpoint 3: Controlled Database Migration Script.
Performs staged, reversible migration of item embeddings from legacy Gemini to local transformers:
  - BAAI/bge-small-en-v1.5 (384-dim dense text space)
  - openai/clip-vit-base-patch32 (512-dim image & cross-modal space)

Safeguards:
  1. Verifies that active backup exists before writing.
  2. Preserves existing embeddings in ai_metadata.legacy_embeddings.
  3. Strict dimension & finite-value validation before committing.
  4. Per-record error boundary preventing transaction cascade failures.
  5. Post-migration data integrity verification suite.
"""
import argparse
import logging
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List

from sqlalchemy.orm import Session
from app.db.session import SessionLocal, engine
from app.models.lost_item import LostItem
from app.models.found_item import FoundItem
from app.models.user import User
from app.models.notification import Notification
from app.services.embedding_service import embedding_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("migration")

BGE_DIM = 384
CLIP_DIM = 512


def is_valid_float_vector(vec: Any, expected_dim: int) -> bool:
    if not isinstance(vec, list) or len(vec) != expected_dim:
        return False
    for x in vec:
        if not isinstance(x, (int, float)) or math.isnan(x) or math.isinf(x):
            return False
    return True


def run_migration(dry_run: bool = False) -> Dict[str, Any]:
    print("=" * 75)
    print(f"FINDNEST CHECKPOINT 3: CONTROLLED DATABASE MIGRATION {'[DRY-RUN]' if dry_run else '[LIVE COMMIT]'}")
    print("=" * 75)

    # 1. Verify Active Database Target
    db_url = str(engine.url)
    dialect = engine.dialect.name
    print(f"Active Engine: {dialect.upper()} ({db_url})")
    if dialect != "sqlite" or "findnest_local.db" not in db_url:
        raise RuntimeError(f"Unexpected database target: {db_url}. Migration aborted.")

    # 2. Verify Backup Directory Exists
    backend_dir = Path(__file__).resolve().parent
    backups_dir = backend_dir / "backups"
    recent_backups = list(backups_dir.glob("backup_pre_checkpoint3_*"))
    if not recent_backups:
        raise RuntimeError("No pre-migration backup found in backend/backups/. Run create_verified_backup.py first.")
    latest_backup = sorted(recent_backups)[-1]
    print(f"Verified Backup: {latest_backup.name}")

    db: Session = SessionLocal()
    stats = {
        "lost_total": 0,
        "lost_success": 0,
        "lost_failed": 0,
        "found_total": 0,
        "found_success": 0,
        "found_failed": 0,
        "images_encoded": 0,
        "legacy_preserved": 0,
        "dry_run": dry_run,
    }

    try:
        # Inventory before migration
        initial_users = db.query(User).count()
        initial_lost = db.query(LostItem).count()
        initial_found = db.query(FoundItem).count()
        initial_notifs = db.query(Notification).count()
        stats["lost_total"] = initial_lost
        stats["found_total"] = initial_found

        print(f"\nInitial Records: Users={initial_users}, Lost={initial_lost}, Found={initial_found}, Notifications={initial_notifs}")

        # -------------------------------------------------------------
        # Migrate Lost Items
        # -------------------------------------------------------------
        print("\n" + "-" * 75)
        print(f"STEP 1: MIGRATING {initial_lost} LOST ITEMS...")
        print("-" * 75)
        lost_items: List[LostItem] = db.query(LostItem).order_by(LostItem.id.asc()).all()
        for item in lost_items:
            try:
                # Safe preservation of any legacy embedding (idempotent across re-runs)
                existing_meta = item.ai_metadata if isinstance(item.ai_metadata, dict) else {}
                existing_legacy = existing_meta.get("legacy_embeddings", {}).get("gemini_embedding")
                if existing_legacy is not None:
                    legacy_emb = existing_legacy
                    stats["legacy_preserved"] += 1
                elif isinstance(item.embedding, list) and len(item.embedding) == 768:
                    legacy_emb = item.embedding
                    stats["legacy_preserved"] += 1
                else:
                    legacy_emb = None

                # Generate local transformer embeddings
                text_prompt = embedding_service.build_text_prompt(item)
                bge_vec = embedding_service.generate_text_embedding(text_prompt)

                if not is_valid_float_vector(bge_vec, BGE_DIM):
                    raise ValueError(f"Invalid BGE vector: len={len(bge_vec) if bge_vec else None}")

                # Process photo if present
                clip_img_vec = None
                if item.image_url:
                    img_data = embedding_service.load_image_bytes(item.image_url)
                    if img_data:
                        try:
                            candidate_clip_img = embedding_service.generate_image_embedding(img_data[0])
                            if is_valid_float_vector(candidate_clip_img, CLIP_DIM):
                                clip_img_vec = candidate_clip_img
                                stats["images_encoded"] += 1
                        except Exception as clip_err:
                            logger.warning(f"Could not encode photo for Lost Item #{item.id}: {clip_err}")

                # CLIP text projection
                clip_txt_vec = embedding_service.generate_cross_modal_text_embedding(text_prompt)
                if not is_valid_float_vector(clip_txt_vec, CLIP_DIM):
                    logger.warning(f"Could not generate CLIP text projection for Lost Item #{item.id}")
                    clip_txt_vec = None

                # Construct versioned metadata payload
                existing_meta = item.ai_metadata if isinstance(item.ai_metadata, dict) else {}
                migrated_meta = {
                    **existing_meta,
                    "embedding_version": "v2_local_bge_clip",
                    "model_text": embedding_service.bge_embedder.model_id,
                    "model_vision": embedding_service.clip_embedder.model_id,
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
                    "legacy_embeddings": {
                        "gemini_embedding": legacy_emb,
                    },
                    "has_image": clip_img_vec is not None,
                    "has_text": True,
                    "status": "completed",
                    "migrated_at": datetime.now(timezone.utc).isoformat(),
                }

                item.embedding = bge_vec
                item.ai_metadata = migrated_meta

                if not dry_run:
                    db.flush()
                stats["lost_success"] += 1
                img_tag = f"Img: {CLIP_DIM}d" if clip_img_vec else "NoImg"
                print(f"  [Lost #{item.id:>2}] '{item.title[:28]:<28}' | BGE: {len(bge_vec)}d | {img_tag} | CLIP-Txt: {len(clip_txt_vec) if clip_txt_vec else 0}d | SUCCESS", flush=True)

            except Exception as exc:
                stats["lost_failed"] += 1
                logger.error(f"Failed to migrate Lost Item #{item.id}: {exc}")
                item.ai_metadata = {
                    "status": "failed",
                    "error": str(exc),
                    "needs_reindex": True,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

        # -------------------------------------------------------------
        # Migrate Found Items
        # -------------------------------------------------------------
        print("\n" + "-" * 75)
        print(f"STEP 2: MIGRATING {initial_found} FOUND ITEMS...")
        print("-" * 75)
        found_items: List[FoundItem] = db.query(FoundItem).order_by(FoundItem.id.asc()).all()
        for item in found_items:
            try:
                # Safe preservation of any legacy embedding (idempotent across re-runs)
                existing_meta = item.ai_metadata if isinstance(item.ai_metadata, dict) else {}
                existing_legacy = existing_meta.get("legacy_embeddings", {}).get("gemini_embedding")
                if existing_legacy is not None:
                    legacy_emb = existing_legacy
                    stats["legacy_preserved"] += 1
                elif isinstance(item.embedding, list) and len(item.embedding) == 768:
                    legacy_emb = item.embedding
                    stats["legacy_preserved"] += 1
                else:
                    legacy_emb = None

                text_prompt = embedding_service.build_text_prompt(item)
                bge_vec = embedding_service.generate_text_embedding(text_prompt)

                if not is_valid_float_vector(bge_vec, BGE_DIM):
                    raise ValueError(f"Invalid BGE vector: len={len(bge_vec) if bge_vec else None}")

                clip_img_vec = None
                if item.image_url:
                    img_data = embedding_service.load_image_bytes(item.image_url)
                    if img_data:
                        try:
                            candidate_clip_img = embedding_service.generate_image_embedding(img_data[0])
                            if is_valid_float_vector(candidate_clip_img, CLIP_DIM):
                                clip_img_vec = candidate_clip_img
                                stats["images_encoded"] += 1
                        except Exception as clip_err:
                            logger.warning(f"Could not encode photo for Found Item #{item.id}: {clip_err}")

                clip_txt_vec = embedding_service.generate_cross_modal_text_embedding(text_prompt)
                if not is_valid_float_vector(clip_txt_vec, CLIP_DIM):
                    logger.warning(f"Could not generate CLIP text projection for Found Item #{item.id}")
                    clip_txt_vec = None

                existing_meta = item.ai_metadata if isinstance(item.ai_metadata, dict) else {}
                migrated_meta = {
                    **existing_meta,
                    "embedding_version": "v2_local_bge_clip",
                    "model_text": embedding_service.bge_embedder.model_id,
                    "model_vision": embedding_service.clip_embedder.model_id,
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
                    "legacy_embeddings": {
                        "gemini_embedding": legacy_emb,
                    },
                    "has_image": clip_img_vec is not None,
                    "has_text": True,
                    "status": "completed",
                    "migrated_at": datetime.now(timezone.utc).isoformat(),
                }

                item.embedding = bge_vec
                item.ai_metadata = migrated_meta

                if not dry_run:
                    db.flush()
                stats["found_success"] += 1
                img_tag = f"Img: {CLIP_DIM}d" if clip_img_vec else "NoImg"
                print(f"  [Found #{item.id:>2}] '{item.title[:28]:<28}' | BGE: {len(bge_vec)}d | {img_tag} | CLIP-Txt: {len(clip_txt_vec) if clip_txt_vec else 0}d | SUCCESS", flush=True)

            except Exception as exc:
                stats["found_failed"] += 1
                logger.error(f"Failed to migrate Found Item #{item.id}: {exc}")
                item.ai_metadata = {
                    "status": "failed",
                    "error": str(exc),
                    "needs_reindex": True,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

        # -------------------------------------------------------------
        # Data Integrity Verification (Pre-Commit)
        # -------------------------------------------------------------
        print("\n" + "-" * 75)
        print("STEP 3: PRE-COMMIT DATA INTEGRITY VERIFICATION...")
        print("-" * 75)
        post_users = db.query(User).count()
        post_lost = db.query(LostItem).count()
        post_found = db.query(FoundItem).count()
        post_notifs = db.query(Notification).count()

        assert post_users == initial_users, f"User count altered! {initial_users} -> {post_users}"
        assert post_lost == initial_lost, f"Lost item count altered! {initial_lost} -> {post_lost}"
        assert post_found == initial_found, f"Found item count altered! {initial_found} -> {post_found}"
        assert post_notifs == initial_notifs, f"Notification count altered! {initial_notifs} -> {post_notifs}"

        print(f"  PASS: Record counts preserved (Users={post_users}, Lost={post_lost}, Found={post_found}, Notifications={post_notifs})")

        # Check every migrated record in session before commit
        missing_embs = 0
        for item in db.query(LostItem).all():
            if not is_valid_float_vector(item.embedding, BGE_DIM):
                missing_embs += 1
            meta = item.ai_metadata
            if not isinstance(meta, dict) or meta.get("embedding_version") != "v2_local_bge_clip":
                missing_embs += 1
        for item in db.query(FoundItem).all():
            if not is_valid_float_vector(item.embedding, BGE_DIM):
                missing_embs += 1
            meta = item.ai_metadata
            if not isinstance(meta, dict) or meta.get("embedding_version") != "v2_local_bge_clip":
                missing_embs += 1

        assert missing_embs == 0, f"{missing_embs} items have missing or invalid embeddings/metadata!"
        print(f"  PASS: All {post_lost + post_found} items possess valid 384-dimensional BGE embeddings and v2 metadata.")
        print("  PASS: Pre-commit integrity verification 100% complete.")

        # Commit or Rollback
        if not dry_run:
            db.commit()
            print("\n  >>> DATABASE TRANSACTION COMMITTED SUCCESSFULLY.")
        else:
            db.rollback()
            print("\n  >>> DRY RUN COMPLETE: TRANSACTION ROLLED BACK. ZERO DB WRITES.")

        print("=" * 75)
        print("MIGRATION EXECUTION SUMMARY:")
        print(f"  Lost Items:       {stats['lost_success']} / {stats['lost_total']} migrated ({stats['lost_failed']} failed)")
        print(f"  Found Items:      {stats['found_success']} / {stats['found_total']} migrated ({stats['found_failed']} failed)")
        print(f"  Photos Processed: {stats['images_encoded']}")
        print(f"  Legacy Preserved: {stats['legacy_preserved']} / {stats['lost_total'] + stats['found_total']}")
        print("=" * 75)
        return stats

    except Exception as exc:
        db.rollback()
        logger.error(f"Migration aborted and rolled back due to error: {exc}", exc_info=True)
        raise
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Perform in-memory dry run without database commit")
    args = parser.parse_args()
    run_migration(dry_run=args.dry_run)
