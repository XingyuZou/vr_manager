"""Flask 应用入口。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, send_from_directory
from flask_cors import CORS

import logging
from core.logger import get
log = get(__name__)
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
            "ALTER TABLE folders ADD COLUMN video_type VARCHAR",
            "ALTER TABLE folders ADD COLUMN video_type_manual BOOLEAN",
            ("CREATE TABLE IF NOT EXISTS actors ("
             "uuid TEXT PRIMARY KEY, "
             "name TEXT NOT NULL, "
             "aliases TEXT, "
             "avatar_path TEXT)"),
            ("CREATE TABLE IF NOT EXISTS folder_actors ("
             "id INTEGER PRIMARY KEY AUTOINCREMENT, "
             "folder_id INTEGER NOT NULL REFERENCES folders(id), "
             "actor_uuid TEXT NOT NULL REFERENCES actors(uuid))"),
            ("CREATE TABLE IF NOT EXISTS dir_covers ("
              "path TEXT PRIMARY KEY, "
              "cover_preview_id INTEGER NOT NULL, "
              "updated_at DATETIME)"),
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
                log.info(f"[Cleanup] Removing stale video: {v.filepath}")
                session.delete(v)

        # 清理不存在的文件夹记录
        stale_folders = session.query(Folder).all()
        for f in stale_folders:
            if not os.path.isdir(f.path):
                log.info(f"[Cleanup] Removing stale folder: {f.path}")
                session.delete(f)

        # 清理孤立的预览图文件（递归，支持多级文件夹）
        preview_dir = config["paths"]["preview_dir"]
        if os.path.isdir(preview_dir):
            from api.folders import _rel_of_folder, _preview_component
            preview_dir_norm = os.path.normpath(preview_dir)
            known_dirs = set()
            for folder in session.query(Folder).all():
                rel = _rel_of_folder(folder)
                for video in folder.videos:
                    known_dirs.add(os.path.normpath(
                        os.path.join(preview_dir, rel,
                                     _preview_component(video.filename,
                                                        len(os.path.join(preview_dir, rel))))
                    ))

            # 保留已知目录及其所有祖先
            keep = set(known_dirs)
            for k in known_dirs:
                p = os.path.dirname(k)
                while p and p != preview_dir_norm:
                    keep.add(p)
                    p = os.path.dirname(p)

            # 缩略图缓存目录（.thumbs）必须保留，不能当孤儿预览清理
            thumbs_dir = os.path.join(preview_dir_norm, ".thumbs")
            if os.path.isdir(thumbs_dir):
                keep.add(os.path.normpath(thumbs_dir))

            all_dirs = []
            for dirpath, _dirnames, _filenames in os.walk(preview_dir):
                all_dirs.append(os.path.normpath(dirpath))

            # 从深到浅删除未知目录
            import shutil
            for d in sorted(all_dirs, key=lambda x: x.count(os.sep), reverse=True):
                if d == preview_dir_norm or d in keep:
                    continue
                log.info(f"[Cleanup] Removing orphan previews: {d}")
                shutil.rmtree(d, ignore_errors=True)

            # 清理被删空后残留的空目录
            for dirpath, _dirnames, _filenames in os.walk(preview_dir, topdown=False):
                try:
                    if dirpath != preview_dir_norm and os.path.basename(dirpath) == ".thumbs":
                        continue
                    if dirpath != preview_dir_norm and not os.listdir(dirpath):
                        os.rmdir(dirpath)
                except OSError:
                    pass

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
                    log.info(f"[Cleanup] Removing orphan cover: {orphan}")
                    os.remove(orphan)

        # 清理孤儿演员（无任何 FolderActor 关联）
        from models import Actor, FolderActor
        linked = set(r[0] for r in session.query(FolderActor.actor_uuid).distinct().all())
        orphan_actors = session.query(Actor).filter(Actor.uuid.notin_(linked)).all() if linked else session.query(Actor).all()
        for a in orphan_actors:
            if a.avatar_path and os.path.isfile(a.avatar_path):
                os.remove(a.avatar_path)
            session.delete(a)
        if orphan_actors:
            log.info(f"[Cleanup] Removed {len(orphan_actors)} orphan actors")

        # 清理孤立的演员头像文件
        avatars_dir = os.path.join(meta_dir, "avatars")
        if os.path.isdir(avatars_dir):
            known_uuids = set(a.uuid for a in session.query(Actor).all())
            for fname in os.listdir(avatars_dir):
                uuid = os.path.splitext(fname)[0]
                if uuid not in known_uuids:
                    orphan = os.path.join(avatars_dir, fname)
                    log.info(f"[Cleanup] Removing orphan avatar: {orphan}")
                    os.remove(orphan)

        session.commit()
        log.info("[Cleanup] Startup cleanup completed.")
    except Exception as e:
        log.error(f"[Cleanup] Error during startup cleanup: {e}")
        session.rollback()
    finally:
        session.close()


def create_app():
    from core.logger import setup
    setup()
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
