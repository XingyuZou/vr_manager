"""预览图 API。"""

import os
from flask import Blueprint, send_file, jsonify, request, Response
from db import get_session
from models import Preview
from config import get_config
import cv2
from core.logger import get
log = get(__name__)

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
    log.info(f"[ReRender] Request for preview {preview_id}")
    session = get_session()
    try:
        preview = session.query(Preview).get(preview_id)
        if not preview:
            log.info(f"[ReRender] Preview {preview_id} not found")
            return jsonify({"error": "Preview not found"}), 404

        data = request.get_json()
        if not data:
            log.info(f"[ReRender] Invalid JSON")
            return jsonify({"error": "Invalid JSON"}), 400

        yaw = float(data.get("yaw", preview.yaw))
        pitch = float(data.get("pitch", preview.pitch))
        fov = float(data.get("fov", preview.fov))
        log.info(f"[ReRender] yaw={yaw} pitch={pitch} fov={fov}")

        video = preview.video
        if not video:
            log.info(f"[ReRender] No video for preview {preview_id}")
            return jsonify({"error": "Video not found"}), 404

        from core.video import extract_frames_at_timestamps
        from core.lr180 import split_lr180, equirect_to_rectilinear

        log.info(f"[ReRender] Extracting frame: filepath={video.filepath} ts={preview.timestamp}")
        frames = extract_frames_at_timestamps(video.filepath, [preview.timestamp], detect_size=None)
        log.info(f"[ReRender] Got {len(frames)} frames")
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
            log.info(f"[ReRender] Writing {len(buf)} bytes to {preview.image_path}")
            with open(preview.image_path, "wb") as _f:
                _f.write(buf.tobytes())
            log.info(f"[ReRender] Write OK")
        else:
            log.error(f"[ReRender] imencode failed")

        preview.yaw = yaw
        preview.pitch = pitch
        preview.fov = fov
        session.commit()
        log.info(f"[ReRender] DB updated, done")

        return jsonify({"ok": True})
    except Exception as e:
        log.error(f"[ReRender] Error: {e}")
        raise
    finally:
        session.close()
