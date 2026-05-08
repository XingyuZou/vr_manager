from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, LargeBinary
from sqlalchemy.orm import declarative_base, relationship
from datetime import datetime, timezone

Base = declarative_base()


class Folder(Base):
    __tablename__ = "folders"

    id = Column(Integer, primary_key=True)
    path = Column(String, unique=True, nullable=False)
    name = Column(String, nullable=False)
    cover_image = Column(String, nullable=True)
    video_code = Column(String, nullable=True)  # 番号（如 DSVR-1702）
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
    video_actors = relationship("VideoActor", back_populates="video", cascade="all, delete-orphan")
    video_actors = relationship("VideoActor", back_populates="video", cascade="all, delete-orphan")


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
    actor_id = Column(Integer, ForeignKey("actors.id"), nullable=True)

    video = relationship("Video", back_populates="previews")
    actor = relationship("Actor", back_populates="previews")


class Actor(Base):
    __tablename__ = "actors"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    face_encoding = Column(LargeBinary, nullable=True)
    avatar_path = Column(String, nullable=True)

    previews = relationship("Preview", back_populates="actor")
    video_actors = relationship("VideoActor", back_populates="actor", cascade="all, delete-orphan")
    folder_actors = relationship("FolderActor", back_populates="actor", cascade="all, delete-orphan")
    references = relationship("ActorReference", back_populates="actor", cascade="all, delete-orphan")


class VideoActor(Base):
    __tablename__ = "video_actors"

    id = Column(Integer, primary_key=True)
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=False)
    actor_id = Column(Integer, ForeignKey("actors.id"), nullable=False)
    appearance_count = Column(Integer, default=1)

    video = relationship("Video", back_populates="video_actors")
    actor = relationship("Actor", back_populates="video_actors")


class FolderActor(Base):
    __tablename__ = "folder_actors"

    id = Column(Integer, primary_key=True)
    folder_id = Column(Integer, ForeignKey("folders.id"), nullable=False)
    actor_id = Column(Integer, ForeignKey("actors.id"), nullable=False)
    appearance_count = Column(Integer, default=1)

    folder = relationship("Folder", back_populates="folder_actors")
    actor = relationship("Actor", back_populates="folder_actors")


class ActorReference(Base):
    """演员的多张参考嵌入（用于比对匹配）。"""
    __tablename__ = "actor_references"

    id = Column(Integer, primary_key=True)
    actor_id = Column(Integer, ForeignKey("actors.id"), nullable=False)
    embedding = Column(LargeBinary, nullable=False)

    actor = relationship("Actor", back_populates="references")
