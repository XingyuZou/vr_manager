from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text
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
    stash_meta = Column(Text, nullable=True)  # JSON: StashDB 元数据
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))

    videos = relationship("Video", back_populates="folder", cascade="all, delete-orphan")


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
