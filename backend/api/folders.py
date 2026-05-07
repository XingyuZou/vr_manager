"""电影文件夹 API。"""

from flask import Blueprint, jsonify, request
from db import get_session
from models import Folder, Video, Preview, Actor
from core.engine import Engine
from sqlalchemy import func
import os
import shutil

folders_bp = Blueprint("folders", __name__)
_engine = Engine()

# 全局扫描状态
_scan_status = {"active": False, "current": "", "progress": ""}
_cancel_flag = False


@folders_bp.route("/scan/cancel", methods=["POST"])
def cancel_scan():
    global _cancel_flag
    _cancel_flag = True
    return jsonify({"ok": True, "message": "Cancelling after current video..."})


@folders_bp.route("/scan/status", methods=["GET"])
def scan_status():
    return jsonify(_scan_status)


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


@folders_bp.route("/folders/<int:folder_id>/scan", methods=["POST"])
def scan_folder(folder_id):
    """触发扫描 + 生成预览图。"""
    global _cancel_flag, _scan_status
    _cancel_flag = False
    _engine.set_cancel_check(lambda: _cancel_flag)

    session = get_session()
    try:
        folder = session.query(Folder).get(folder_id)
        if not folder:
            return jsonify({"error": "Folder not found"}), 404

        _scan_status = {"active": True, "current": folder.name, "progress": ""}
        _run_scan(folder, session)
        session.commit()

        if _cancel_flag:
            _scan_status = {"active": False, "current": "", "progress": "cancelled"}
            return jsonify({"ok": True, "message": "Scan cancelled"})
        _scan_status = {"active": False, "current": "", "progress": "done"}
        return jsonify({"ok": True, "message": "Scan completed"})
    except Exception as e:
        _scan_status = {"active": False, "current": "", "progress": ""}
        session.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        session.close()


@folders_bp.route("/folders/scan", methods=["POST"])
def scan_folder_by_name():
    """按文件夹名触发扫描（支持未入库的文件夹）。"""
    global _cancel_flag, _scan_status
    data = request.get_json(silent=True) or {}
    folder_name = data.get("name", "").strip()
    if not folder_name:
        return jsonify({"error": "Folder name required"}), 400

    _cancel_flag = False
    _engine.set_cancel_check(lambda: _cancel_flag)

    session = get_session()
    try:
        folder_path = os.path.join(_engine.video_root, folder_name)
        if not os.path.isdir(folder_path):
            return jsonify({"error": f"Folder not found: {folder_name}"}), 404

        folder = session.query(Folder).filter(Folder.name == folder_name).first()
        if folder is None:
            folder = Folder(path=folder_path, name=folder_name)
            session.add(folder)
            session.flush()

        _scan_status = {"active": True, "current": folder.name, "progress": ""}
        _run_scan(folder, session)
        session.commit()

        if _cancel_flag:
            _scan_status = {"active": False, "current": "", "progress": "cancelled"}
            return jsonify({"ok": True, "id": folder.id, "message": "Scan cancelled"})
        _scan_status = {"active": False, "current": "", "progress": "done"}
        return jsonify({"ok": True, "id": folder.id, "message": "Scan completed"})
    except Exception as e:
        _scan_status = {"active": False, "current": "", "progress": ""}
        session.rollback()
        return jsonify({"error": str(e)}), 500
    finally:
        session.close()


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
    """启动后台扫描。"""
    global _cancel_flag, _scan_status
    if _scan_status["active"]:
        return jsonify({"ok": False, "error": "Scan already running"}), 409

    _cancel_flag = False
    _scan_status = {"active": True, "current": "", "progress": "starting"}

    import threading
    def _bg_scan():
        global _cancel_flag, _scan_status
        session = get_session()
        try:
            video_root = _engine.video_root
            if not os.path.isdir(video_root):
                _scan_status = {"active": False, "current": "", "progress": "error: video_root not found"}
                return

            entries = sorted(os.listdir(video_root))
            processed = 0

            for i, entry in enumerate(entries):
                if _cancel_flag:
                    break
                entry_path = os.path.join(video_root, entry)
                if not os.path.isdir(entry_path):
                    continue

                _scan_status = {"active": True, "current": entry, "progress": f"{i+1}/{len(entries)}"}

                folder = session.query(Folder).filter(Folder.path == entry_path).first()
                if folder is None:
                    folder = Folder(path=entry_path, name=entry)
                    session.add(folder)
                    session.flush()

                try:
                    _run_scan(folder, session)
                    session.commit()
                    processed += 1
                except Exception as e:
                    print(f"[API] Error scanning {entry}: {e}")
                    session.rollback()

            _scan_status = {"active": False, "current": "", "progress": f"done:{processed}"}
            print(f"[API] Background scan complete: {processed} folders")
        finally:
            session.close()

    threading.Thread(target=_bg_scan, daemon=True).start()
    return jsonify({"ok": True, "message": "Scan started"})


def _run_scan(folder, session):
    """扫描文件夹并生成预览图，包括演员聚类。"""
    from models import Preview, Actor, VideoActor
    import numpy as np

    video_files = _engine.scan_folder(folder.name)

    # 过滤已处理的视频，避免重复跑分析管道
    new_videos = []
    for vp in video_files:
        existing = session.query(Video).filter(Video.filepath == vp).first()
        if not existing or not existing.previews:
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

    for video_path, candidates in all_results.items():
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

    # 自动设置封面（首张 uniform 预览）
    if first_uniform_preview_id is not None and not folder.cover_image:
        folder.cover_image = str(first_uniform_preview_id)

    # 保存演员头像路径
    for actor_id, avatar_path in actor_avatar.items():
        actor = session.query(Actor).get(actor_id)
        if actor and not actor.avatar_path:
            actor.avatar_path = avatar_path

    session.commit()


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
