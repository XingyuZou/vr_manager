# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

VR Manager — a local video asset manager for SBS LR 180 (Side-by-Side Left-Right 180°) equirectangular video. It scans video folders, extracts preview thumbnails using plugin-based analysis, identifies actors via face recognition, and provides a Vue 3 web UI for browsing.

- **Backend**: Python Flask + SQLAlchemy + SQLite (`backend/`)
- **Frontend**: Vue 3 + Vue Router 4 + Vite 5 (`frontend/`)
- **ML**: ONNX Runtime DirectML (GPU), YuNet face detection + ArcFace face recognition
- **Database**: SQLite at `backend/vr_manager.db`, auto-created on first run
- **Git**: 提交信息使用中文，根据 `git diff --stat` 和实际改动内容生成 comment，不要用预设的笼统描述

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

**Uniform fast path** (current default, face plugin disabled):
1. `get_keyframe_timestamps()` reads MP4 stss box directly → keyframe time list (~50ms, no ffprobe/decoding)
2. `pick_evenly()` selects 10 evenly-spaced timestamps, skips t < 0.5s (encoder init black frames)
3. `FrameCandidate` objects created directly — **no frame extraction, no ML inference**
4. `render_previews()` extracts full-res frames at selected timestamps via parallel ffmpeg GPU seek, then `equirect_to_rectilinear()` projects to 1920×1080 @ 90° FOV

**Face detection path** (disabled, `face_closeup` commented out in quotas):
1. Samples `total × face_density` frames (e.g. 30), decodes each at `detect_size`
2. Runs plugins on each frame → `FrameCandidate` lists with confidence + `face_embedding`
3. `select_best()` divides timeline into buckets, picks best per quota
4. Face plugin: YuNet detection → ArcFace embedding → DBSCAN clustering → actor assignment

### Scan queue

All scan requests go through a single `queue.Queue` consumed by a daemon worker thread (`_scan_worker` in `api/folders.py`). This prevents concurrent scan conflicts. Endpoints:
- `POST /api/folders/<id>/scan` — queue single folder by ID
- `POST /api/folders/scan` — queue single folder by name (for unscanned folders)
- `POST /api/folders/scan-all` — queue all folders
- `GET /api/scan/status` — returns `{active, current, queue[], history[]}`
- `POST /api/scan/cancel` — cancels current task and clears queue

`_run_scan()` pre-filters already-processed videos via DB query before calling `process_folder(video_paths=new_videos)`, avoiding redundant analysis.

### Plugin system

Plugins live in `backend/plugins/<name>/plugin.py`, each inheriting `PreviewPlugin` (`plugins/base.py`). Engine auto-discovers on init. Loaded only if `name` appears in `config.yaml` `preview.quotas` (except `"uniform"` which is always loaded).

**Face plugin** (`plugins/face/plugin.py`) — currently disabled due to accuracy issues. Models auto-downloaded from GitHub on first run: YuNet (detection, ~2.9MB) + ArcFace (embedding, ~166MB). Both gitignored. Without ArcFace, the fallback is raw pixel histograms which cannot distinguish faces.

### Config system

`backend/config.py` — shared config module. `get_config()` returns deep copy; `update_config()` deep-merges, writes `config.yaml`, syncs Engine singleton paths. API: `GET/PUT /api/config`. Settings page at `/settings` in web UI.

Key config sections:
- `paths` — `video_root`, `preview_dir` (web-configurable)
- `preview` — `total`, `quotas` (plugin type → count)
- `render` — `width: 1920`, `height: 1080` (output resolution)
- `view` — `fov: 90` (rectilinear projection FOV, lower = less edge distortion)

## Web UI routes

| 路由 | 页面 | 说明 |
|------|------|------|
| `/` | Home | 所有文件夹（含未扫描），生成预览/删除 |
| `/folder/:id` | Folder | 视频详情 + 预览图网格，默认展开 |
| `/tasks` | Tasks | 扫描队列进度，当前任务 + 排队 + 历史 |
| `/actors` | ActorList | 演员管理 |
| `/settings` | Settings | 路径 + 渲染参数配置 |

## Key design details

- **Coordinate system**: yaw 0°=left, 180°=right; pitch 0°=top, 180°=bottom; 90°/90° = straight ahead. `core/lr180.py` provides `pixel_to_angles()` / `angles_to_pixel()`.
- **Rectilinear projection**: `equirect_to_rectilinear()` with `cv2.remap` + cached mapping tables. FOV controls horizontal FOV; vertical derived from output aspect ratio. Wide FOV (100°+) causes corner stretching — current default 90°.
- **ArcFace model** is critical for face recognition. Without it, system falls back to raw pixel histograms (can't distinguish faces). Auto-downloaded, gitignored.
- **DBSCAN**: `eps=0.3, metric="cosine"` on L2-normalized embeddings. Actor representative = centroid of cluster embeddings.
- **DirectML GPU**: `DmlExecutionProvider`, not CUDA. `onnxruntime-directml` in requirements.txt.
- **Frontend hash routing** (`createWebHashHistory`) — no server URL rewriting needed.
- **DB**: SQLite WAL mode. Schema: Folder → Video → Preview → Actor (many-to-many via VideoActor). No migration framework — `startup_cleanup()` uses raw ALTER TABLE.
- **`.gitignore`** excludes: `__pycache__/`, `*.pyc`, `vr_manager.db`, `backend/static/`, `node_modules/`, `.vite/`, `previews/`, `*.onnx` (models), `.env*`, `Thumbs.db`

## VR-specific concepts

- Videos are SBS LR 180: full frame split into left/right eye hemispheres. `split_lr180(img)` → left hemisphere only.
- Each hemisphere is 180° equirectangular — 1:1 aspect ratio (e.g. 4096×4096 for 8K source).
- Thumbnails rendered via `equirect_to_rectilinear()`: rectilinear projection from equirect at given yaw/pitch/FOV.
