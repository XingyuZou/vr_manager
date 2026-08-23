"""预览图 API。"""

import os
from flask import Blueprint, send_file, jsonify, request, Response
from db import get_session
from models import Preview
from config import get_config
import cv2
import numpy as np
from core.logger import get
log = get(__name__)

previews_bp = Blueprint("previews", __name__)


def _read_image_unicode(path):
    """读取图片，兼容 Windows 中文路径（cv2.imread 不支持 Unicode 路径）。

    用 np.fromfile + cv2.imdecode 读入 BGR 数组；失败返回 None。
    """
    try:
        buf = np.fromfile(path, dtype=np.uint8)
        if buf.size == 0:
            return None
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:
        return None


@previews_bp.route("/previews/<int:preview_id>/image", methods=["GET"])
def get_preview_image(preview_id):
    """直接返回预览图文件。

    用 conditional=True 生成 ETag（基于文件 mtime+size），Cache-Control: no-cache
    强制浏览器每次重新校验（发 If-None-Match）；文件不变时返回 304（几乎无 body），
    文件变化（如 re-render 覆盖、改封面）时返回新图——避免拿旧缓存。
    """
    session = get_session()
    try:
        preview = session.query(Preview).get(preview_id)
        if not preview:
            return jsonify({"error": "Preview not found"}), 404

        # 文件缺失（被清理/路径变更/占用中）时返回 404，让前端走占位图，避免 500。
        if not os.path.isfile(preview.image_path):
            log.info(f"[Preview] image missing: {preview.image_path}")
            return jsonify({"error": "Preview image missing"}), 404

        resp = send_file(preview.image_path, mimetype="image/jpeg", conditional=True)
        # no-cache：每次都校验 ETag，文件变了就返回新图，不会用旧缓存
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
        return resp
    finally:
        session.close()


@previews_bp.route("/previews/<int:preview_id>/thumbnail", methods=["GET"])
def get_preview_thumbnail(preview_id):
    """返回预览图的缩略图（小尺寸 JPEG），供列表/封面使用。

    从 preview.image_path 读取原图，等比缩放到 max_w（默认 400）宽，质量 80。
    缩略图**落盘缓存**到 preview_dir/.thumbs/<id>_<mtime>_<size>.jpg，
    源文件不变则直接复用缓存，避免每次实时 resize（并发看图时更快）。
    缓存文件名含源文件 mtime+size，源文件变化（re-render）时新文件名自然重新生成，
    不会用到旧缩略图。ETag 基于源文件 mtime+size，no-cache 配合前端重新校验。
    """
    session = get_session()
    try:
        preview = session.query(Preview).get(preview_id)
        if not preview:
            return jsonify({"error": "Preview not found"}), 404
        if not os.path.isfile(preview.image_path):
            log.info(f"[Preview] thumb source missing: {preview.image_path}")
            return jsonify({"error": "Preview image missing"}), 404

        max_w = 400
        st = os.stat(preview.image_path)
        etag = f'"{int(st.st_mtime)}-{st.st_size}"'

        # 缓存文件名带源文件指纹，源变则自动换名（天然避免旧缓存）
        cache_dir = os.path.join(get_config()["paths"]["preview_dir"], ".thumbs")
        os.makedirs(cache_dir, exist_ok=True)
        cache_path = os.path.join(cache_dir, f"{preview_id}_{int(st.st_mtime)}_{st.st_size}.jpg")

        buf = None
        if os.path.isfile(cache_path):
            with open(cache_path, "rb") as f:
                buf = f.read()
        else:
            img = _read_image_unicode(preview.image_path)
            if img is None or img.size == 0:
                return jsonify({"error": "Failed to read preview image"}), 500
            h, w = img.shape[:2]
            if w > max_w:
                scale = max_w / float(w)
                img = cv2.resize(img, (max_w, int(h * scale)), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if not ok or buf is None:
                return jsonify({"error": "Failed to encode thumbnail"}), 500
            # 写缓存（用 cv2 编码后的 bytes），兼容目录存在性
            try:
                with open(cache_path, "wb") as f:
                    f.write(buf.tobytes())
            except OSError as e:
                log.warning(f"[Preview] thumb cache write failed: {e}")

        resp = Response(buf.tobytes() if hasattr(buf, "tobytes") else buf, mimetype="image/jpeg")
        resp.headers["ETag"] = etag
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
        # 处理 If-None-Match：若匹配则返回 304，不发 body
        inm = request.headers.get("If-None-Match")
        if inm == etag:
            return Response(status=304, headers={"ETag": etag})
        return resp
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
