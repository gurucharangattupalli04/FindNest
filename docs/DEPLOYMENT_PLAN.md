# 🚀 FindNest — Production Deployment Plan & Hosting Architecture

**Document Version:** 1.0.0  
**Target Application:** FindNest (Smart AI-Powered Lost & Found Platform)  
**Evaluated ML Workload:** Florence-2 Vision-Language Model, Faster R-CNN Object Detector, BAAI/bge-small-en-v1.5 (384d Text Embeddings), OpenAI CLIP-ViT-B/32 (512d Cross-Modal Embeddings)  
**Readiness Decision:** **READY FOR STAGING** | **READY FOR PRODUCTION, subject to the explicitly documented owner approvals and operational requirements**

---

## 1. Executive Summary & Hardware Resource Constraints

FindNest combines a high-performance React (Vite) frontend with a FastAPI backend running four local deep-learning models without external paid embedding APIs:
1. **Florence-2 Vision-Language Model** (`microsoft/Florence-2-base` fine-tuned, 463 MB weights on disk).
2. **Faster R-CNN ResNet-50 Object Localization Model** (PyTorch TorchVision).
3. **BAAI/bge-small-en-v1.5** (384-dimensional dense semantic text embeddings).
4. **OpenAI CLIP ViT-B/32** (512-dimensional joint visual and cross-modal embedding space).

### ⚠️ Critical Hosting Insight: Free Tier 512MB RAM Incompatibility
* **Empirical Measurement:** Under normal startup and inference, the backend process consumes **~1.76 GB to 2.1 GB of RAM** with cold-start latency of **~5.03 seconds** on CPU.
* **Failure Risk:** Deploying FindNest's backend to standard 512MB free tiers (such as Render Free Web Service or Vercel Serverless Functions with 1024MB timeout caps) will trigger an immediate **Out-Of-Memory (OOM) SIGKILL (Exit Code 137)** during model weight loading.
* **Architectural Mandate:** The backend **requires a dedicated hosting environment provisioned with at least 4 GB of RAM** (or a decoupled microservice architecture).

---

## 2. Hosting Architecture Comparison

| Architecture Pattern | Frontend Hosting | Backend Hosting | Database & Storage | RAM / Cold-Start | Estimated Monthly Cost | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Option A: Containerized Cloud VM (Recommended)** | Vercel / Netlify / Cloudflare Pages | **Render Standard** (4 GB RAM, 2 vCPU) or **Railway Pro** | Managed PostgreSQL (Supabase / Neon) + Firebase Storage | 4 GB Dedicated RAM<br>No cold-start OOM risk | ~$20 - $25 / month | ⭐ **Best Cloud Balance:** Zero devops overhead, reliable RAM, persistent storage |
| **Option B: Google Cloud Run (Serverless Container)** | Firebase Hosting / Vercel | **Google Cloud Run** (4 GB RAM, 2 vCPU, `min-instances=1`) | Cloud SQL (PostgreSQL) or Supabase + GCS Bucket | 4 GB Allocated<br>Fast scale-to-zero or 1 warm | ~$15 - $30 / month | ⭐ **Enterprise Scalability:** Built-in auto-scaling, pay-per-request |
| **Option C: Dedicated Self-Hosted + Cloudflare Named Tunnel** | Cloudflare Pages or Local Origin | **Dedicated Hardware** (Mini-PC / Workstation with 8-16 GB RAM) | Local SQLite (WAL mode) + Local Uploads / Firebase | 8-16 GB Hardware RAM<br>Fast local GPU/CPU | **$0 / month** (Free permanent tunnel) | ⭐ **Best Zero-Cost Solution:** Fully accommodates all models without paid cloud fees |
| **Option D: Free Tier Render 512MB** | Vercel | Render Free Tier (512MB) | Supabase Free | 512 MB (FATAL) | $0 | ❌ **UNVIABLE:** Instant OOM crash on model boot |

---

## 3. Recommended Production Architecture (Option A / Option C)

