"""Flask 应用入口。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, send_from_directory
from flask_cors import CORS

import logging
from db import get_session, get_engine
from api.folders import folders_bp
from api.videos import videos_bp
from api.previews import previews_bp
from api.config import config_bp
from config import load_config, get_config

# 隐藏 API 请求日志
logging.getLogger("werkzeug").setLevel(logging.WARNING)


def startup_cleanup():
    """启动时迁移 DB + 清理无效记录。"""
    engine = get_engine()
    session = get_session()
    try:
        from sqlalchemy import text
        migrations = [
            "ALTER TABLE folders ADD COLUMN video_code VARCHAR",
            "ALTER TABLE folders ADD COLUMN stash_meta TEXT",
        ]
        for m in migrations:
            try:
                session.execute(text(m))
                session.commit()
            except Exception:
                session.rollback()

        config = get_config()
        video_root = os.path.normpath(config["paths"]["video_root"])

        from models import Folder, Video

        # 清理不存在的视频文件记录
        stale_videos = session.query(Video).all()
        for v in stale_videos:
            if not os.path.isfile(v.filepath):
                print(f"[Cleanup] Removing stale video: {v.filepath}")
                session.delete(v)

        # 清理不存在的文件夹记录
        stale_folders = session.query(Folder).all()
        for f in stale_folders:
            if not os.path.isdir(f.path):
                print(f"[Cleanup] Removing stale folder: {f.path}")
                session.delete(f)

        # 清理孤立的预览图文件
        preview_dir = config["paths"]["preview_dir"]
        if os.path.isdir(preview_dir):
            known_dirs = set()
            for folder in session.query(Folder).all():
                for video in folder.videos:
                    known_dirs.add(
                        os.path.join(preview_dir, folder.name,
                                     os.path.splitext(video.filename)[0])
                    )

            for item in os.listdir(preview_dir):
                item_path = os.path.join(preview_dir, item)
                if os.path.isdir(item_path):
                    for sub in os.listdir(item_path):
                        sub_path = os.path.join(item_path, sub)
                        if os.path.isdir(sub_path) and sub_path not in known_dirs:
                            import shutil
                            print(f"[Cleanup] Removing orphan previews: {sub_path}")
                            shutil.rmtree(sub_path, ignore_errors=True)
                    if not os.listdir(item_path):
                        os.rmdir(item_path)

        # 清理孤立的 metadata 封面（无对应文件夹的番号封面）
        from api.folders import extract_video_code
        meta_dir = os.path.join(os.path.dirname(preview_dir), "metadata")
        covers_dir = os.path.join(meta_dir, "covers")
        if os.path.isdir(covers_dir):
            known_codes = set()
            for folder in session.query(Folder).all():
                code = folder.video_code or extract_video_code(folder.name)
                if code:
                    known_codes.add(code)
            for fname in os.listdir(covers_dir):
                code = os.path.splitext(fname)[0]
                if code not in known_codes:
                    orphan = os.path.join(covers_dir, fname)
                    print(f"[Cleanup] Removing orphan cover: {orphan}")
                    os.remove(orphan)

        session.commit()
        print("[Cleanup] Startup cleanup completed.")
    except Exception as e:
        print(f"[Cleanup] Error during startup cleanup: {e}")
        session.rollback()
    finally:
        session.close()


def create_app():
    app = Flask(__name__, static_folder="static", static_url_path="")
    CORS(app)

    app.register_blueprint(folders_bp, url_prefix="/api")
    app.register_blueprint(videos_bp, url_prefix="/api")
    app.register_blueprint(previews_bp, url_prefix="/api")
    app.register_blueprint(config_bp, url_prefix="/api")

    load_config()
    startup_cleanup()

    @app.route("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.route("/metadata/<path:path>")
    def serve_metadata(path):
        config = get_config()
        meta_dir = os.path.join(os.path.dirname(config["paths"]["preview_dir"]), "metadata")
        return send_from_directory(meta_dir, path)

    @app.route("/<path:path>")
    def static_files(path):
        file_path = os.path.join(app.static_folder, path)
        if os.path.exists(file_path):
            return send_from_directory(app.static_folder, path)
        return send_from_directory(app.static_folder, "index.html")

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host="0.0.0.0", port=5000, debug=True)
