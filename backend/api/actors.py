"""演员管理 API。"""

import os
from flask import Blueprint, jsonify, request, send_file
from db import get_session
from models import Actor, FolderActor, Folder, Video, Preview
from sqlalchemy import func

actors_bp = Blueprint("actors", __name__)


@actors_bp.route("/actors", methods=["GET"])
def list_actors():
    """获取所有演员列表（含出现文件夹数、头像）。"""
    session = get_session()
    try:
        actors = session.query(Actor).order_by(Actor.name).all()
        result = []
        for a in actors:
            folder_count = session.query(func.count(FolderActor.id)).filter(
                FolderActor.actor_id == a.id
            ).scalar()
            result.append({
                "id": a.id,
                "name": a.name,
                "folder_count": folder_count,
                "avatar_path": a.avatar_path,
            })
        return jsonify(result)
    finally:
        session.close()


@actors_bp.route("/actors/<int:actor_id>/avatar", methods=["GET"])
def get_actor_avatar(actor_id):
    """返回演员头像图片。"""
    session = get_session()
    try:
        actor = session.query(Actor).get(actor_id)
        if not actor or not actor.avatar_path or not os.path.isfile(actor.avatar_path):
            return jsonify({"error": "Avatar not found"}), 404
        return send_file(actor.avatar_path, mimetype="image/jpeg")
    finally:
        session.close()


@actors_bp.route("/actors/<int:actor_id>/folders", methods=["GET"])
def get_actor_folders(actor_id):
    """获取演员出现的所有文件夹。"""
    session = get_session()
    try:
        actor = session.query(Actor).get(actor_id)
        if not actor:
            return jsonify({"error": "Actor not found"}), 404

        fas = session.query(FolderActor).filter(
            FolderActor.actor_id == actor_id
        ).all()

        folders_data = []
        for fa in fas:
            folder = session.query(Folder).get(fa.folder_id)
            if not folder:
                continue
            video_count = session.query(func.count(Video.id)).filter(
                Video.folder_id == folder.id
            ).scalar()
            folders_data.append({
                "id": folder.id,
                "name": folder.name,
                "cover_image": folder.cover_image,
                "video_count": video_count,
                "appearance_count": fa.appearance_count,
            })

        return jsonify({
            "actor": {"id": actor.id, "name": actor.name},
            "folders": folders_data,
        })
    finally:
        session.close()


@actors_bp.route("/actors/<int:actor_id>", methods=["PUT"])
def update_actor(actor_id):
    """重命名演员或合并演员（将其他演员合并到此演员）。"""
    session = get_session()
    try:
        data = request.get_json()
        actor = session.query(Actor).get(actor_id)
        if not actor:
            return jsonify({"error": "Actor not found"}), 404

        was_pending = actor.name.startswith("演员")
        if "name" in data:
            actor.name = data["name"]

        # 首次命名：将质心嵌入存为参考，后续扫描用参考比对
        if was_pending and actor.face_encoding:
            import numpy as np
            from models import ActorReference
            emb = np.frombuffer(actor.face_encoding, dtype=np.float32)
            emb = emb / (np.linalg.norm(emb) + 1e-8)
            session.add(ActorReference(actor_id=actor.id, embedding=emb.astype(np.float32).tobytes()))

        if "merge_ids" in data:
            for merge_id in data["merge_ids"]:
                if merge_id == actor_id:
                    continue
                other = session.query(Actor).get(merge_id)
                if other:
                    for fa in other.folder_actors:
                        existing = session.query(FolderActor).filter(
                            FolderActor.folder_id == fa.folder_id,
                            FolderActor.actor_id == actor_id,
                        ).first()
                        if existing:
                            existing.appearance_count += fa.appearance_count
                        else:
                            fa.actor_id = actor_id
                            session.add(fa)
                    session.delete(other)

        session.commit()
        return jsonify({"ok": True})
    finally:
        session.close()