### Component Topology
```
[ User Browser / Mobile Client ]
              │
              ▼ HTTPS (Custom Domain / Cloudflare SSL)
  ┌───────────────────────────────┐
  │   Frontend: Vercel / Pages    │
  │   - React 19 + Vite 8 SPA     │
  │   - Static Asset CDN Cache    │
  └──────────────┬────────────────┘
                 │ API Requests (/api/v1/*)
                 ▼
  ┌─────────────────────────────────────────────────────────┐
  │   Backend: FastAPI on Container / Dedicated Host        │
  │   - 4 GB RAM minimum                                    │
  │   - Python 3.11 - 3.14 + Uvicorn Workers                │
  │   - Models in HuggingFace cache + local safetensors     │
  │   - Argon2id Password Hashing + PyJWT HS256             │
  └──────────────┬──────────────────────────┬───────────────┘
                 │                          │
                 ▼                          ▼
  ┌─────────────────────────┐   ┌─────────────────────────┐
  │ Database: PostgreSQL    │   │ Storage: Firebase / S3  │
  │ - Supabase / Neon / RDS │   │ - 5MB per-file limit    │
  │ - Auto connection pool  │   │ - Magic byte validation │
  │ - Session pooler port   │   │ - Public CDN signed URLs│
  └─────────────────────────┘   └─────────────────────────┘
```

---

## 4. Required Production Environment Variables

Configure these variables securely in your cloud provider's dashboard (e.g. Render Environment Settings or Railway Variables). **Never commit production credentials to Git.**

```env
# =================================================================
# FindNest Production Environment Variables (Sanitized Template)
# =================================================================

# Server & Project Meta
PROJECT_NAME="FindNest API"
VERSION="1.0.0"
API_V1_STR="/api/v1"
PORT=8000
HOST="0.0.0.0"

# CORS: Set to your exact production frontend domain(s)
CORS_ORIGINS=["https://findnest.yourdomain.com", "https://findnest.vercel.app"]

# Database Connection URI (PostgreSQL with SSL mode required)
# Format: postgresql://<user>:<password>@<host>:<port>/<dbname>?sslmode=require
DATABASE_URL="postgresql://postgres.[REF]:[DB_PASSWORD]@aws-0-[REGION].pooler.supabase.com:5432/postgres?sslmode=require"

# Database Connection Pool Settings
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
DB_POOL_TIMEOUT=30
DB_POOL_RECYCLE=1800

# Authentication & Security
# Generate using: openssl rand -hex 32
JWT_SECRET_KEY="[GENERATE_A_CRYPTOGRAPHICALLY_SECURE_64_CHAR_HEX_KEY]"
JWT_ALGORITHM="HS256"
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# Local AI Embedding & Vision Models (Pre-installed in Docker / Host)
TEXT_EMBEDDING_MODEL="BAAI/bge-small-en-v1.5"
IMAGE_EMBEDDING_MODEL="openai/clip-vit-base-patch32"
TEXT_EMBEDDING_DIMENSIONS=384
IMAGE_EMBEDDING_DIMENSIONS=512
EMBEDDING_DEVICE="cpu"

# Image Uploads & Cloud Storage
MAX_UPLOAD_SIZE_MB=5
FIREBASE_STORAGE_BUCKET="[YOUR_FIREBASE_PROJECT_ID].appspot.com"
FIREBASE_CREDENTIALS_PATH="/etc/secrets/firebase-service-account.json"

# Notifications & Transactional Email
EMAIL_ENABLED=true
EMAIL_PROVIDER="resend" # or "smtp" / "console"
EMAIL_FROM="FindNest Alerts <notifications@findnest.yourdomain.com>"
RESEND_API_KEY="re_[YOUR_RESEND_API_KEY]"
FRONTEND_URL="https://findnest.yourdomain.com"
NOTIFICATION_MATCH_THRESHOLD=75.0
```

---

## 5. Build, Packaging, and Startup Commands

### Frontend Build
```bash
# Clean install dependencies
npm ci

# Run linting check
npm run lint

# Production build (outputs to dist/)
npm run build
```

### Backend Production Dockerfile (`backend/Dockerfile`)
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies (build-essential, git, libgl1 for OpenCV/PIL)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgl1 \
    libglib2.0-0 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download BGE and CLIP models into container layer
RUN python -c "from transformers import AutoTokenizer, AutoModel; \
    AutoTokenizer.from_pretrained('BAAI/bge-small-en-v1.5'); \
    AutoModel.from_pretrained('BAAI/bge-small-en-v1.5'); \
    from transformers import CLIPProcessor, CLIPModel; \
    CLIPProcessor.from_pretrained('openai/clip-vit-base-patch32'); \
    CLIPModel.from_pretrained('openai/clip-vit-base-patch32')"

