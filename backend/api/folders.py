"""电影文件夹 API。"""

from flask import Blueprint, jsonify, request
from db import get_session
from models import Folder, Video, Preview, Actor, FolderActor
from core.engine import Engine, ScanCancelled
from sqlalchemy import func
import os
import json
import sqlite3
import shutil
import queue
import threading
import time
import re

# 番号提取正则：去标签后匹配 [数字]字母前缀-数字
_VIDEO_CODE_RE = re.compile(r'(\d*[a-z]{2,6})[\s-]*(\d{2,5})', re.IGNORECASE)

# 视频类型自动检测：分辨率宽高比 ≈2:1 视为 LR180（SBS 左右并排），否则 2D
_VR_RATIO_MIN = 1.8
_VR_RATIO_MAX = 2.2

# ---- 多级文件夹支持：路径工具 ----

_VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".m4v"}
# NAS 上常见的系统/隐藏目录，遍历时跳过
_IGNORED_NAMES = {"@eaDir", "#recycle", "$RECYCLE.BIN",
                  "System Volume Information", ".stfolder", ".stversions",
                  ".git", ".DS_Store", "Thumbs.db"}
_MAX_WALK_DIRS = 20000   # 单次遍历的最大目录数（防止超大库拖垮接口）
_MAX_WALK_DEPTH = 12


def _is_ignored(name: str) -> bool:
    return name.startswith(".") or name in _IGNORED_NAMES


# Windows MAX_PATH 默认 260，预览目录为 previews/<rel>/<视频名>/<文件名>。
# WinError 206 只在"路径总长超 260"时发生，因此按剩余可用长度动态截断，
# 而不是按名字固定长度一刀切（那样会把根本没超长的正常名字也截断掉）。
_WIN_MAX_PATH = 260
_PREVIEW_FILE_MAX = 40   # 预览文件名（如 uniform_00_t123s.jpg）最大预留
_PREVIEW_SAFE_MARGIN = 8  # 再留一点余量


def _preview_component(filename: str, prefix_len: int = 0) -> str:
    """生成视频在预览目录下的一级目录名。

    prefix_len = len(os.path.join(preview_dir, rel))，即不含本目录名的前缀长度。
    若 前缀+本目录名 的总长（含分隔符与文件名预留）会超过 Windows 260 上限，
    则把本目录名截断到可用预算，并追加 6 位短哈希保证唯一；否则保持原名。

    同一 (filename, prefix_len) 恒定输出，保证扫描/清理/重命名/启动清理各处一致。
    """
    stem = os.path.splitext(filename)[0]
    budget = _WIN_MAX_PATH - prefix_len - 1 - _PREVIEW_FILE_MAX - _PREVIEW_SAFE_MARGIN
    if budget <= 0 or len(stem) <= budget:
        return stem
    import hashlib
    digest = hashlib.md5(stem.encode("utf-8")).hexdigest()[:6]
    keep = max(budget - len(digest) - 1, 8)   # 8 字符下限，避免出现空名
    return f"{stem[:keep]}_{digest}"


def _norm_rel(rel: str) -> str:
    """把用户传入的相对路径规范化（''=根目录），非法路径抛 ValueError。"""
    rel = (rel or "").strip().replace("/", os.sep).replace("\\", os.sep)
    rel = os.path.normpath(rel)
    if rel == ".":
        return ""
    if rel.startswith("..") or os.path.isabs(rel):
        raise ValueError("invalid path")
    return rel


def _to_posix(rel: str) -> str:
    """相对路径转前端使用的正斜杠形式。"""
    return rel.replace(os.sep, "/") if rel else ""


def _rel_of_folder(folder) -> str:
    """Folder 记录相对 video_root 的路径（用于预览图目录等）。"""
    try:
        return os.path.relpath(folder.path, _engine.video_root)
    except ValueError:
        return folder.name


def _collect_dir_info(root_abs: str, root_rel: str) -> dict:
    """递归遍历 root 子树，返回 {rel: {"videos": bool, "dirs": [子目录rel]}}。

    只读目录名/文件名，不读视频内容；跳过系统与隐藏目录；带深度与数量上限。
    """
    info = {}
    stack = [(root_abs, root_rel, 0)]
    while stack and len(info) < _MAX_WALK_DIRS:
        abs_dir, rel_dir, depth = stack.pop()
        if depth > _MAX_WALK_DEPTH:
            continue
        has_videos = False
        child_dirs = []
        try:
            entries = list(os.scandir(abs_dir))
        except OSError:
            continue
        for e in entries:
            if _is_ignored(e.name):
                continue
            try:
                if e.is_dir():
                    child_rel = e.name if not rel_dir else rel_dir + os.sep + e.name
                    child_dirs.append(child_rel)
                elif os.path.splitext(e.name)[1].lower() in _VIDEO_EXTS:
                    has_videos = True
            except OSError:
                pass
        info[rel_dir] = {"videos": has_videos, "dirs": child_dirs}
        stack.extend(
            (os.path.join(abs_dir, os.path.basename(c)), c, depth + 1)
            for c in reversed(child_dirs)
        )
    return info


def _breadcrumbs(rel: str) -> list:
    root_name = os.path.basename(os.path.normpath(_engine.video_root)) or _engine.video_root
    crumbs = [{"name": root_name, "path": ""}]
    if rel:
        acc = []
        for p in rel.split(os.sep):
            acc.append(p)
            crumbs.append({"name": p, "path": _to_posix(os.sep.join(acc))})
    return crumbs

