"""
预览图生成引擎：协调 FFmpeg 流式解码 + 插件评分 + 精选 + 最终渲染。
"""

import os
import cv2
import numpy as np


from core.candidate import FrameCandidate
from core.video import extract_frames_at_timestamps, get_video_info, get_keyframe_timestamps, pick_evenly
from core.lr180 import split_lr180, equirect_to_rectilinear
from core.selector import select_best
from plugins.base import PreviewPlugin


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

        # 帧提取 executor 引用（用于取消时强制关闭）
        self._active_executor = None

    def _load_plugins(self):
        """自动发现并加载 plugins/ 目录下的所有插件。"""
        plugins_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "plugins")
        quotas = self.config.get("preview", {}).get("quotas", {})

        self.plugins.clear()  # 热重载时先清空旧插件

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
                        # face_closeup 由 face_scan.enabled 控制
                        face_enabled = self.config.get("face_scan", {}).get("enabled", False)
                        if plugin_name != "face_closeup" or not face_enabled:
                            continue

                    plugin = attr()
                    plugin.on_load({
                        "gpu_enabled": self.gpu_enabled,
                        "detect_size": self.detect_size,
                        "config": self.config,
                    })
                    self.plugins.append(plugin)
                    print(f"[Engine] Loaded plugin: {plugin.display_name} (v{plugin.version})")

        print(f"[Engine] {len(self.plugins)} plugins loaded, quotas: {quotas}")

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

    def process_video(self, video_path: str, force_uniform: bool = False) -> list[FrameCandidate]:
        info = get_video_info(video_path)
        duration = info["duration"]
        if duration <= 0:
            print(f"[Engine] Cannot get duration for: {video_path}")
            return []

        quotas = self.config.get("preview", {}).get("quotas", {"uniform": 10})
        total = self.config.get("preview", {}).get("total", 10)
        face_enabled = self.config.get("face_scan", {}).get("enabled", False)
        has_face = not force_uniform and face_enabled and any(
            p.name == "face_closeup" for p in self.plugins)

        if not has_face:
            # 快速路径：用 keyframe 时间戳 → 直取 I 帧，每帧解码 30-80ms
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
            print(f"[Engine] {os.path.basename(video_path)}: "
                  f"{total} candidates @ keyframes (fast path, no analysis)")
            return candidates

        # 人脸检测路径：采样 + 评分 + 精选
        sample_cfg = self.config.get("sample", {})
        density = sample_cfg.get("face_density", 3)
        num_samples = max(total, int(total * density))

        kf_ts = get_keyframe_timestamps(video_path)
        if kf_ts and len(kf_ts) >= num_samples:
            timestamps = pick_evenly(kf_ts, num_samples)
        elif duration <= num_samples:
            timestamps = [duration * (i + 1) / (num_samples + 1) for i in range(num_samples)]
        else:
            step = duration / num_samples
            timestamps = [step * (i + 0.5) for i in range(num_samples)]

        frames_data = extract_frames_at_timestamps(
            video_path, timestamps, detect_size=self.detect_size,
        )

        all_candidates: list[FrameCandidate] = []
        plugin_errors: dict[str, int] = {}
        idx_to_timestamp: dict[int, float] = {}

        for frame, frame_idx, timestamp in frames_data:
            hemisphere = split_lr180(frame)
            idx_to_timestamp[frame_idx] = timestamp

            for plugin in self.plugins:
                try:
                    candidates = plugin.score_frame(hemisphere, frame_idx, duration)
                    all_candidates.extend(candidates)
                except Exception as e:
                    plugin_errors[plugin.name] = plugin_errors.get(plugin.name, 0) + 1
                    if plugin_errors[plugin.name] == 1:
                        print(f"[Engine] Plugin '{plugin.name}' error: {e}")

        for c in all_candidates:
            if c.frame_index in idx_to_timestamp:
                c.timestamp = idx_to_timestamp[c.frame_index]

        for name, count in plugin_errors.items():
            if count > 1:
                print(f"[Engine] Plugin '{name}' had {count} errors (only first shown above)")

        # face_scan 模式下始终返回全部候选（face用于演员匹配, uniform用于渲染）
        selected = all_candidates
        print(f"[Engine] {os.path.basename(video_path)}: "
              f"{len(frames_data)} frames → {len(all_candidates)} candidates → {len(selected)} selected")

        return selected

    def render_previews(
        self, video_path: str, candidates: list[FrameCandidate], output_dir: str
    ) -> list[dict]:
        """批量提取全分辨率帧 + 按各自 yaw/pitch/fov 渲染平面图。跳过 face_closeup 类型。"""
        import time as _time
        _t_total = _time.perf_counter()
        os.makedirs(output_dir, exist_ok=True)

        if not candidates:
            return []

        # 跳过人脸候选（face_closeup quota=0 时不渲染）
        render_candidates = [c for c in candidates if not c.type.startswith("face_")]
        if not render_candidates:
            return []

        render_cfg = self.config.get("render", {})
        out_size = (render_cfg.get("width", 1920), render_cfg.get("height", 1080))

        timestamps = sorted(set(c.timestamp for c in render_candidates))
        name = os.path.basename(video_path)
        _t0 = _time.perf_counter()
        print(f"[Engine]   Extracting {len(timestamps)} frames from {name}...")
        ts_to_frame = {}
        frames = extract_frames_at_timestamps(video_path, timestamps, detect_size=None)
        _t_extract = _time.perf_counter() - _t0
        print(f"[Engine]   Extracted {len(frames)} frames in {_t_extract:.1f}s")
        for frame, _, ts in frames:
            ts_to_frame[ts] = frame

        _t_remap = 0.0
        _t_write = 0.0
        results = []
        for i, c in enumerate(render_candidates):
            full_frame = ts_to_frame.get(c.timestamp)
            if full_frame is None:
                continue
            _t2 = _time.perf_counter()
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
                "plugin_name": c.type.split("_")[0] if "_" in c.type else "uniform",
                "face_embedding": c.face_embedding,
            })

        n = len(results)
        _t_total = _time.perf_counter() - _t_total
        print(f"[Engine]   Render done: extract={_t_extract:.1f}s, "
              f"remap={_t_remap:.1f}s ({_t_remap/n*1000:.0f}ms/frame), "
              f"imwrite={_t_write:.1f}s ({_t_write/n*1000:.0f}ms/frame), "
              f"total={_t_total:.1f}s")
        return results

    def get_face_plugin(self):
        """获取已加载的 face 插件实例。"""
        for p in self.plugins:
            if p.name == "face_closeup":
                return p
        return None

    def set_cancel_check(self, checker):
        """设置取消检查回调。"""
        self._cancel_check = checker

    def set_phase_callback(self, callback):
        """设置阶段更新回调。callback(phase, progress)"""
        self._phase_callback = callback

    def _update_phase(self, phase: str, progress: str = ""):
        if self._phase_callback:
            try:
                self._phase_callback(phase, progress)
            except Exception:
                pass

    def _is_cancelled(self) -> bool:
        if hasattr(self, "_cancel_check") and self._cancel_check:
            return self._cancel_check()
        return False

    def cleanup(self):
        """取消时释放资源。"""
        face_plugin = self.get_face_plugin()
        if face_plugin:
            face_plugin.reset()
        import concurrent.futures
        if self._active_executor and isinstance(self._active_executor, concurrent.futures.ThreadPoolExecutor):
            try:
                self._active_executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._active_executor = None

    def process_folder(self, folder_name: str, video_paths: list[str] = None,
                       skip_uniform: bool = False, force_uniform: bool = False) -> dict[str, list[FrameCandidate]]:
        """
        处理整个文件夹的所有视频。

        video_paths: 可选，只处理指定的视频路径列表
        skip_uniform: True 时跳过 uniform 渲染（已处理过的视频只跑人脸）
        """
        video_files = video_paths if video_paths is not None else self.scan_folder(folder_name)
        all_results: dict[str, list[FrameCandidate]] = {}
        face_plugin = self.get_face_plugin()

        if face_plugin:
            face_plugin.reset()

        processed = 0
        for vf in video_files:
            if self._is_cancelled():
                print(f"[Engine] Scan cancelled after {len(all_results)} videos")
                raise ScanCancelled()
            try:
                progress = f"{processed + 1}/{len(video_files)}"
                if face_plugin and skip_uniform:
                    self._update_phase("face", progress)
                elif face_plugin:
                    self._update_phase("uniform", progress)
                candidates = self.process_video(vf, force_uniform=force_uniform)
                all_results[vf] = candidates
                processed += 1
            except ScanCancelled:
                raise
            except Exception as e:
                print(f"[Engine] Error processing {vf}: {e}")
                all_results[vf] = []

        # 演员聚类
        actor_map = {}
        if face_plugin and all_results:
            if self._is_cancelled():
                raise ScanCancelled()
            self._update_phase("clustering", "")
            clusters = face_plugin.cluster_actors()
            for i, cluster in enumerate(clusters):
                if cluster["count"] >= 3:
                    actor_map[i] = {
                        "name": f"演员{chr(65 + i)}",
                        "sample_embedding": cluster["sample_embedding"],
                        "avatar_crop": cluster.get("avatar_crop"),
                    }
            print(f"[Engine] Found {len(actor_map)} actors across {len(video_files)} videos")

        return all_results, actor_map
