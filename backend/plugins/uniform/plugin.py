"""
uniform 插件：均匀时间采样 + 多角度覆盖。
每一帧生成多个视角的候选（正中、左、右、上、下），避免所有缩略图同一角度。
"""

import numpy as np
import cv2
from plugins.base import PreviewPlugin
from core.candidate import FrameCandidate
from core.logger import get
log = get(__name__)


class UniformPlugin(PreviewPlugin):
    name = "uniform"
    display_name = "均匀采样"
    version = "2.0.0"
    requires_gpu = False

    def on_load(self, context: dict) -> None:
        super().on_load(context)
        view = context.get("config", {}).get("view", {})
        self.default_fov = view.get("fov", 100.0)

    def score_frame(
        self,
        hemisphere: np.ndarray,
        frame_index: int,
        video_duration: float,
    ) -> list[FrameCandidate]:
        gray = cv2.cvtColor(hemisphere, cv2.COLOR_BGR2GRAY)
        quality = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        confidence = min(quality / 500.0, 1.0)

        timestamp = frame_index * self.context.get("config", {}).get("frame_interval", 2)

        angles = [
            (90, 90, 1.0),    # 正中
        ]

        candidates = []
        for yaw, pitch, angle_conf in angles:
            candidates.append(FrameCandidate(
                type="uniform",
                confidence=confidence * angle_conf,
                frame_index=frame_index,
                timestamp=timestamp,
                yaw=float(yaw),
                pitch=float(pitch),
                fov=self.default_fov,
            ))
        return candidates
