"""配置 API：读取和更新应用配置。"""

from flask import Blueprint, request, jsonify
from config import get_config, update_config

config_bp = Blueprint("config", __name__)


@config_bp.route("/config", methods=["GET"])
def get_config_api():
    return jsonify(get_config())


@config_bp.route("/config", methods=["PUT"])
def update_config_api():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "No data provided"}), 400
    allowed = {"paths", "preview", "view", "gpu", "sample", "render", "detect_width", "detect_height", "face_scan"}
    filtered = {k: v for k, v in data.items() if k in allowed}
    if not filtered:
        return jsonify({"error": "No valid config keys"}), 400
    try:
        update_config(filtered)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
