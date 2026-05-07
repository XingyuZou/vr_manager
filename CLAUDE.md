# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

VR Manager — a local video asset manager for VR/equirectangular video. It scans video folders, extracts preview thumbnails using plugin-based analysis (uniform sampling, face detection, motion detection), identifies actors via face recognition, and provides a Vue 3 web UI for browsing.

- **Backend**: Python Flask + SQLAlchemy + SQLite (`backend/`)
- **Frontend**: Vue 3 + Vue Router 4 + Vite 5 (`frontend/`)
- **ML**: ONNX Runtime DirectML (GPU), YuNet face detection + ArcFace face recognition
- **Database**: SQLite at `backend/vr_manager.db`, auto-created on first run

## Run commands

```bash
# Backend (from backend/)
python app.py                    # starts on http://0.0.0.0:5000

# Frontend dev (from frontend/)
npm run dev                      # Vite dev server
npm run build                    # builds to ../backend/static/
```

## Architecture

### Video → preview pipeline

1. **`api/folders.py`** receives scan requests → delegates to `Engine.process_folder()`
2. **`core/engine.py`** `Engine.process_video()` extracts keyframes via FFmpeg (`core/video.py`), downsamples to `detect_width × detect_height`, splits 180° equirect into left/right eye hemispheres (`core/lr180.py` `split_lr180`)
3. Each loaded **plugin** (`plugins/*/plugin.py`) scores each frame via `score_frame()`, returning `FrameCandidate` lists with confidence, yaw/pitch, and optional `face_embedding`
4. **`core/selector.py`** `select_best()` picks top candidates per plugin type based on quotas in `config.yaml`
5. Engine renders selected frames to equirect thumbnails via `equirect_to_rectilinear()`, saves to `preview_dir`
6. Face plugin clusters embeddings via DBSCAN → assigns actor labels → `_find_matching_actor()` links previews to actors with cosine similarity threshold 0.75

### Plugin system

Plugins live in `backend/plugins/<name>/plugin.py`, each a class inheriting `PreviewPlugin` (`plugins/base.py`). Engine auto-discovers plugin directories on init. A plugin is loaded only if its `name` appears in `config.yaml` `preview.quotas` (exception: `"uniform"` is always loaded).

Key plugin: **face** (`plugins/face/plugin.py`) — YuNet detection + ArcFace embedding. Models auto-download on first run from GitHub releases if missing.

### Config system

`backend/config.py` is the shared config module — all code reads config through `get_config()` (not directly from yaml). `update_config()` writes back to `config.yaml` and syncs the Engine singleton's `video_root`/`preview_dir` in real time. Config API at `GET/PUT /api/config`.

## Key design details

- **Coordinate system**: yaw 0°=left, 180°=right; pitch 0°=top, 180°=bottom; 90°/90° = straight ahead. Use `core/lr180.py` `pixel_to_angles()` / `angles_to_pixel()` for conversions.
- **ArcFace model** (`backend/plugins/face/models/arcface.onnx`, ~166 MB) is critical. Without it, face recognition falls back to raw pixel histograms (useless). Auto-downloaded from GitHub on first run. It is gitignored — do not commit it.
- **DBSCAN clustering** parameters matter: `eps=0.3, metric="cosine"` on L2-normalized ArcFace embeddings. Actor cluster representative is the centroid (mean) of all embeddings in the cluster.
- **DirectML GPU** — ONNX Runtime uses `DmlExecutionProvider` on Windows. `onnxruntime-directml` in requirements.txt, not the CUDA variant.
- **Frontend uses hash-based routing** (`createWebHashHistory`), so no server-side URL rewriting needed beyond the Flask catch-all that serves `index.html`.
- **Database schema** in `backend/models.py`: Folder → Video → Preview → Actor (many-to-many via VideoActor). No DB migrations framework — schema changes applied in `startup_cleanup()` via raw ALTER TABLE.

## VR-specific concepts

- Videos are assumed to be 180° equirectangular (left-right stereo). Each frame is split into left/right eye hemispheres before analysis.
- `split_lr180(img)` → `(left_hemi, right_hemi)` — plugins receive one hemisphere at a time.
- Thumbnails are rendered via `equirect_to_rectilinear()` which projects a rectilinear view from the equirect image at a given yaw/pitch/FOV.
