from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text, Boolean
from sqlalchemy.orm import declarative_base, relationship
from datetime import datetime, timezone

Base = declarative_base()


class Folder(Base):
    __tablename__ = "folders"

    id = Column(Integer, primary_key=True)
    path = Column(String, unique=True, nullable=False)
    name = Column(String, nullable=False)
    cover_image = Column(String, nullable=True)
    video_code = Column(String, nullable=True)
    stash_meta = Column(Text, nullable=True)
    video_type = Column(String, nullable=True)  # lr180 / 2d / None=自动检测
    video_type_manual = Column(Boolean, default=False)  # True=用户手动指定
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    videos = relationship("Video", back_populates="folder", cascade="all, delete-orphan")
    folder_actors = relationship("FolderActor", back_populates="folder", cascade="all, delete-orphan")


class Video(Base):
    __tablename__ = "videos"

    id = Column(Integer, primary_key=True)
    folder_id = Column(Integer, ForeignKey("folders.id"), nullable=False)
    filename = Column(String, nullable=False)
    filepath = Column(String, unique=True, nullable=False)
    duration = Column(Float, default=0)
    file_size = Column(Integer, default=0)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    folder = relationship("Folder", back_populates="videos")
    previews = relationship("Preview", back_populates="video", cascade="all, delete-orphan")


class Preview(Base):
    __tablename__ = "previews"

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=False)
    type = Column(String, nullable=False)
    timestamp = Column(Float, nullable=False)
    image_path = Column(String, nullable=False)
    yaw = Column(Float, default=90.0)
    pitch = Column(Float, default=90.0)
    fov = Column(Float, default=100.0)
    plugin_name = Column(String, nullable=False)

    video = relationship("Video", back_populates="previews")


class Actor(Base):
    __tablename__ = "actors"

    uuid = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    aliases = Column(Text, nullable=True)
    avatar_path = Column(String, nullable=True)

    folder_actors = relationship("FolderActor", back_populates="actor", cascade="all, delete-orphan")


class FolderActor(Base):
    __tablename__ = "folder_actors"

    id = Column(Integer, primary_key=True)
    folder_id = Column(Integer, ForeignKey("folders.id"), nullable=False)
    actor_uuid = Column(String, ForeignKey("actors.uuid"), nullable=False)

    folder = relationship("Folder", back_populates="folder_actors")
    actor = relationship("Actor", back_populates="folder_actors")
