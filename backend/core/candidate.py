from dataclasses import dataclass, field
import numpy as np


@dataclass
class FrameCandidate:
    type: str
    confidence: float
    frame_index: int
    timestamp: float
    yaw: float = 90.0
    pitch: float = 90.0
    fov: float = 100.0
    bbox: tuple | None = None
    face_embedding: np.ndarray | None = None
    metadata: dict = field(default_factory=dict)

    def __repr__(self):
        return (f"FrameCandidate(type={self.type}, conf={self.confidence:.2f}, "
                f"frame={self.frame_index}, t={self.timestamp:.1f}s)")
