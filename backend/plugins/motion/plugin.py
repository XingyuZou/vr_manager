"""
motion 插件：运动强度检测（精彩时刻）。
检测相邻帧之间的运动变化，高运动强度的帧标记为 "精彩时刻"。
"""

import cv2
import numpy as np
from plugins.base import PreviewPlugin
from core.candidate import FrameCandidate
from core.logger import get
log = get(__name__)


class MotionPlugin(PreviewPlugin):
    name = "action"
    display_name = "精彩时刻检测"
    version = "1.0.0"
    requires_gpu = False

    def on_load(self, context: dict) -> None:
        super().on_load(context)
        view = context.get("config", {}).get("view", {})
        self.default_yaw = view.get("yaw", 90.0)
        self.default_pitch = view.get("pitch", 90.0)
        self.default_fov = view.get("fov", 100.0)
        self.prev_gray = None

    def score_frame(
        self,
        hemisphere: np.ndarray,
        frame_index: int,
        video_duration: float,
    ) -> list[FrameCandidate]:
        gray = cv2.cvtColor(hemisphere, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (320, 160))

        if self.prev_gray is None:
            self.prev_gray = gray
            return []

        diff = cv2.absdiff(gray, self.prev_gray)
        motion_score = float(diff.mean()) / 255.0
        self.prev_gray = gray

        timestamp = frame_index * self.context.get("config", {}).get("frame_interval", 2)

        return [FrameCandidate(
            type="action",
            confidence=min(motion_score * 3.0, 1.0),
            frame_index=frame_index,
            timestamp=timestamp,
            yaw=self.default_yaw,
            pitch=self.default_pitch,
            fov=self.default_fov,
        )]
