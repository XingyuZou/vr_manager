# CLAUDE.md

VR Manager — local SBS LR 180° VR video asset manager with face recognition.

- **Backend**: Python Flask + SQLAlchemy + SQLite (`backend/`)
- **Frontend**: Vue 3 + Vue Router 4 + Vite 5 + Three.js (`frontend/`)
- **ML**: ONNX Runtime DirectML (GPU): YuNet detection + ArcFace 512-dim embedding + HDBSCAN clustering
- **Python venv**: `D:\trae_code\envs\vr_manager\`
- **Git**: 提交信息使用中文，根据 `git diff --stat` 和实际改动内容生成 comment

## Run commands

```bash
# Backend
source d:/trae_code/envs/vr_manager/Scripts/activate
cd backend && python app.py          # http://0.0.0.0:5000

# Frontend dev/build
cd frontend && npm run dev           # Vite dev server
cd frontend && npm run build         # → ../backend/static/
```

## Architecture

### Preview generation pipeline

Two paths, selected per-video based on `face_scan.enabled` config:

**Uniform fast path** (face disabled): MP4 stss box direct read → pick 10 keyframe timestamps → no ML inference → parallel ffmpeg seek → `equirect_to_rectilinear()` render at 1920×1080/90° FOV.

**Face detection path** (face enabled): Sample 30 frames → full-res decode → YuNet on 180° equirect hemisphere → FOV=45° rectilinear face projection → ArcFace 512-dim embedding → HDBSCAN clustering with same-frame must-not-link constraint. No face preview images rendered (detect + cluster only). Uniform previews rendered as normal.

Key design: `face_closeup` quota removed. `face_scan.enabled` boolean toggle in Settings. Face plugin loads/unloads on config change (hot-reload via `config.py`).

### Actor system

- **FolderActor**: actors linked to folders (one movie = one folder), not individual videos
- **ActorReference**: multiple stored embeddings per confirmed actor for multi-shot matching
- **Matching**: confirmed actors match via ActorReference (>0.8 cosine) → DBSCAN candidates (>0.75) → unmatched faces go to HDBSCAN for new actor discovery
- **Naming**: user renames "演员A" → confirmed → centroid saved as first ActorReference. Future matches auto-linked
- **Avatars**: best-confidence face crop from HDBSCAN cluster, stored in `avatars/` (gitignored)

### Scan queue

Single `queue.Queue` + daemon thread (`_scan_worker`). Endpoints:
- `POST /api/folders/<id>/scan` — single folder
- `POST /api/folders/scan` — by name
- `POST /api/folders/scan-all` — all folders
- `GET /api/scan/status` / `POST /api/scan/cancel`

Phase display on Tasks page: `uniform → face → clustering`. Cancel triggers `ScanCancelled` exception → `finally` cleanup (session rollback, executor shutdown, embedding clear).

Already-processed videos skip uniform re-render. Rename detection via duration+file_size match preserves previews and actor tags.

### Plugin system

`backend/plugins/<name>/plugin.py` inheriting `PreviewPlugin`. Auto-discovered. Loaded if name in `preview.quotas` (except `"uniform"` always loaded). Also loaded if `face_scan.enabled` and name is `"face_closeup"`.

### Config system

- `config.example.yaml` — git tracked (template)
- `config.yaml` — gitignored, auto-copied from example on first run
- `GET/PUT /api/config` → Settings page; `update_config()` deep-merges and hot-reloads Engine

## Frontend features

- **Preview editor**: Three.js sphere + PerspectiveCamera for real-time GPU rectilinear projection. Mouse drag/scroll/keyboard adjust yaw/pitch/FOV, backend re-renders on save
- **Search + Sort**: real-time folder name filter + name/date sorting (persisted in sessionStorage)
- **番号 extraction**: regex from folder names (`DSVR-1702-A` → `DSVR-1702`), displayed on cards
- **Disk usage**: header bar shows `shutil.disk_usage` of video_root with progress bar
- **Folder cleanup**: dropdown menu per folder (clear previews / clear actors), deletes orphan actors + avatar files

## VR-specific

- SBS LR 180: `split_lr180(img)` → left eye 180° equirect hemisphere (1:1 aspect, e.g. 4096×4096)
- Coordinate system: yaw 0°=left, 90°=center, 180°=right; pitch 0°=top, 90°=horizontal, 180°=bottom
- `equirect_to_rectilinear()`: `cv2.remap` with cached mapping tables. FOV is horizontal field of view

## Non-obvious gotchas

- **Three.js vs backend FOV**: backend uses horizontal FOV, `THREE.PerspectiveCamera` uses vertical FOV. Must convert via `hFovToVFov()` in Lightbox.vue
- **Face crop projection**: faces extracted from equirect must go through `equirect_to_rectilinear(FOV=45°)` before ArcFace — raw equirect crops are distorted at edges and kill embedding quality
- **Config not auto-loaded on face_scan toggle**: `config.py` hot-reloads Engine plugins when `face_scan` key changes
- **Orphan cleanup at startup**: actors with NEITHER VideoActor NOR FolderActor are deleted
- **`subprocess.run(text=True)` must specify `encoding="utf-8"`** on Windows to avoid GBK decode errors on non-ASCII paths
- **`cv2.imwrite` doesn't support Unicode paths on Windows** — use `cv2.imencode` + Python `open()` instead
- **Three.js `SphereGeometry` parameters**: 6th param is `phiLength` (vertical), 8th is `thetaLength` (horizontal). Half-sphere needs `thetaLength=PI` and `rotation.y=PI` to face the default camera
