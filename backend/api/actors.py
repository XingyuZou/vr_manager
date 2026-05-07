"""演员管理 API。"""

import os
from flask import Blueprint, jsonify, request, send_file
from db import get_session
from models import Actor, VideoActor, Video, Preview, Folder
from sqlalchemy import func

actors_bp = Blueprint("actors", __name__)


@actors_bp.route("/actors", methods=["GET"])
def list_actors():
    """获取所有演员列表（含出现视频数、头像）。"""
    session = get_session()
    try:
        actors = session.query(Actor).order_by(Actor.name).all()
        result = []
        for a in actors:
            video_count = session.query(func.count(VideoActor.video_id.distinct())).filter(
                VideoActor.actor_id == a.id
            ).scalar()
            result.append({
                "id": a.id,
                "name": a.name,
                "video_count": video_count,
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


@actors_bp.route("/actors/<int:actor_id>/videos", methods=["GET"])
def get_actor_videos(actor_id):
    """获取演员出现的所有视频（含预览图）。"""
    session = get_session()
    try:
        actor = session.query(Actor).get(actor_id)
        if not actor:
            return jsonify({"error": "Actor not found"}), 404

        vas = session.query(VideoActor).filter(
            VideoActor.actor_id == actor_id
        ).all()

        videos_data = []
        for va in vas:
            video = session.query(Video).get(va.video_id)
            if not video:
                continue
            folder = session.query(Folder).get(video.folder_id)
            previews = session.query(Preview).filter(
                Preview.video_id == video.id
            ).order_by(Preview.type, Preview.timestamp).all()
            videos_data.append({
                "id": video.id,
                "filename": video.filename,
                "duration": video.duration,
                "folder_name": folder.name if folder else "",
                "preview_count": len(previews),
                "previews": [{
                    "id": p.id, "type": p.type, "timestamp": p.timestamp,
                    "yaw": p.yaw, "pitch": p.pitch, "fov": p.fov,
                } for p in previews],
            })

        return jsonify({
            "actor": {"id": actor.id, "name": actor.name},
            "videos": videos_data,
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

        if "name" in data:
            actor.name = data["name"]

        if "merge_ids" in data:
            for merge_id in data["merge_ids"]:
                if merge_id == actor_id:
                    continue
                other = session.query(Actor).get(merge_id)
                if other:
                    for va in other.video_actors:
                        existing = session.query(VideoActor).filter(
                            VideoActor.video_id == va.video_id,
                            VideoActor.actor_id == actor_id,
                        ).first()
                        if existing:
                            existing.appearance_count += va.appearance_count
                        else:
                            va.actor_id = actor_id
                            session.add(va)
                    session.delete(other)

        session.commit()
        return jsonify({"ok": True})
    finally:
        session.close()