# Copy application source code and models
COPY . .

# Run with Gunicorn/Uvicorn worker (single worker to prevent model memory duplication)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
```

---

## 6. Migration and Database Persistence Strategy

1. **Auto-DDL Initialization:**
   `app/db/init_db.py` automatically initializes all required tables (`users`, `lost_items`, `found_items`, `notifications`) during startup using SQLAlchemy ORM `Base.metadata.create_all(bind=engine)`.
2. **Schema Migration via Alembic:**
   For incremental production migrations without data loss, initialize Alembic:
   ```bash
   alembic revision --autogenerate -m "production_baseline"
   alembic upgrade head
   ```
3. **Database Backup Strategy:**
   * **Scheduled Automated Backups:** Enable daily logical backups on PostgreSQL (Supabase / RDS automatically captures 7-day PITR).
   * **Pre-Migration Verification Backup:** Execute `backend/create_verified_backup.py` before applying any manual schema patches.

---

## 7. Permanent Cloudflare Named Tunnel Setup (Alternative to Paid Cloud VM)

If choosing **Option C** to utilize local CPU/GPU hardware with zero cloud hosting bills:
1. **Authenticate Cloudflare CLI:**
   ```bash
   cloudflared login
   ```
2. **Create Permanent Named Tunnel:**
   ```bash
   cloudflared tunnel create findnest-production-tunnel
   ```
3. **Configure DNS Route:**
   ```bash
   cloudflared tunnel route dns findnest-production-tunnel findnest.yourdomain.com
   ```
4. **Create Configuration (`~/.cloudflared/config.yml`):**
   ```yaml
   tunnel: [TUNNEL_UUID]
   credentials-file: C:\Users\garar\.cloudflared\[TUNNEL_UUID].json

   ingress:
     - hostname: findnest.yourdomain.com
       path: /api/*
       service: http://127.0.0.1:8000
     - hostname: findnest.yourdomain.com
       path: /static/*
       service: http://127.0.0.1:8000
     - hostname: findnest.yourdomain.com
       service: http://127.0.0.1:5173
     - service: http_status:404
   ```
5. **Install as a Windows Service:**
   ```bash
   cloudflared service install
   ```

---

## 8. Health Checks, Monitoring, and Rollback Procedures

### Health Check Endpoint
* **Endpoint:** `GET /api/health`
* **Response:**
  ```json
  {
    "status": "healthy",
    "app_name": "FindNest API",
    "version": "1.0.0",
    "timestamp": "2026-10-26T10:34:46Z",
    "database": "connected"
  }
  ```
* **Liveness Probe:** Configure orchestrator (Render/Cloud Run/Docker) to probe `GET /api/health` every 30 seconds with an initial delay of 15 seconds.

### Rollback Procedure
1. **Frontend:** In Vercel or Cloudflare Pages dashboard, click **"Instant Rollback"** to the previous deployment SHA in 1 click (< 5 seconds).
2. **Backend:** Revert Git branch or select previous healthy Docker container tag in container registry.
3. **Database:** Restore snapshot from automated PITR backup if a destructive data issue occurs.

---

## 9. Post-Deployment Smoke Test Protocol

Immediately after deploying to staging or production, execute this 5-step smoke test:
1. `GET /api/health` -> verify `"status": "healthy"` and `"database": "connected"`.
2. `POST /api/v1/auth/register` + `POST /api/v1/auth/login` -> verify JWT issuance.
3. `POST /api/v1/lost-items` -> verify item creation with 384d BGE embedding generation.
4. `GET /api/v1/lost-items/{id}/matches` -> verify 5-factor hybrid scoring returns candidates without raw vector leakage.
5. `GET /browse` -> verify frontend successfully displays newly submitted cards.

---

## 10. Operational Sign-Off & Approvals Checklist

Prior to launching in public production, the following owner sign-offs are required:
- [ ] **Owner Approval 1:** Confirmation of hosting tier and monthly budget (Option A Cloud VM ~$25/mo vs. Option C Self-Hosted $0/mo).
- [ ] **Owner Approval 2:** Generation and provisioning of production secrets (`JWT_SECRET_KEY`, Firebase Service Account).
- [ ] **Owner Approval 3:** Domain name ownership and DNS delegation (`findnest.org` or similar).
- [ ] **Owner Approval 4:** Confirmation that no further uncommitted changes exist in the workspace.
