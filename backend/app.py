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
from api.actors import actors_bp
from api.config import config_bp
from config import load_config, get_config

# 隐藏 API 请求日志，只显示警告和错误
logging.getLogger("werkzeug").setLevel(logging.WARNING)


def startup_cleanup():
    """启动时迁移 DB + 清理无效记录。"""
    engine = get_engine()
    session = get_session()
    try:
        # DB 迁移：确保 avatar_path 列存在
        from sqlalchemy import text
        try:
            session.execute(text("ALTER TABLE actors ADD COLUMN avatar_path VARCHAR"))
            session.commit()
            print("[Migration] Added avatar_path column")
        except Exception:
            session.rollback()

        # 加载配置获取路径
        config = get_config()
        video_root = os.path.normpath(config["paths"]["video_root"])

        from models import Folder, Video, Preview, Actor, VideoActor
        from sqlalchemy import func

        # 1. 清理不存在的视频文件记录
        stale_videos = session.query(Video).all()
        for v in stale_videos:
            if not os.path.isfile(v.filepath):
                print(f"[Cleanup] Removing stale video: {v.filepath}")
                session.delete(v)

        # 2. 清理不存在的文件夹记录
        stale_folders = session.query(Folder).all()
        for f in stale_folders:
            if not os.path.isdir(f.path):
                print(f"[Cleanup] Removing stale folder: {f.path}")
                session.delete(f)

        # 3. 清理孤立的预览图文件（数据库中无记录的 .previews 文件夹）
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
                    # 如果文件夹为空，删除
                    if not os.listdir(item_path):
                        os.rmdir(item_path)

        # 4. 清理无关联视频的演员
        actors_with_videos = session.query(VideoActor.actor_id).distinct().subquery()
        session.query(Actor).filter(
            Actor.id.notin_(session.query(actors_with_videos.c.actor_id))
        ).delete(synchronize_session=False)

        # 清理无 FolderActor 关联的孤儿演员
        from models import FolderActor
        actors_with_folders = session.query(FolderActor.actor_id).distinct().subquery()
        session.query(Actor).filter(
            Actor.id.notin_(session.query(actors_with_folders.c.actor_id))
        ).delete(synchronize_session=False)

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
    app.register_blueprint(actors_bp, url_prefix="/api")
    app.register_blueprint(config_bp, url_prefix="/api")

    # 启动时加载配置
    load_config()

    # 启动时清理
    startup_cleanup()

    # 生产模式：托管前端静态文件
    @app.route("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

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