def _detect_video_type(video_paths: list[str]) -> str | None:
    """按分辨率宽高比多数投票检测视频类型：'lr180' / '2d' / None（无有效分辨率）。"""
    from core.video import get_video_info
    votes = {"lr180": 0, "2d": 0}
    for vp in video_paths:
        info = get_video_info(vp)
        w, h = info.get("width", 0), info.get("height", 0)
        if w <= 0 or h <= 0:
            continue
        ratio = w / h
        key = "lr180" if _VR_RATIO_MIN <= ratio <= _VR_RATIO_MAX else "2d"
        votes[key] += 1
    if votes["lr180"] == 0 and votes["2d"] == 0:
        return None
    return "lr180" if votes["lr180"] >= votes["2d"] else "2d"

def extract_video_code(name: str) -> str | None:
    """从文件夹名或文件名中提取番号。如 'DSVR-1702-A' → 'DSVR-1702'。"""
    name = os.path.splitext(name)[0]  # 去扩展名
    name = name.split('@')[-1]         # 去 site@ 或 中文@
    name = re.sub(r'^\[.*?\]', '', name)  # 去 [tags]
    name = name.strip()
    m = _VIDEO_CODE_RE.search(name)
    if not m:
        return None
    prefix = m.group(1).upper()
    number = m.group(2)  # 保留原始格式（含前导零）
    return f"{prefix}-{number}"

folders_bp = Blueprint("folders", __name__)
_engine = Engine()

# 注册阶段回调：同步 phase 到 scan state 供前端轮询
def _on_phase(phase: str, progress: str):
    if _state["active"] and _state["current"]:
        _state["current"]["phase"] = phase
        if progress:
            _state["current"]["progress"] = progress

_engine.set_phase_callback(_on_phase)

# 扫描队列 + 统一状态
_scan_queue = queue.Queue()
_state = {
    "active": False,
    "current": None,    # {"type":..., "name":..., "progress":..., "phase": "uniform"}
    "queue": [],
    "history": [],      # 最近 20 条 [{"name":..., "status":"done"/"error", "time":...}]
}
_cancel_flag = False


def _scan_worker():
    """单线程消费扫描队列。"""
    global _cancel_flag, _state
    while True:
        try:
            task = _scan_queue.get(timeout=5)
        except queue.Empty:
            continue
        except Exception:
            break
        _cancel_flag = False
        _engine.set_cancel_check(lambda: _cancel_flag)
        _state["queue"] = [t for t in _state["queue"] if t["_id"] != task["_id"]]
        _state["active"] = True
        _state["current"] = task

        session = get_session()
        try:
            if task["type"] == "all":
                _do_scan_all(session)
            elif task["type"] == "fetch_meta":
                _do_fetch_all_metadata(session)
            elif task["type"] in ("folder", "folder_name", "folder_path"):
                folder = _resolve_folder(session, task)
                if folder:
                    _run_scan(folder, session)
                session.commit()
            task["status"] = "done" if not _cancel_flag else "cancelled"
        except ScanCancelled:
            # 用户主动取消：标为 cancelled 而不是 error，且不打错误 traceback。
            task["status"] = "cancelled"
            task["error"] = None
            session.rollback()
            log.info(f"[Scan] Cancelled: {task.get('name', task.get('type', ''))}")
        except Exception as e:
            task["status"] = "error"
            task["error"] = str(e)
            session.rollback()
            log.error(f"[Scan] Task failed: {task.get('name', task.get('type', ''))} "
                      f"(type={task.get('type')}, path={task.get('path')})")
            log.error(f"[Scan] {e.__class__.__name__}: {e}", exc_info=True)
        finally:
            session.close()

        _state["active"] = False
        _state["current"] = None
        _state["queue"] = [t for t in _state["queue"] if t["_id"] != task["_id"]]
        _state["history"].insert(0, {
            "name": task.get("name", task.get("type", "")),
            "status": task.get("status", "done"),
            "error": task.get("error"),
            "time": time.strftime("%H:%M:%S"),
        })
        if len(_state["history"]) > 20:
            _state["history"].pop()


def _resolve_folder(session, task):
    """查找或创建 Folder 记录（按绝对路径，支持多级目录）。"""
    if task["type"] == "folder":
        return session.query(Folder).get(task["folder_id"])
    rel = _norm_rel(task.get("path") or task.get("name") or "")
    if not rel:
        return None
    folder_path = os.path.normpath(os.path.join(_engine.video_root, rel))
    if not os.path.isdir(folder_path):
        return None
    folder = session.query(Folder).filter(Folder.path == folder_path).first()
    if folder is None:
        name = os.path.basename(rel)
        code = extract_video_code(name)
        folder = Folder(path=folder_path, name=name, video_code=code)
        session.add(folder)
        session.flush()
    return folder


def _do_scan_all(session):
    """扫描全部：递归遍历 video_root 下所有直接含视频的目录。"""
    video_root = _engine.video_root
    if not os.path.isdir(video_root):
        return
    info = _collect_dir_info(video_root, "")
    targets = sorted(r for r, c in info.items() if r and c["videos"])
    total = len(targets)
    for i, rel in enumerate(targets):
        if _cancel_flag:
            break
        # 当前正在扫描的文件夹（name 带位置序号，供前端显示），
        # 并把剩余待扫描文件夹填充进 queue，让前端像单个扫描一样看到队列。
        _state["current"] = {
            "type": "all",
            "name": f"[{i + 1}/{total}] {os.path.basename(rel)}",
            "path": rel,
            "progress": f"{i + 1}/{total}",
            "phase": "uniform",
        }
        _state["queue"] = [
            {"_id": uuid.uuid4().hex[:8], "type": "folder_path",
             "name": os.path.basename(t), "path": t}
            for t in targets[i + 1:]
        ]
        folder = _resolve_folder(session, {"type": "folder_path", "path": rel})
        if folder:
            _run_scan(folder, session)
            session.commit()


