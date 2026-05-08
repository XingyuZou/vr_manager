"""预览图 API。"""

import os
from flask import Blueprint, send_file, jsonify, request, Response
from db import get_session
from models import Preview
from config import get_config
import cv2

previews_bp = Blueprint("previews", __name__)


@previews_bp.route("/previews/<int:preview_id>/image", methods=["GET"])
def get_preview_image(preview_id):
    """直接返回预览图文件。"""
    session = get_session()
    try:
        preview = session.query(Preview).get(preview_id)
        if not preview:
            return jsonify({"error": "Preview not found"}), 404

        return send_file(preview.image_path, mimetype="image/jpeg")
    finally:
        session.close()


@previews_bp.route("/previews/<int:preview_id>/hemisphere", methods=["GET"])
def get_hemisphere(preview_id):
    """提取预览对应时间戳的单眼半球图，返回 JPEG 及当前 yaw/pitch/fov。"""
    session = get_session()
    try:
        preview = session.query(Preview).get(preview_id)
        if not preview:
            return jsonify({"error": "Preview not found"}), 404

        video = preview.video
        if not video:
            return jsonify({"error": "Video not found"}), 404

        from core.video import extract_frames_at_timestamps
        from core.lr180 import split_lr180

        frames = extract_frames_at_timestamps(video.filepath, [preview.timestamp], detect_size=None)
        if not frames:
            return jsonify({"error": "Failed to extract frame"}), 500

        hemi = split_lr180(frames[0][0])
        ret, buf = cv2.imencode('.jpg', hemi, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ret:
            return jsonify({"error": "Failed to encode hemisphere"}), 500

        resp = Response(buf.tobytes(), mimetype="image/jpeg")
        resp.headers["X-Yaw"] = str(preview.yaw)
        resp.headers["X-Pitch"] = str(preview.pitch)
        resp.headers["X-Fov"] = str(preview.fov)
        return resp
    finally:
        session.close()


@previews_bp.route("/previews/<int:preview_id>/re-render", methods=["POST"])
def re_render_preview(preview_id):
    """用新的 yaw/pitch/fov 重新渲染并覆盖预览图。"""
    session = get_session()
    try:
        preview = session.query(Preview).get(preview_id)
        if not preview:
            return jsonify({"error": "Preview not found"}), 404

        data = request.get_json()
        if not data:
            return jsonify({"error": "Invalid JSON"}), 400

        yaw = float(data.get("yaw", preview.yaw))
        pitch = float(data.get("pitch", preview.pitch))
        fov = float(data.get("fov", preview.fov))

        video = preview.video
        if not video:
            return jsonify({"error": "Video not found"}), 404

        from core.video import extract_frames_at_timestamps
        from core.lr180 import split_lr180, equirect_to_rectilinear

        frames = extract_frames_at_timestamps(video.filepath, [preview.timestamp], detect_size=None)
        if not frames:
            return jsonify({"error": "Failed to extract frame"}), 500

        hemi = split_lr180(frames[0][0])
        config = get_config()
        render_cfg = config.get("render", {})
        out_w = render_cfg.get("width", 1920)
        out_h = render_cfg.get("height", 1080)
        flat = equirect_to_rectilinear(hemi, out_size=(out_w, out_h), yaw=yaw, pitch=pitch, fov=fov)

        ret, buf = cv2.imencode(os.path.splitext(preview.image_path)[1], flat)
        if ret:
            with open(preview.image_path, "wb") as _f:
                _f.write(buf.tobytes())

        preview.yaw = yaw
        preview.pitch = pitch
        preview.fov = fov
        session.commit()

        return jsonify({"ok": True})
    finally:
        session.close()
