"""电影文件夹 API。"""

from flask import Blueprint, jsonify, request
from db import get_session
from models import Folder, Video, Preview, Actor
from core.engine import Engine
from sqlalchemy import func
import os
import shutil
import queue
import threading
import time

folders_bp = Blueprint("folders", __name__)
_engine = Engine()

# 扫描队列 + 统一状态
_scan_queue = queue.Queue()
_state = {
    "active": False,
    "current": None,    # {"type": "folder"/"all", "name": "...", "progress": "3/10"}
    "queue": [],        # [{"type":"folder", "name":"XXX"}, ...]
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
                _do_scan_all(session, task["progress_cb"])
            elif task["type"] in ("folder", "folder_name"):
                folder = _resolve_folder(session, task)
                if folder:
                    _run_scan(folder, session)
                session.commit()
            task["status"] = "done" if not _cancel_flag else "cancelled"
        except Exception as e:
            task["status"] = "error"
            task["error"] = str(e)
            session.rollback()
        finally:
            session.close()

        _state["active"] = False
        _state["current"] = None
        _state["queue"] = [t for t in _state["queue"] if t["_id"] != task["_id"]]
        _state["history"].insert(0, {
            "name": task.get("name", task.get("type", "")),
            "status": task.get("status", "done"),
            "time": time.strftime("%H:%M:%S"),
        })
        if len(_state["history"]) > 20:
            _state["history"].pop()


def _resolve_folder(session, task):
    """查找或创建 Folder 记录。"""
    if task["type"] == "folder":
        return session.query(Folder).get(task["folder_id"])
    folder_path = os.path.join(_engine.video_root, task["name"])
    if not os.path.isdir(folder_path):
        return None
    folder = session.query(Folder).filter(Folder.name == task["name"]).first()
    if folder is None:
        folder = Folder(path=folder_path, name=task["name"])
        session.add(folder)
        session.flush()
    return folder


def _do_scan_all(session, progress_cb):
    """扫描全部：遍历 video_root 下所有子目录。"""
    video_root = _engine.video_root
    if not os.path.isdir(video_root):
        return
    entries = sorted([e for e in os.listdir(video_root) if os.path.isdir(os.path.join(video_root, e))])
    for i, entry in enumerate(entries):
        if _cancel_flag:
            break
        task_name = f"全部扫描" if "全部扫描" not in str(progress_cb) else ""
        progress_cb(f"{i+1}/{len(entries)}", entry)
        folder = _resolve_folder(session, {"type": "folder_name", "name": entry})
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
    """获取所有电影文件夹列表（含文件系统中未扫描的）。"""
    session = get_session()
    try:
        # DB 中已有的文件夹
        db_folders = {f.name: f for f in session.query(Folder).all()}

        result = []
        # 遍历文件系统中的目录
        if os.path.isdir(_engine.video_root):
            for entry in sorted(os.listdir(_engine.video_root)):
                entry_path = os.path.join(_engine.video_root, entry)
                if not os.path.isdir(entry_path):
                    continue

                db_entry = db_folders.get(entry)
                if db_entry:
                    video_count = session.query(func.count(Video.id)).filter(
                        Video.folder_id == db_entry.id
                    ).scalar()
                    result.append({
                        "id": db_entry.id,
                        "name": db_entry.name,
                        "path": db_entry.path,
                        "cover_image": db_entry.cover_image,
                        "video_count": video_count,
                        "scanned": True,
                    })
                else:
                    result.append({
                        "id": None,
                        "name": entry,
                        "path": entry_path,
                        "cover_image": None,
                        "video_count": 0,
                        "scanned": False,
                    })
        return jsonify(result)
    finally:
        session.close()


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
            # 批量查演员名称
            actor_ids = set(p.actor_id for p in previews if p.actor_id)
            actor_names = {}
            if actor_ids:
                from models import Actor
                actors = session.query(Actor).filter(Actor.id.in_(actor_ids)).all()
                actor_names = {a.id: a.name for a in actors}
            previews_data = [{
                "id": p.id,
                "type": p.type,
                "timestamp": p.timestamp,
                "yaw": p.yaw,
                "pitch": p.pitch,
                "fov": p.fov,
                "plugin_name": p.plugin_name,
                "actor_id": p.actor_id,
                "actor_name": actor_names.get(p.actor_id) if p.actor_id else None,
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

        return jsonify({
            "id": folder.id,
            "name": folder.name,
            "path": folder.path,
            "cover_image": folder.cover_image,
            "videos": videos_data,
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

        # 安全校验：路径必须在 video_root 内
        video_root = _engine.video_root
        folder_path = os.path.normpath(folder.path)
        video_root_norm = os.path.normpath(video_root)
        if not folder_path.startswith(video_root_norm):
            return jsonify({"error": "Path safety check failed"}), 403

        # 删除 NAS 源文件
        if os.path.isdir(folder_path):
            shutil.rmtree(folder_path, ignore_errors=True)

        # 删除预览图
        preview_dir = os.path.join(_engine.preview_dir, folder.name)
        if os.path.isdir(preview_dir):
            shutil.rmtree(preview_dir, ignore_errors=True)

        # 删除数据库记录
        session.delete(folder)
        session.commit()

        return jsonify({"ok": True})
    finally:
        session.close()


import uuid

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
        }
        _state["queue"].append(task)
        _scan_queue.put(task)
        return jsonify({"ok": True, "queued": True})
    finally:
        session.close()


@folders_bp.route("/folders/scan", methods=["POST"])
def scan_folder_by_name():
    """按文件夹名触发扫描（入队，支持未入库的文件夹）。"""
    data = request.get_json(silent=True) or {}
    folder_name = data.get("name", "").strip()
    if not folder_name:
        return jsonify({"error": "Folder name required"}), 400

    folder_path = os.path.join(_engine.video_root, folder_name)
    if not os.path.isdir(folder_path):
        return jsonify({"error": f"Folder not found: {folder_name}"}), 404

    task = {
        "_id": uuid.uuid4().hex[:8],
        "type": "folder_name", "name": folder_name,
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


@folders_bp.route("/folders/scan-all", methods=["POST"])
def scan_all():
    """扫描全部（入队）。"""
    task = {"_id": uuid.uuid4().hex[:8], "type": "all", "name": "全部扫描",
            "progress_cb": lambda p, c: _state.update(current={"type": "all", "name": "全部扫描", "progress": f"{p} {c}"})}
    _state["queue"].append(task)
    _scan_queue.put(task)
    return jsonify({"ok": True, "queued": True})


def _run_scan(folder, session):
    """扫描文件夹并生成预览图，包括演员聚类。"""
    from models import Preview, Actor, VideoActor
    import numpy as np

    video_files = _engine.scan_folder(folder.name)

    # 过滤已处理的视频，避免重复跑分析管道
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
        return

    all_results, actor_map = _engine.process_folder(folder.name, video_paths=new_videos)

    # 创建演员记录 + 记录每个 actor 的第一张人脸预览图作为头像
    actor_id_map: dict[int, int] = {}
    actor_avatar: dict[int, str] = {}
    for label, info in actor_map.items():
        existing = session.query(Actor).filter(Actor.name == info["name"]).first()
        if existing is None:
            actor = Actor(
                name=info["name"],
                face_encoding=info["sample_embedding"].tobytes() if info["sample_embedding"] is not None else None,
            )
            session.add(actor)
            session.flush()
            actor_id_map[label] = actor.id
        else:
            actor_id_map[label] = existing.id

    first_uniform_preview_id = None
    actor_avatar: dict[int, str] = {}
    total_videos = len(all_results)
    processed = 0

    for video_path, candidates in all_results.items():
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

        preview_dir = os.path.join(_engine.preview_dir, folder.name, os.path.splitext(filename)[0])
        results = _engine.render_previews(video_path, candidates, preview_dir)

        for r in results:
            actor_id = None
            if r["type"] == "face_closeup" and r.get("face_embedding") is not None:
                actor_id = _find_matching_actor(r["face_embedding"], actor_map, actor_id_map)

            preview = Preview(
                video_id=video_id,
                type=r["type"],
                timestamp=r["timestamp"],
                image_path=r["image_path"],
                yaw=r["yaw"],
                pitch=r["pitch"],
                fov=r["fov"],
                plugin_name=r["plugin_name"],
                actor_id=actor_id,
            )
            session.add(preview)
            session.flush()

            # 记录第一张 uniform 预览作为封面候选
            if first_uniform_preview_id is None and r["type"] == "uniform":
                first_uniform_preview_id = preview.id

            # 记录每个 actor 的第一张人脸特写作为头像
            if actor_id and actor_id not in actor_avatar:
                actor_avatar[actor_id] = r["image_path"]

            # 更新 VideoActor 关联
            if actor_id:
                va = session.query(VideoActor).filter(
                    VideoActor.video_id == video_id,
                    VideoActor.actor_id == actor_id,
                ).first()
                if va:
                    va.appearance_count += 1
                else:
                    session.add(VideoActor(video_id=video_id, actor_id=actor_id))

        # 每个视频后提交，释放写锁让其他请求（如设置封面）有机会写入
        if first_uniform_preview_id is not None and not folder.cover_image:
            folder.cover_image = str(first_uniform_preview_id)
        for actor_id, path in actor_avatar.items():
            actor = session.query(Actor).get(actor_id)
            if actor and not actor.avatar_path:
                actor.avatar_path = path
        actor_avatar.clear()
        session.commit()
        print(f"[Engine] {os.path.basename(video_path)}: {processed}/{total_videos} done in {time.time() - t0:.1f}s")


def _assign_candidates_to_actors(candidates, actor_map):
    """将候选人脸帧分配到演员。"""
    result = {}
    return result


def _find_matching_actor(embedding, actor_map, actor_id_map):
    """根据 embedding 匹配最相似的演员。"""
    import numpy as np
    if embedding is None:
        return None

    best_actor = None
    best_sim = -1.0

    for label, info in actor_map.items():
        sample = info.get("sample_embedding")
        if sample is None:
            continue
        # Cosine 相似度
        sim = np.dot(embedding.flatten(), sample.flatten()) / (
            np.linalg.norm(embedding) * np.linalg.norm(sample) + 1e-8
        )
        if sim > best_sim:
            best_sim = sim
            best_actor = actor_id_map.get(label)

    return best_actor if best_sim > 0.75 else None


# 启动扫描工作线程
_worker = threading.Thread(target=_scan_worker, daemon=True)
_worker.start()