@folders_bp.route("/scan/cancel", methods=["POST"])
def cancel_scan():
    global _cancel_flag
    _cancel_flag = True
    _state["queue"] = []
    return jsonify({"ok": True, "message": "Cancelling..."})


@folders_bp.route("/scan/status", methods=["GET"])
def scan_status():
    # 过滤不可序列化的字段
    safe = {
        "active": _state["active"],
        "current": {k: v for k, v in (_state["current"] or {}).items()
                    if k not in ("progress_cb",)} if _state["current"] else None,
        "queue": [{k: v for k, v in t.items() if k not in ("progress_cb",)}
                   for t in _state["queue"]],
        "history": _state["history"],
    }
    return jsonify(safe)


@folders_bp.route("/folders", methods=["GET"])
def list_folders():
    """获取目录浏览数据：面包屑 + 当前目录下的子目录与电影文件夹。

    ?dir=<相对路径>（''=根目录）。子目录（不含视频）→ kind=dir，
    直接含视频的目录 → kind=movie（电影海报卡）。
    """
    rel = ""
    dir_param = request.args.get("dir", "")
    if dir_param:
        try:
            rel = _norm_rel(dir_param)
        except ValueError:
            return jsonify({"error": "Invalid dir"}), 400

    session = get_session()
    try:
        cur_abs = os.path.join(_engine.video_root, rel) if rel else _engine.video_root
        if not os.path.isdir(cur_abs):
            return jsonify({"error": "Directory not found"}), 404

        db_by_path = {
            os.path.normpath(f.path): f
            for f in session.query(Folder).all()
        }
        # 目录封面映射：path(os.sep 形式) -> cover_preview_id
        dir_cover_map = {}
        try:
            _dc = sqlite3.connect(os.path.join(os.path.dirname(os.path.dirname(__file__)), "vr_manager.db"))
            for _r in _dc.execute("SELECT path, cover_preview_id FROM dir_covers"):
                dir_cover_map[_r[0]] = _r[1]
            _dc.close()
        except Exception:
            pass

        # 单次递归遍历当前目录子树，得到分类与计数
        info = _collect_dir_info(cur_abs, rel)

        entries = []
        for child_rel in sorted(info.get(rel, {}).get("dirs", [])):
            name = os.path.basename(child_rel)
            abs_child = os.path.join(cur_abs, name)
            try:
                mtime = os.path.getmtime(abs_child)
            except OSError:
                mtime = 0

            if info.get(child_rel, {}).get("videos"):
                entries.append(
                    _movie_entry(session, db_by_path, abs_child, child_rel, name, mtime)
                )
            else:
                # 统计子目录下的目录数与影片数（递归）
                dir_count = movie_count = 0
                prefix = child_rel + os.sep
                for r, c in info.items():
                    if r == child_rel:
                        continue
                    if r.startswith(prefix):
                        dir_count += 1
                        if c["videos"]:
                            movie_count += 1
                entries.append({
                    "kind": "dir",
                    "name": name,
                    "path": _to_posix(child_rel),
                    "mtime": mtime,
                    "dir_count": dir_count,
                    "movie_count": movie_count,
                    "cover": dir_cover_map.get(child_rel),
                })

        return jsonify({
            "path": _to_posix(rel),
            "name": os.path.basename(rel) if rel else "",
            "parent": _to_posix(os.path.dirname(rel)) or None if rel else None,
            "breadcrumbs": _breadcrumbs(rel),
            "entries": entries,
        })
    finally:
        session.close()


def _movie_entry(session, db_by_path, abs_path, rel_path, name, mtime):
    """构造电影条目（直接含视频的目录），合并 DB 元数据。"""
    db_entry = db_by_path.get(os.path.normpath(abs_path))
    if db_entry:
        video_count = session.query(func.count(Video.id)).filter(
            Video.folder_id == db_entry.id
        ).scalar()
        meta = None
        if db_entry.stash_meta:
            try:
                meta = json.loads(db_entry.stash_meta)
            except Exception:
                pass
        actors = [
            {"id": fa.actor.uuid, "name": fa.actor.name,
             "aliases": json.loads(fa.actor.aliases) if fa.actor.aliases else [],
             "avatar": fa.actor.avatar_path}
            for fa in db_entry.folder_actors if fa.actor
        ]
        return {
            "kind": "movie",
            "id": db_entry.id,
            "name": db_entry.name,
            "path": _to_posix(rel_path),
            "cover_image": db_entry.cover_image,
            "video_code": db_entry.video_code or extract_video_code(db_entry.name),
            "video_count": video_count,
            "scanned": True,
            "mtime": mtime,
            "metadata": meta,
            "actors": actors,
            "video_type": db_entry.video_type,
            "video_type_manual": bool(db_entry.video_type_manual),
        }
    return {
        "kind": "movie",
        "id": None,
        "name": name,
        "path": _to_posix(rel_path),
        "cover_image": None,
        "video_count": 0,
        "scanned": False,
        "mtime": mtime,
        "video_type": None,
        "video_type_manual": False,
    }


