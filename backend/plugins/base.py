"""
预览图插件基类。所有插件必须继承 PreviewPlugin 并实现 score_frame()。
"""

from abc import ABC, abstractmethod
import numpy as np
from core.candidate import FrameCandidate


class PreviewPlugin(ABC):
    """所有预览图插件必须实现的接口。"""

    name: str = "__base__"
    display_name: str = "Base Plugin"
    version: str = "0.1.0"
    requires_gpu: bool = False

    def on_load(self, context: dict) -> None:
        """
        插件加载时调用。
        context 包含:
          - gpu_enabled: bool
          - detect_size: (width, height)
          - config: 完整配置字典
        """
        self.context = context

    def on_unload(self) -> None:
        """插件卸载时调用。"""
        pass

    @abstractmethod
    def score_frame(
        self,
        hemisphere: np.ndarray,
        frame_index: int,
        video_duration: float,
    ) -> list[FrameCandidate]:
        """
        对一帧半球图评分，返回候选列表。

        Args:
            hemisphere: 单眼 180° equirectangular 图像 (H, W, 3) BGR
            frame_index: 帧序号
            video_duration: 视频总时长（秒）

        Returns:
            FrameCandidate 列表（可能为空）
        """
        ...
