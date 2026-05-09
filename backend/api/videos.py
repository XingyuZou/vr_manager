"""视频 API。"""

from flask import Blueprint, jsonify
from db import get_session
from models import Video, Preview
import os
from core.logger import get
log = get(__name__)

videos_bp = Blueprint("videos", __name__)


@videos_bp.route("/videos/<int:video_id>", methods=["GET"])
def get_video(video_id):
    """获取视频详情 + 所有预览图（按类型分组）。"""
    session = get_session()
    try:
        video = session.query(Video).get(video_id)
        if not video:
            return jsonify({"error": "Video not found"}), 404

        previews = session.query(Preview).filter(
            Preview.video_id == video_id
        ).order_by(Preview.type, Preview.timestamp).all()

        previews_data = []
        for p in previews:
            previews_data.append({
                "id": p.id,
                "type": p.type,
                "timestamp": p.timestamp,
                "image_path": p.image_path,
                "yaw": p.yaw,
                "pitch": p.pitch,
                "fov": p.fov,
                "plugin_name": p.plugin_name,
            })

        # 按类型分组
        previews_by_type = {}
        for p in previews_data:
            t = p["type"]
            if t not in previews_by_type:
                previews_by_type[t] = []
            previews_by_type[t].append(p)

        return jsonify({
            "id": video.id,
            "filename": video.filename,
            "filepath": video.filepath,
            "duration": video.duration,
            "file_size": video.file_size,
            "previews": previews_data,
            "previews_by_type": previews_by_type,
        })
    finally:
        session.close()


@videos_bp.route("/videos/<int:video_id>", methods=["DELETE"])
def delete_video(video_id):
    """删除单个视频（NAS 源文件 + 预览图 + 数据库）。"""
    session = get_session()
    try:
        video = session.query(Video).get(video_id)
        if not video:
            return jsonify({"error": "Video not found"}), 404

        filepath = video.filepath

        # 安全校验：路径在 video_root 内
        from core.engine import Engine
        engine = Engine()
        video_root = os.path.normpath(engine.video_root)
        filepath_norm = os.path.normpath(filepath)
        if not filepath_norm.startswith(video_root):
            return jsonify({"error": "Path safety check failed"}), 403

        # 删除数据库记录（preview cascade 自动删除）
        session.delete(video)
        session.commit()

        # 删除 NAS 源文件
        if os.path.isfile(filepath_norm):
            os.remove(filepath_norm)

        return jsonify({"ok": True})
    finally:
        session.close()