@folders_bp.route("/folders/<int:folder_id>", methods=["GET"])
def get_folder(folder_id):
    """获取单个文件夹详情 + 视频列表。"""
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        videos = session.query(Video).filter(
            Video.folder_id == folder_id
        ).order_by(Video.filename).all()

        videos_data = []
        for v in videos:
            previews = session.query(Preview).filter(
                Preview.video_id == v.id
            ).order_by(Preview.type, Preview.timestamp).all()
            preview_count = len(previews)
            preview_types = list(set(p.type for p in previews))
            previews_data = [{
                "id": p.id,
                "type": p.type,
                "timestamp": p.timestamp,
                "yaw": p.yaw,
                "pitch": p.pitch,
                "fov": p.fov,
                "plugin_name": p.plugin_name,
            } for p in previews]
            videos_data.append({
                "id": v.id,
                "filename": v.filename,
                "filepath": v.filepath,
                "duration": v.duration,
                "file_size": v.file_size,
                "previews": previews_data,
                "preview_count": preview_count,
                "preview_types": preview_types,
            })

        meta = None
        if folder.stash_meta:
            try:
                meta = json.loads(folder.stash_meta)
            except Exception:
                pass
        actors = [
            {"id": fa.actor.uuid, "name": fa.actor.name,
             "aliases": json.loads(fa.actor.aliases) if fa.actor.aliases else [],
             "avatar": fa.actor.avatar_path}
            for fa in folder.folder_actors if fa.actor
        ]
        # 相对路径 + 子目录（混合目录时前端提供入口）
        rel_path = _rel_of_folder(folder)
        subdirs = []
        try:
            with os.scandir(folder.path) as it:
                for e in it:
                    if not _is_ignored(e.name) and e.is_dir():
                        subdirs.append(e.name)
            subdirs.sort()
        except OSError:
            pass

        return jsonify({
            "id": folder.id,
            "name": folder.name,
            "path": folder.path,
            "rel_path": _to_posix(rel_path),
            "subdirs": subdirs,
            "cover_image": folder.cover_image,
            "videos": videos_data,
            "metadata": meta,
            "actors": actors,
            "video_type": folder.video_type,
            "video_type_manual": bool(folder.video_type_manual),
        })
    finally:
        session.close()


@folders_bp.route("/folders/<int:folder_id>", methods=["DELETE"])
def delete_folder(folder_id):
    """删除整个文件夹（NAS 源文件 + 预览图 + 数据库记录）。"""
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        # 安全校验：路径必须在 video_root 内（含边界检查）
        video_root = _engine.video_root
        folder_path = os.path.normpath(folder.path)
        video_root_norm = os.path.normpath(video_root)
        if (folder_path != video_root_norm and
                not folder_path.startswith(video_root_norm + os.sep)):
            return jsonify({"error": "Path safety check failed"}), 403

        # 删除 NAS 源文件
        if os.path.isdir(folder_path):
            shutil.rmtree(folder_path, ignore_errors=True)

        # 删除预览图
        preview_dir = os.path.join(_engine.preview_dir, _rel_of_folder(folder))
        if os.path.isdir(preview_dir):
            shutil.rmtree(preview_dir, ignore_errors=True)

        # 删除封面图
        code = folder.video_code or extract_video_code(folder.name)
        if code:
            meta_dir = os.path.join(os.path.dirname(_engine.preview_dir), "metadata")
            cover_file = os.path.join(meta_dir, "covers", f"{code}.jpg")
            if os.path.isfile(cover_file):
                os.remove(cover_file)

        # 收集受影响的演员 UUID（删关联后检查孤儿）
        affected_uuids = [fa.actor_uuid for fa in folder.folder_actors]

        # 删除数据库记录（cascade 删 folder_actors）
        session.delete(folder)
        session.flush()

        # 清理孤儿演员
        for uuid in affected_uuids:
            remaining = session.query(FolderActor).filter(
                FolderActor.actor_uuid == uuid
            ).count()
            if remaining == 0:
                actor = session.query(Actor).get(uuid)
                if actor:
                    if actor.avatar_path and os.path.isfile(actor.avatar_path):
                        os.remove(actor.avatar_path)
                    session.delete(actor)

        session.commit()

        return jsonify({"ok": True})
    finally:
        session.close()


import uuid
from core.logger import get
log = get(__name__)

@folders_bp.route("/folders/<int:folder_id>/scan", methods=["POST"])
def scan_folder(folder_id):
    """触发扫描（入队）。"""
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404
        task = {
            "_id": uuid.uuid4().hex[:8],
            "type": "folder", "folder_id": folder_id, "name": folder.name,
            "path": _to_posix(_rel_of_folder(folder)),
        }
        _state["queue"].append(task)
        _scan_queue.put(task)
        return jsonify({"ok": True, "queued": True})
    finally:
        session.close()


@folders_bp.route("/folders/scan", methods=["POST"])
def scan_folder_by_path():
    """按相对路径触发扫描（入队，支持未入库的多级文件夹）。"""
    data = request.get_json(silent=True) or {}
    rel = (data.get("path") or data.get("name") or "").strip()
    if not rel:
        return jsonify({"error": "Folder path required"}), 400
    try:
        rel = _norm_rel(rel)
    except ValueError:
        return jsonify({"error": "Invalid folder path"}), 400
    if not rel:
        return jsonify({"error": "Folder path required"}), 400

    folder_path = os.path.normpath(os.path.join(_engine.video_root, rel))
    if not os.path.isdir(folder_path):
        return jsonify({"error": f"Folder not found: {rel}"}), 404

    task = {
        "_id": uuid.uuid4().hex[:8],
        "type": "folder_path", "name": os.path.basename(rel), "path": rel,
    }
    _state["queue"].append(task)
    _scan_queue.put(task)
    return jsonify({"ok": True, "queued": True})


