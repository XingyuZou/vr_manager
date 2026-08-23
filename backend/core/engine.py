"""
预览图生成引擎：协调 FFmpeg 流式解码 + 插件评分 + 精选 + 最终渲染。
"""

import os
import cv2

from core.candidate import FrameCandidate
from core.video import extract_frames_at_timestamps, get_video_info, get_keyframe_timestamps, pick_evenly
from core.lr180 import split_lr180, equirect_to_rectilinear
from plugins.base import PreviewPlugin
from core.logger import get
log = get(__name__)


class ScanCancelled(Exception):
    """扫描被用户取消。"""
    pass


class Engine:
    def __init__(self, config_path: str = None):
        from config import get_config
        self.config = get_config()

        self.video_root = self.config["paths"]["video_root"]
        self.preview_dir = self.config["paths"]["preview_dir"]
        self.frame_interval = self.config.get("frame_interval", 2)
        self.detect_size = (
            self.config.get("detect_width", 2048),
            self.config.get("detect_height", 1024),
        )
        self.gpu_enabled = self.config.get("gpu", {}).get("enabled", True)
        self._cancel_check = lambda: False
        self._phase_callback = None

        self.plugins: list[PreviewPlugin] = []
        self._load_plugins()

    def _load_plugins(self):
        """自动发现并加载 plugins/ 目录下的所有插件。"""
        plugins_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "plugins")
        quotas = self.config.get("preview", {}).get("quotas", {})

        self.plugins.clear()

        for item in sorted(os.listdir(plugins_dir)):
            item_path = os.path.join(plugins_dir, item)
            if not os.path.isdir(item_path) or item.startswith("_"):
                continue

            plugin_file = os.path.join(item_path, "plugin.py")
            if not os.path.exists(plugin_file):
                continue

            import importlib.util
            spec = importlib.util.spec_from_file_location(f"plugins.{item}", plugin_file)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            for attr_name in dir(module):
                attr = getattr(module, attr_name)
                if (isinstance(attr, type) and
                        issubclass(attr, PreviewPlugin) and
                        attr is not PreviewPlugin):
                    plugin_name = getattr(attr, "name", "")
                    if plugin_name not in quotas and plugin_name != "uniform":
                        continue

                    plugin = attr()
                    plugin.on_load({
                        "gpu_enabled": self.gpu_enabled,
                        "detect_size": self.detect_size,
                        "config": self.config,
                    })
                    self.plugins.append(plugin)
                    log.info(f"[Engine] Loaded plugin: {plugin.display_name} (v{plugin.version})")

        log.info(f"[Engine] {len(self.plugins)} plugins loaded, quotas: {quotas}")

    def scan_folder(self, folder_path: str) -> list[str]:
        """扫描文件夹，返回视频文件列表。"""
        video_exts = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".m4v"}
        videos = []
        full_path = os.path.join(self.video_root, folder_path)
        if not os.path.isdir(full_path):
            return videos

        for f in sorted(os.listdir(full_path)):
            ext = os.path.splitext(f)[1].lower()
            if ext in video_exts:
                videos.append(os.path.join(full_path, f))
        return videos

    def process_video(self, video_path: str) -> list[FrameCandidate]:
        info = get_video_info(video_path)
        duration = info["duration"]
        if duration <= 0:
            log.info(f"[Engine] Cannot get duration for: {video_path}")
            return []

        total = self.config.get("preview", {}).get("total", 10)

        kf_ts = get_keyframe_timestamps(video_path)
        if kf_ts and len(kf_ts) >= total:
            timestamps = pick_evenly(kf_ts, total)
            timestamps = [t for t in timestamps if 1.0 < t < duration - 1.0]
            if len(timestamps) < total:
                extra_ts = pick_evenly(kf_ts, total * 2)
                extra_ts = [t for t in extra_ts if 1.0 < t < duration - 1.0]
                timestamps = extra_ts[:total]
            if len(timestamps) < total:
                gap = max(duration - 2.0, 0.5) / (total + 1)
                offset = min(1.0, duration / 2)
                timestamps = [offset + gap * (i + 1) for i in range(total)]
        else:
            gap = max(duration - 2.0, 0.5) / (total + 1)
            offset = min(1.0, duration / 2)
            timestamps = [offset + gap * (i + 1) for i in range(total)]

        view = self.config.get("view", {})
        default_fov = view.get("fov", 100.0)
        candidates = []
        for i, ts in enumerate(timestamps):
            candidates.append(FrameCandidate(
                type="uniform", confidence=1.0,
                frame_index=i, timestamp=ts,
                yaw=90.0, pitch=90.0, fov=default_fov,
            ))
        log.info(f"[Engine] {os.path.basename(video_path)}: "
              f"{total} candidates @ keyframes")
        return candidates

    def render_previews(
        self, video_path: str, candidates: list[FrameCandidate], output_dir: str,
        video_type: str = "lr180",
    ) -> list[dict]:
        """批量提取全分辨率帧 + 按各自 yaw/pitch/fov 渲染平面图。

        video_type:
          - "lr180": 取左眼半球 → equirect 投影
          - "2d": 全帧直接缩放（普通视频）
        """
        import time as _time
        _t_total = _time.perf_counter()
        os.makedirs(output_dir, exist_ok=True)

        if not candidates:
            return []

        render_cfg = self.config.get("render", {})
        out_size = (render_cfg.get("width", 1920), render_cfg.get("height", 1080))

        timestamps = sorted(set(c.timestamp for c in candidates))
        name = os.path.basename(video_path)
        _t0 = _time.perf_counter()
        log.info(f"[Engine]   Extracting {len(timestamps)} frames from {name}...")
        ts_to_frame = {}
        frames = extract_frames_at_timestamps(video_path, timestamps, detect_size=None)
        _t_extract = _time.perf_counter() - _t0
        log.info(f"[Engine]   Extracted {len(frames)} frames in {_t_extract:.1f}s")
        for frame, _, ts in frames:
            ts_to_frame[ts] = frame

        _t_remap = 0.0
        _t_write = 0.0
        results = []
        for i, c in enumerate(candidates):
            full_frame = ts_to_frame.get(c.timestamp)
            if full_frame is None:
                continue
            _t2 = _time.perf_counter()
            if video_type == "2d":
                # 2D 视频：全帧直接缩放，跳过投影变换
                flat = cv2.resize(full_frame, out_size, interpolation=cv2.INTER_AREA)
            else:
                hemisphere = split_lr180(full_frame)
                flat = equirect_to_rectilinear(
                    hemisphere,
                    out_size=out_size,
                    yaw=c.yaw,
                    pitch=c.pitch,
                    fov=c.fov,
                )
            _t_remap += _time.perf_counter() - _t2
            filename = f"{c.type}_{i:02d}_t{c.timestamp:.0f}s.jpg"
            image_path = os.path.join(output_dir, filename)
            _t2 = _time.perf_counter()
            ret, buf = cv2.imencode(os.path.splitext(image_path)[1], flat)
            if ret:
                with open(image_path, "wb") as _f:
                    _f.write(buf.tobytes())
            _t_write += _time.perf_counter() - _t2
            results.append({
                "type": c.type,
                "timestamp": c.timestamp,
                "image_path": image_path,
                "yaw": c.yaw,
                "pitch": c.pitch,
                "fov": c.fov,
                "plugin_name": "uniform",
            })

        n = len(results)
        _t_total = _time.perf_counter() - _t_total
        log.info(f"[Engine]   Render done: extract={_t_extract:.1f}s, "
              f"remap={_t_remap:.1f}s ({_t_remap/n*1000:.0f}ms/frame), "
              f"imwrite={_t_write:.1f}s ({_t_write/n*1000:.0f}ms/frame), "
              f"total={_t_total:.1f}s")
        return results

    def set_cancel_check(self, checker):
        self._cancel_check = checker

    def set_phase_callback(self, callback):
        self._phase_callback = callback

    def _update_phase(self, phase: str, progress: str = ""):
        if self._phase_callback:
            try:
                self._phase_callback(phase, progress)
            except Exception:
                pass

    def _is_cancelled(self) -> bool:
        return self._cancel_check()

    def process_folder(self, folder_name: str, video_paths: list[str] = None) -> list:
        """处理整个文件夹的所有视频，返回 (video_path, candidates) 列表。"""
        video_files = video_paths if video_paths is not None else self.scan_folder(folder_name)
        all_results = []

        processed = 0
        for vf in video_files:
            if self._is_cancelled():
                log.info(f"[Engine] Scan cancelled")
                raise ScanCancelled()
            try:
                self._update_phase("uniform", f"{processed + 1}/{len(video_files)}")
                candidates = self.process_video(vf)
                all_results.append((vf, candidates))
                processed += 1
            except ScanCancelled:
                raise
            except Exception as e:
                log.error(f"[Engine] Error processing {vf}: {e}")

        return all_results

