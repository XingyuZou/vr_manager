"""电影文件夹 API。"""

from flask import Blueprint, jsonify, request
from db import get_session
from models import Folder, Video, Preview, Actor, FolderActor
from core.engine import Engine, ScanCancelled
from sqlalchemy import func
import os
import shutil
import queue
import threading
import time
import cv2
import re

# 番号提取正则：去标签后匹配 [数字]字母前缀-数字
_VIDEO_CODE_RE = re.compile(r'(\d*[a-z]{2,6})[\s-]*(\d{2,5})', re.IGNORECASE)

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
    number = str(int(m.group(2)))  # 去前导零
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
    "current": None,    # {"type":..., "name":..., "progress":..., "phase": "uniform"/"face"/"clustering"}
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
        code = extract_video_code(task["name"])
        folder = Folder(path=folder_path, name=task["name"], video_code=code)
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
                mtime = os.path.getmtime(entry_path)
                if db_entry:
                    video_count = session.query(func.count(Video.id)).filter(
                        Video.folder_id == db_entry.id
                    ).scalar()
                    actor_names = [
                        a.actor.name for a in db_entry.folder_actors if a.actor
                    ] if db_entry.folder_actors else []
                    result.append({
                        "id": db_entry.id,
                        "name": db_entry.name,
                        "path": db_entry.path,
                        "cover_image": db_entry.cover_image,
                        "video_code": db_entry.video_code or extract_video_code(db_entry.name),
                        "video_count": video_count,
                        "scanned": True,
                        "mtime": mtime,
                        "actors": actor_names,
                    })
                else:
                    result.append({
                        "id": None,
                        "name": entry,
                        "path": entry_path,
                        "cover_image": None,
                        "video_count": 0,
                        "scanned": False,
                        "mtime": mtime,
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

        # 文件夹级演员标签
        folder_actors = []
        for fa in folder.folder_actors:
            actor = session.query(Actor).get(fa.actor_id)
            if actor:
                folder_actors.append({
                    "id": actor.id,
                    "name": actor.name,
                    "appearance_count": fa.appearance_count,
                })
        folder_actors.sort(key=lambda a: a["name"])

        return jsonify({
            "id": folder.id,
            "name": folder.name,
            "path": folder.path,
            "cover_image": folder.cover_image,
            "videos": videos_data,
            "actors": folder_actors,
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
                _engine.preview_dir, folder.name,
                os.path.splitext(video.filename)[0]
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


@folders_bp.route("/folders/<int:folder_id>/clear-actors", methods=["POST"])
def clear_actors(folder_id):
    """清理文件夹的演员关联。"""
    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        # 记住这个文件夹关联的演员，删关联后清理孤儿
        affected_actor_ids = [
            row[0] for row in session.query(FolderActor.actor_id).filter(
                FolderActor.folder_id == folder_id
            ).all()
        ]
        session.query(FolderActor).filter(
            FolderActor.folder_id == folder_id
        ).delete()
        for actor_id in affected_actor_ids:
            remaining = session.query(FolderActor).filter(
                FolderActor.actor_id == actor_id
            ).count()
            if remaining == 0:
                actor = session.query(Actor).get(actor_id)
                if actor:
                    if actor.avatar_path and os.path.isfile(actor.avatar_path):
                        os.remove(actor.avatar_path)
                    session.delete(actor)
        session.commit()
        return jsonify({"ok": True})
    finally:
        session.close()


@folders_bp.route("/disk-usage", methods=["GET"])
def disk_usage():
    """返回 video_root 所在磁盘的使用情况。"""
    import shutil as _shutil
    try:
        usage = _shutil.disk_usage(_engine.video_root)
        return jsonify({
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": round(usage.used / usage.total * 100, 1),
        })
    except Exception:
        return jsonify({"total": 0, "used": 0, "free": 0, "percent": 0})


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
                # 迁移磁盘上的预览目录
                old_preview_dir = os.path.join(
                    _engine.preview_dir, folder.name,
                    os.path.splitext(old_filename)[0]
                )
                new_preview_dir = os.path.join(
                    _engine.preview_dir, folder.name,
                    os.path.splitext(new_filename)[0]
                )
                if os.path.isdir(old_preview_dir):
                    shutil.move(old_preview_dir, new_preview_dir)
                # 更新 DB：视频记录路径 + 预览图路径
                old_path_prefix = os.path.join(folder.name, os.path.splitext(old_filename)[0])
                new_path_prefix = os.path.join(folder.name, os.path.splitext(new_filename)[0])
                for p in sv.previews:
                    p.image_path = p.image_path.replace(old_path_prefix, new_path_prefix)
                sv.filepath = matched
                sv.filename = new_filename
                new_videos.remove(matched)
                del new_video_infos[matched]
                print(f"[Rename] Detected: {old_filename} -> {new_filename}")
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

    skip_uniform = has_uniform and not new_videos

    # 补全已有文件夹的番号
    if not folder.video_code:
        folder.video_code = extract_video_code(folder.name)

    # 人脸检测管线（始终运行，如果 face 插件加载了）
    face_plugin = _engine.get_face_plugin()
    if face_plugin:
        try:
            face_videos = set()
            for v in existing_videos:
                if os.path.isfile(v.filepath):
                    face_videos.add(v.filepath)
            face_videos.update(new_videos)
            face_videos = list(face_videos)
            if face_videos:
                # 先为无 DB 记录的视频创建 Video，后续 face/uniform 都可以引用
                from core.video import get_video_info as _gvi
                for vp in face_videos:
                    if session.query(Video).filter(Video.filepath == vp).first() is None:
                        info = _gvi(vp)
                        v = Video(
                            folder_id=folder.id,
                            filename=os.path.basename(vp),
                            filepath=vp,
                            duration=info["duration"],
                            file_size=info.get("file_size", 0),
                        )
                        session.add(v)
                session.flush()

                _state["current"]["phase"] = "face"
                face_results, actor_map = _engine.process_folder(
                    folder.name, video_paths=face_videos, skip_uniform=True
                )
                # 创建/更新演员记录
                actor_id_map: dict[int, int] = {}
                for label, info in actor_map.items():
                    existing = session.query(Actor).filter(Actor.name == info["name"]).first()
                    if existing is None:
                        actor = Actor(
                            name=info["name"],
                            face_encoding=info["sample_embedding"].tobytes()
                            if info.get("sample_embedding") is not None else None,
                        )
                        session.add(actor)
                        session.flush()
                        # 保存人脸裁剪图作为头像
                        avatar_crop = info.get("avatar_crop")
                        if avatar_crop is not None and avatar_crop.size > 0:
                            avatar_dir = os.path.join(_engine.preview_dir, "..", "avatars")
                            os.makedirs(avatar_dir, exist_ok=True)
                            avatar_path = os.path.join(avatar_dir, f"{actor.id}.jpg")
                            cv2.imwrite(avatar_path, avatar_crop)
                            actor.avatar_path = avatar_path
                        actor_id_map[label] = actor.id
                    else:
                        actor_id_map[label] = existing.id

                # 创建 FolderActor 关联
                for video_path, candidates in face_results.items():
                    video = session.query(Video).filter(Video.filepath == video_path).first()
                    if not video:
                        continue
                    actor_counts: dict[int, int] = {}
                    for c in candidates:
                        if c.type == "face_closeup" and c.face_embedding is not None:
                            actor_id, sim = _find_matching_actor(c.face_embedding, actor_map, actor_id_map, session)
                            if actor_id:
                                actor_counts[actor_id] = actor_counts.get(actor_id, 0) + 1
                                # 已确认演员：保存嵌入为参考供后续比对
                                if sim > 0.8:
                                    actor = session.query(Actor).get(actor_id)
                                    if actor and not actor.name.startswith("演员"):
                                        _save_actor_references(actor_id, [c.face_embedding], session)
                    for actor_id, count in actor_counts.items():
                        fa = session.query(FolderActor).filter(
                            FolderActor.folder_id == folder.id,
                            FolderActor.actor_id == actor_id,
                        ).first()
                        if fa:
                            fa.appearance_count = max(fa.appearance_count, count)
                        else:
                            session.add(FolderActor(
                                folder_id=folder.id, actor_id=actor_id, appearance_count=count
                            ))
                # 清理无文件夹关联的演员
                for actor_id in actor_id_map.values():
                    has_folder = session.query(FolderActor).filter(
                        FolderActor.actor_id == actor_id
                    ).first()
                    if not has_folder:
                        actor = session.query(Actor).get(actor_id)
                        if actor:
                            if actor.avatar_path and os.path.isfile(actor.avatar_path):
                                os.remove(actor.avatar_path)
                            session.delete(actor)
                session.commit()
        except ScanCancelled:
            session.rollback()
            _engine.cleanup()
            raise

    # Uniform 渲染管线（仅新视频）
    if new_videos and not skip_uniform:
        _state["current"]["phase"] = "uniform"
        try:
            uniform_results, _ = _engine.process_folder(folder.name, video_paths=new_videos, force_uniform=True)
        except ScanCancelled:
            session.rollback()
            _engine.cleanup()
            raise

        first_uniform_preview_id = None
        total_videos = len(uniform_results)
        processed = 0

        for video_path, candidates in uniform_results.items():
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
            print(f"[Engine] {os.path.basename(video_path)}: {processed}/{total_videos} done in {time.time() - t0:.1f}s")
    elif not face_plugin:
        # 无 face 插件且无新视频
        pass


def _find_matching_actor(embedding, actor_map, actor_id_map, session):
    """根据 embedding 匹配最相似的已确认演员（ActorReference），其次匹配当前扫描的新候选演员（actor_map）。
    返回 (actor_id, confidence) 或 (None, 0)。"""
    import numpy as np
    if embedding is None:
        return None, 0

    flat = embedding.flatten()
    norm_e = np.linalg.norm(flat) + 1e-8

    # 1. 优先匹配已确认演员（有 ActorReference 的）
    from models import ActorReference
    refs = session.query(ActorReference).all()
    best_actor = None
    best_sim = -1.0
    for ref in refs:
        ref_vec = np.frombuffer(ref.embedding, dtype=np.float32)
        sim = np.dot(flat, ref_vec) / (norm_e * (np.linalg.norm(ref_vec) + 1e-8))
        if sim > best_sim:
            best_sim = sim
            best_actor = ref.actor_id

    if best_sim > 0.8:
        return best_actor, best_sim

    # 2. 回退匹配当前扫描的 DBSCAN 候选演员
    for label, info in actor_map.items():
        sample = info.get("sample_embedding")
        if sample is None:
            continue
        sim = np.dot(flat, sample.flatten()) / (norm_e * (np.linalg.norm(sample) + 1e-8))
        if sim > best_sim:
            best_sim = sim
            best_actor = actor_id_map.get(label)

    threshold = 0.75
    return (best_actor, best_sim) if best_sim > threshold else (None, best_sim)


def _save_actor_references(actor_id, embeddings, session):
    """为已确认演员保存参考嵌入（最多 20 条）。"""
    import numpy as np
    from models import ActorReference
    existing = session.query(ActorReference).filter(
        ActorReference.actor_id == actor_id
    ).count()
    if existing >= 20:
        return
    for emb in embeddings[:20 - existing]:
        normed = emb.flatten()
        normed = normed / (np.linalg.norm(normed) + 1e-8)
        session.add(ActorReference(actor_id=actor_id, embedding=normed.astype(np.float32).tobytes()))


# 启动扫描工作线程
_worker = threading.Thread(target=_scan_worker, daemon=True)
_worker.start()
