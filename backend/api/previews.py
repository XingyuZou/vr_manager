"""预览图 API。"""

from flask import Blueprint, send_file, jsonify
from db import get_session
from models import Preview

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