@folders_bp.route("/folders/<int:folder_id>/cover", methods=["PUT"])
def set_cover(folder_id):
    """设置封面图（从预览图中选）。"""
    session = get_session()
    try:
        data = request.get_json()
        cover_image = data.get("cover_image")

        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        folder.cover_image = cover_image
        session.commit()
        return jsonify({"ok": True})
    finally:
        session.close()


@folders_bp.route("/folders/<int:folder_id>/video-type", methods=["PUT"])
def set_video_type(folder_id):
    """设置视频类型：'lr180' / '2d' / null（恢复自动检测）。"""
    session = get_session()
    try:
        data = request.get_json(silent=True) or {}
        vt = data.get("video_type")
        if vt is not None and vt not in ("lr180", "2d"):
            return jsonify({"error": "video_type must be 'lr180', '2d' or null"}), 400

        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        if vt is None:
            # 恢复自动检测：立即按现有视频重新检测
            folder.video_type_manual = False
            detected = _detect_video_type(_engine.scan_folder(_rel_of_folder(folder)))
            if detected:
                folder.video_type = detected
        else:
            folder.video_type = vt
            folder.video_type_manual = True
        session.commit()
        return jsonify({"ok": True, "video_type": folder.video_type,
                        "video_type_manual": bool(folder.video_type_manual)})
    finally:
        session.close()


@folders_bp.route("/folders/<int:folder_id>/clear-previews", methods=["POST"])
def clear_previews(folder_id):
    """清理文件夹的预览图和预览记录。"""
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        for video in folder.videos:
            for p in video.previews:
                if os.path.isfile(p.image_path):
                    os.remove(p.image_path)
            preview_dir = os.path.join(
                _engine.preview_dir, _rel_of_folder(folder),
                _preview_component(video.filename, len(os.path.join(_engine.preview_dir, _rel_of_folder(folder))))
            )
            if os.path.isdir(preview_dir):
                shutil.rmtree(preview_dir, ignore_errors=True)
            # SQLAlchemy cascade 会删 Preview 记录
            session.query(Preview).filter(Preview.video_id == video.id).delete()

        folder.cover_image = None
        session.commit()
        return jsonify({"ok": True})
    finally:
        session.close()


def _move_folder(session, folder, target):
    """把单个 Folder（作品/影片）移动到 video_root 下 target（相对路径）目录。

    成功返回 dest_dir；业务/安全错误抛 ValueError；文件系统错误抛 OSError 等。
    调用方负责 session 的事务（本函数不 commit，不 rollback）。
    """
    target = (target or "").strip()
    if not target:
        raise ValueError("target dir required")
    try:
        target_rel = _norm_rel(target)
    except ValueError:
        raise ValueError("Invalid target path")

    # 源 folder 绝对路径
    video_root = _engine.video_root
    video_root_norm = os.path.normpath(video_root)
    src_dir = os.path.normpath(folder.path)
    if (src_dir != video_root_norm and
            not src_dir.startswith(video_root_norm + os.sep)):
        raise ValueError("Source path safety check failed")

    # 目标完整目录 = video_root/<target_rel>，folder 本身在其下
    dest_parent = os.path.normpath(os.path.join(video_root, target_rel))
    if (dest_parent != video_root_norm and
            not dest_parent.startswith(video_root_norm + os.sep)):
        raise ValueError("Target path safety check failed")

    # 目标中已存在同名 folder 目录 → 防覆盖
    dest_dir = os.path.normpath(os.path.join(dest_parent, folder.name))
    if os.path.isdir(dest_dir):
        raise ValueError(f"Target already exists: {dest_dir}")

    # 若目标父目录不存在则自动创建
    if not os.path.isdir(dest_parent):
        os.makedirs(dest_parent, exist_ok=True)

    # 移动 NAS 源文件夹（含视频/字幕/trailer 等所有内容，一次 shutil.move）
    if os.path.isdir(src_dir):
        shutil.move(src_dir, dest_dir)

    # 更新 DB：Folder.path
    old_rel = _rel_of_folder(folder)
    new_rel = os.path.relpath(dest_dir, video_root)
    folder.path = dest_dir
    # 更新视频路径 + 预览目录/image_path
    new_rel_prefix = new_rel
    for video in folder.videos:
        # 视频 filepath：把旧 folder 前缀替换为新
        video.filepath = os.path.join(dest_dir, os.path.basename(video.filepath))
        # 预览目录：previews/<旧rel>/<视频名> -> previews/<新rel>/<视频名>
        old_pv_dir = os.path.join(_engine.preview_dir, old_rel,
                                  _preview_component(video.filename,
                                                     len(os.path.join(_engine.preview_dir, old_rel))))
        new_pv_dir = os.path.join(_engine.preview_dir, new_rel,
                                  _preview_component(video.filename,
                                                     len(os.path.join(_engine.preview_dir, new_rel))))
        if os.path.isdir(old_pv_dir) and os.path.normpath(old_pv_dir) != os.path.normpath(new_pv_dir):
            os.makedirs(os.path.dirname(new_pv_dir), exist_ok=True)
            # 避免覆盖：目标已存在则跳过（正常情况下不会）
            if os.path.isdir(new_pv_dir):
                shutil.rmtree(old_pv_dir, ignore_errors=True)
            else:
                shutil.move(old_pv_dir, new_pv_dir)
        # 更新 preview 的 image_path（旧 rel 前缀 → 新 rel 前缀）
        for p in video.previews:
            if p.image_path:
                p.image_path = p.image_path.replace(old_rel, new_rel_prefix, 1)

    log.info(f"[Move] Folder '{folder.name}' moved to {new_rel}")
    return dest_dir


