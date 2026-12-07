"""Stage and deploy SmartPlot AI unified backend + V2 ML models to Hugging Face Spaces."""
import os
import shutil
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

REPO_ID = "mueed112/smartplot-ai"
PROJECT_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_ARTIFACTS = [
    "preprocessor_v2.joblib",
    "rf_door_v2.joblib",
    "rf_adj_v2.joblib",
    "v2_thresholds.json",
    "v2_evaluation_metrics.json",
    "feature_schema.json",
]

SPACE_README = """---
title: Smartplot Ai
emoji: 📊
colorFrom: indigo
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: other
short_description: SmartPlot AI architectural floor plan generation backend
---

# SmartPlot AI — Production Architectural Spatial Planning Backend

Unified production backend combining:
- **Node.js Express Gateway** (public on port `7860`): CORS, Helmet security headers, request validation, rate limiting, and reverse proxy.
- **Python FastAPI AI Microservice** (internal on `127.0.0.1:8000`): Pre-warmed Random Forest V2 relationship models, Google OR-Tools CP-SAT constraint solver, multi-floor G+1 vertical staircase alignment, interactive plan editor, and 2D vector SVG renderer.

## Endpoints
- `GET /` — Service status overview
- `GET /health` — Gateway & upstream FastAPI readiness probe
- `POST /api/v1/plans/generate` — Synchronous single/multi-floor Plan A & Plan B generation
- `POST /api/v1/plans/generate-async` & `GET /api/v1/plans/status/:jobId` — Asynchronous job endpoints
- `POST /api/v1/plans/validate-edit` & `POST /api/v1/plans/apply-edit` — Interactive plan editing validation & SVG regeneration
"""


def _write_lf(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")
    dst.write_bytes(text.encode("utf-8"))


def build_staging_dir(stage_dir: Path) -> None:
    # 1. README.md, Dockerfile, .dockerignore, scripts/entrypoint.sh
    (stage_dir / "README.md").write_bytes(SPACE_README.encode("utf-8"))
    _write_lf(PROJECT_ROOT / "Dockerfile", stage_dir / "Dockerfile")
    _write_lf(PROJECT_ROOT / ".dockerignore", stage_dir / ".dockerignore")
    _write_lf(PROJECT_ROOT / "scripts" / "entrypoint.sh", stage_dir / "scripts" / "entrypoint.sh")

    # 2. backend/requirements.txt + backend/app/**/*.py
    _write_lf(PROJECT_ROOT / "backend" / "requirements.txt", stage_dir / "backend" / "requirements.txt")
    src_backend_app = PROJECT_ROOT / "backend" / "app"
    for py_file in src_backend_app.rglob("*.py"):
        rel = py_file.relative_to(PROJECT_ROOT)
        _write_lf(py_file, stage_dir / rel)

    # 3. Verify and copy required V2 ML model artifacts only
    src_art_dir = src_backend_app / "ml" / "artifacts"
    dst_art_dir = stage_dir / "backend" / "app" / "ml" / "artifacts"
    dst_art_dir.mkdir(parents=True, exist_ok=True)

    for fname in REQUIRED_ARTIFACTS:
        src = src_art_dir / fname
        if not src.exists():
            raise FileNotFoundError(f"Missing required ML artifact: {src}")
        size = src.stat().st_size
        head = src.read_bytes()[:64]
        if b"version https://git-lfs.github.com" in head:
            raise RuntimeError(f"Artifact {fname} is an unresolved Git LFS pointer!")
        if fname.endswith(".joblib") and size < 1024:
            raise RuntimeError(f"Joblib artifact {fname} unexpectedly small ({size} bytes)!")
        shutil.copy2(src, dst_art_dir / fname)
        print(f"  Staged artifact: {fname} ({size:,} bytes)")

    # 4. node-gateway (exclude node_modules and .env)
    src_gw = PROJECT_ROOT / "node-gateway"
    dst_gw = stage_dir / "node-gateway"
    dst_gw.mkdir(parents=True, exist_ok=True)
    for fname in ("package.json", "package-lock.json"):
        _write_lf(src_gw / fname, dst_gw / fname)

    for js_file in (src_gw / "src").rglob("*.js"):
        rel = js_file.relative_to(PROJECT_ROOT)
        _write_lf(js_file, stage_dir / rel)


def main() -> None:
    api = HfApi()
    user = api.whoami()
    print(f"Authenticated on Hugging Face as: {user.get('name')} ({user.get('type')})")

    with tempfile.TemporaryDirectory(prefix="smartplot_hf_stage_") as tmp:
        stage_dir = Path(tmp)
        print(f"Staging clean backend deployment into: {stage_dir}")
        build_staging_dir(stage_dir)

        files = [p for p in stage_dir.rglob("*") if p.is_file()]
        total_bytes = sum(p.stat().st_size for p in files)
        print(f"Total staged files: {len(files)} ({total_bytes / (1024 * 1024):.2f} MB)")

        print(f"Uploading to Hugging Face Space '{REPO_ID}'...")
        commit_info = api.upload_folder(
            folder_path=str(stage_dir),
            repo_id=REPO_ID,
            repo_type="space",
            commit_message="deploy: SmartPlot AI unified Docker backend (Node Gateway + FastAPI + RF V2 models)",
            delete_patterns=["index.html", "style.css"],
        )
        print(f"Upload complete! Commit URL: {commit_info.commit_url}")

    print("Verifying uploaded artifacts on Space...")
    tree = api.list_repo_tree(
        repo_id=REPO_ID,
        repo_type="space",
        path_in_repo="backend/app/ml/artifacts",
    )
    for item in tree:
        print(f"  Remote: {item.path} | size={getattr(item, 'size', 'N/A')}")


if __name__ == "__main__":
    main()