@folders_bp.route("/folders/<int:folder_id>/move", methods=["POST"])
def move_folder(folder_id):
    """把单个文件夹（作品）移动到 video_root 下的指定目录。

    body: {"target": "老师们/三上悠亚"}  —— target 是相对 video_root 的目标父目录。
    移动后会同步：NAS 源文件夹（含视频/字幕）、DB 的 Folder.path / Video.filepath、
    Preview.image_path，以及 previews/ 下该作品所有视频的预览子目录（不重渲）。
    """
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        data = request.get_json(silent=True) or {}
        try:
            dest_dir = _move_folder(session, folder, data.get("target"))
        except ValueError as e:
            session.rollback()
            return jsonify({"error": str(e)}), 400

        session.commit()
        return jsonify({"ok": True, "new_path": dest_dir,
                        "new_rel": _to_posix(os.path.relpath(dest_dir, _engine.video_root))})
    except Exception as e:
        session.rollback()
        log.error(f"[Move] Failed to move folder {folder_id}: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500
    finally:
        session.close()


@folders_bp.route("/folders/move-batch", methods=["POST"])
def move_folder_batch():
    """批量移动多个影片文件夹到同一目标目录：仅允许影片(Folder)层，顶层目录不在此列。

    body: {"folder_ids": [1,2,3], "target": "老师们/三上悠亚"}
    逐个移动；单个失败记录到结果，其余继续；全部成功才 commit。
    返回 {ok, moved:[...], failed:[{id,name,error}]}
    约束：folder_id 必须是已入库的实际影片文件夹（Folder 记录），
    目标的相对路径需以视频子目录为载体，不允许移到 video_root 根层之下再外的位置。
    """
    session = get_session()
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get("folder_ids") or []
        target = (data.get("target") or "").strip()
        if not isinstance(ids, list) or not ids:
            return jsonify({"error": "folder_ids required"}), 400
        if not target:
            return jsonify({"error": "target dir required"}), 400

        # 目标目录必须先规整（校验合法性），并确保存在；若目标本身就是这些 folder 的祖先/兄弟则跳过
        moved, failed = [], []
        for fid in ids:
            folder = session.query(Folder).get(fid)
            if not folder:
                failed.append({"id": fid, "name": None, "error": "Folder not found"})
                continue
            try:
                dest_dir = _move_folder(session, folder, target)
                session.commit()  # 每个成功后立即提交，避免中途失败时回滚掉已移动文件的 DB 改动
                moved.append({"id": fid, "name": folder.name, "new_path": dest_dir})
            except ValueError as e:
                session.rollback()  # 单个失败回滚其本地改动，继续下一个
                failed.append({"id": fid, "name": folder.name, "error": str(e)})
            except Exception as e:
                session.rollback()
                log.error(f"[MoveBatch] folder {fid} failed: {e}", exc_info=True)
                failed.append({"id": fid, "name": folder.name, "error": str(e)})

        return jsonify({"ok": True, "moved": moved, "failed": failed})
    except Exception as e:
        session.rollback()
        log.error(f"[MoveBatch] error: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500
    finally:
        session.close()


@folders_bp.route("/dir-cover", methods=["GET"])
def get_dir_cover():
    """获取目录封面（分类目录/演员目录手动配的封面）。

    ?path=<相对路径>（posix，如 老师们/三上悠亚）。返回 {cover_preview_id} 或 {cover_preview_id: null}。
    """
    rel = (request.args.get("path") or "").strip()
    try:
        rel_norm = _norm_rel(rel) if rel else ""
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    from db import _engine as _db_engine
    con = sqlite3.connect(os.path.join(os.path.dirname(os.path.dirname(__file__)), "vr_manager.db"))
    try:
        cur = con.execute("SELECT cover_preview_id FROM dir_covers WHERE path=?", (rel_norm,))
        row = cur.fetchone()
        return jsonify({"cover_preview_id": row[0] if row else None})
    finally:
        con.close()


@folders_bp.route("/dir-cover", methods=["PUT"])
def set_dir_cover():
    """设置目录封面：body {path, cover_preview_id}。"""
    from datetime import datetime, timezone
    data = request.get_json(silent=True) or {}
    rel = (data.get("path") or "").strip()
    cpid = data.get("cover_preview_id")
    if not rel:
        return jsonify({"error": "path required"}), 400
    if not cpid:
        return jsonify({"error": "cover_preview_id required"}), 400
    try:
        rel_norm = _norm_rel(rel)
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    con = sqlite3.connect(os.path.join(os.path.dirname(os.path.dirname(__file__)), "vr_manager.db"))
    try:
        con.execute(
            "INSERT INTO dir_covers (path, cover_preview_id, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET cover_preview_id=excluded.cover_preview_id, updated_at=excluded.updated_at",
            (rel_norm, int(cpid), datetime.now(timezone.utc)),
        )
        con.commit()
        return jsonify({"ok": True})
    finally:
        con.close()


@folders_bp.route("/dir-cover", methods=["DELETE"])
def delete_dir_cover():
    """清除目录封面：?path=<相对路径>。"""
    rel = (request.args.get("path") or "").strip()
    try:
        rel_norm = _norm_rel(rel) if rel else ""
    except ValueError:
        return jsonify({"error": "Invalid path"}), 400
    con = sqlite3.connect(os.path.join(os.path.dirname(os.path.dirname(__file__)), "vr_manager.db"))
    try:
        con.execute("DELETE FROM dir_covers WHERE path=?", (rel_norm,))
        con.commit()
        return jsonify({"ok": True})
    finally:
        con.close()


@folders_bp.route("/folders/fetch-all-metadata", methods=["POST"])
def fetch_all_metadata():
    """入队批量拉取元数据（异步，可取消）。"""
    task = {"_id": uuid.uuid4().hex[:8], "type": "fetch_meta", "name": "拉取元数据"}
    _state["queue"].append(task)
    _scan_queue.put(task)
    return jsonify({"ok": True, "queued": True})


def _sync_actors(folder, metadata: dict, session):
    """根据 metadata 中的 performers 创建/更新 Actor 和 FolderActor 记录。"""
    for p in metadata.get("performers") or []:
        uuid = p.get("id")
        name = p.get("name", "")
        if not uuid or not name:
            continue
        aliases_json = json.dumps(p.get("aliases", []), ensure_ascii=False)
        avatar_path = (metadata.get("avatars") or {}).get(uuid, "")

        existing = session.query(Actor).get(uuid)
        if existing:
            existing.name = name
            existing.aliases = aliases_json
            if avatar_path:
                existing.avatar_path = avatar_path
        else:
            session.add(Actor(uuid=uuid, name=name, aliases=aliases_json,
                              avatar_path=avatar_path))

        fa = session.query(FolderActor).filter(
            FolderActor.folder_id == folder.id,
            FolderActor.actor_uuid == uuid,
        ).first()
        if not fa:
            session.add(FolderActor(folder_id=folder.id, actor_uuid=uuid))


def _do_fetch_all_metadata(session):
    """批量拉取所有缺少元数据的文件夹。"""
    from core.stashdb import fetch_scene, clear_cache

    folders = session.query(Folder).all()
    targets = []
    for f in folders:
        code = f.video_code or extract_video_code(f.name)
        if code and not f.stash_meta:
            targets.append((f, code))

    if not targets:
        log.info("[FetchAll] No folders need metadata")
        return

    total = len(targets)
    log.info(f"[FetchAll] Starting: {total} folders")
    for i, (folder, code) in enumerate(targets):
        if _cancel_flag:
            break
        _state["current"]["phase"] = "metadata"
        _state["current"]["progress"] = f"{i + 1}/{total}: {_rel_of_folder(folder)}"
        clear_cache()
        fps = [v.filepath for v in folder.videos if os.path.isfile(v.filepath)]
        log.info(f"[FetchAll] {i+1}/{total}: {code}")
        meta = fetch_scene(code, filepaths=fps)
        if meta:
            folder.stash_meta = json.dumps(meta, ensure_ascii=False)
            _sync_actors(folder, meta, session)
        session.commit()
        if i < total - 1:
            time.sleep(2)


@folders_bp.route("/disk-usage", methods=["GET"])
def disk_usage():
    """返回 video_root 所在磁盘的使用情况。"""
    try:
        usage = shutil.disk_usage(_engine.video_root)
        return jsonify({
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": round(usage.used / usage.total * 100, 1),
        })
    except Exception:
        return jsonify({"total": 0, "used": 0, "free": 0, "percent": 0})


@folders_bp.route("/folders/<int:folder_id>/fetch-metadata", methods=["POST"])
def fetch_metadata(folder_id):
    """从 StashDB 拉取元数据并保存到本地。"""
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        code = folder.video_code or extract_video_code(folder.name)
        if not code:
            return jsonify({"error": f"No video code in '{folder.name}'"}), 400

        from core.stashdb import fetch_scene, clear_cache
        clear_cache()
        fps = [v.filepath for v in folder.videos if os.path.isfile(v.filepath)]
        metadata = fetch_scene(code, filepaths=fps)
        if metadata is None:
            return jsonify({"error": f"Not found on StashDB: {code}"}), 404

        folder.stash_meta = json.dumps(metadata, ensure_ascii=False)
        _sync_actors(folder, metadata, session)
        session.commit()
        return jsonify({"ok": True, "metadata": metadata})
    finally:
        session.close()


@folders_bp.route("/folders/scan-all", methods=["POST"])
def scan_all():
    """扫描全部（入队）。"""
    task = {"_id": uuid.uuid4().hex[:8], "type": "all", "name": "全部扫描"}
    _state["queue"].append(task)
    _scan_queue.put(task)
    return jsonify({"ok": True, "queued": True})


def _run_scan(folder, session):
    """扫描文件夹并生成预览图，包括演员聚类。"""
    rel = _rel_of_folder(folder)
    video_files = _engine.scan_folder(rel)

    # 先过滤已处理的视频，避免重复跑分析管道。
    # 该文件夹全部已扫描（new_videos 为空）时无需做任何类型检测/渲染/改名，
    # 直接返回，跳过昂贵的 _detect_video_type（ffprobe）等步骤。
    new_videos = []
    for vp in video_files:
        existing = session.query(Video).filter(Video.filepath == vp).first()
        # 跳过已处理的视频：DB 有记录 AND 至少一张预览图文件存在
        skip = False
        if existing and existing.previews:
            for p in existing.previews:
                if os.path.isfile(p.image_path):
                    skip = True
                    break
        if not skip:
            new_videos.append(vp)

    if not new_videos:
        log.info(f"[Scan] {rel}: all {len(video_files)} videos already processed, skip")
        return

    # 确定视频类型：用户手动指定优先，否则按分辨率自动检测（宽高比 ≈2:1 → LR180）。
    # 只有在确实有新视频需要处理时才检测，避免对已扫描文件夹重复 ffprobe。
    if folder.video_type_manual and folder.video_type:
        effective_type = folder.video_type
    else:
        detected = _detect_video_type(video_files)
        if detected:
            effective_type = detected
            if folder.video_type != detected or folder.video_type_manual:
                folder.video_type = detected
                folder.video_type_manual = False
        else:
            effective_type = folder.video_type or "lr180"

    # --- 改名检测：匹配已失效的 DB 记录到新出现的视频文件 ---
    # 找出此文件夹中文件已不存在的 DB 记录
    stale_records = session.query(Video).filter(
        Video.folder_id == folder.id
    ).all()
    stale_records = [v for v in stale_records if not os.path.isfile(v.filepath)]

    if stale_records and new_videos:
        from core.video import get_video_info
        # 对每个新视频获取元数据（带缓存，不重复读磁盘）
        new_video_infos = {}
        for vp in new_videos:
            info = get_video_info(vp)
            if info["duration"] > 0 and info["file_size"] > 0:
                new_video_infos[vp] = info

        for sv in stale_records:
            if sv.duration <= 0 or sv.file_size <= 0:
                continue
            matched = None
            for vp, info in new_video_infos.items():
                if info["duration"] == sv.duration and info["file_size"] == sv.file_size:
                    matched = vp
                    break
            if matched:
                old_filename = sv.filename
                new_filename = os.path.basename(matched)
                _prefix_len = len(os.path.join(_engine.preview_dir, rel))
                # 迁移磁盘上的预览目录
                old_preview_dir = os.path.join(
                    _engine.preview_dir, rel,
                    _preview_component(old_filename, _prefix_len)
                )
                new_preview_dir = os.path.join(
                    _engine.preview_dir, rel,
                    _preview_component(new_filename, _prefix_len)
                )
                if os.path.isdir(old_preview_dir):
                    shutil.move(old_preview_dir, new_preview_dir)
                # 更新 DB：视频记录路径 + 预览图路径
                old_path_prefix = os.path.join(rel, _preview_component(old_filename, _prefix_len))
                new_path_prefix = os.path.join(rel, _preview_component(new_filename, _prefix_len))
                for p in sv.previews:
                    p.image_path = p.image_path.replace(old_path_prefix, new_path_prefix)
                sv.filepath = matched
                sv.filename = new_filename
                new_videos.remove(matched)
                del new_video_infos[matched]
                log.info(f"[Rename] Detected: {old_filename} -> {new_filename}")
            else:
                session.delete(sv)
        session.commit()

    # 判断是否已有 uniform 预览
    has_uniform = False
    existing_videos = session.query(Video).filter(Video.folder_id == folder.id).all()
    for v in existing_videos:
        if v.previews:
            has_uniform = True
            break


    # 补全已有文件夹的番号
    folder.video_code = extract_video_code(folder.name)

    # Uniform 渲染管线（仅新视频）
    if new_videos:
        _state["current"]["phase"] = "uniform"
        try:
            uniform_results = _engine.process_folder(rel, video_paths=new_videos)
        except ScanCancelled:
            session.rollback()
            raise

        first_uniform_preview_id = None
        total_videos = len(uniform_results)
        processed = 0

        for video_path, candidates in uniform_results:
            processed += 1
            t0 = time.time()
            if _state["active"] and _state["current"]:
                _state["current"]["progress"] = f"{processed}/{total_videos}"
            if not candidates:
                continue

            filename = os.path.basename(video_path)

            from core.video import get_video_info
            info = get_video_info(video_path)
            if info["duration"] <= 0:
                continue

            existing = session.query(Video).filter(Video.filepath == video_path).first()
            if existing is None:
                video = Video(
                    folder_id=folder.id,
                    filename=filename,
                    filepath=video_path,
                    duration=info["duration"],
                    file_size=info.get("file_size", 0),
                )
                session.add(video)
                session.flush()
                video_id = video.id
            else:
                existing.duration = info["duration"]
                existing.file_size = info.get("file_size", 0)
                video_id = existing.id

            preview_dir = os.path.join(
                _engine.preview_dir, rel,
                _preview_component(filename, len(os.path.join(_engine.preview_dir, rel)))
            )
            results = _engine.render_previews(video_path, candidates, preview_dir,
                                              video_type=effective_type)

            for r in results:
                preview = Preview(
                    video_id=video_id,
                    type=r["type"],
                    timestamp=r["timestamp"],
                    image_path=r["image_path"],
                    yaw=r["yaw"],
                    pitch=r["pitch"],
                    fov=r["fov"],
                    plugin_name=r["plugin_name"],
                )
                session.add(preview)
                session.flush()

                if first_uniform_preview_id is None and r["type"] == "uniform":
                    first_uniform_preview_id = preview.id

            if first_uniform_preview_id is not None and not folder.cover_image:
                folder.cover_image = str(first_uniform_preview_id)
            session.commit()
            log.info(f"[Engine] {os.path.basename(video_path)}: {processed}/{total_videos} done in {time.time() - t0:.1f}s")


# 启动扫描工作线程
_worker = threading.Thread(target=_scan_worker, daemon=True)
_worker.start()
