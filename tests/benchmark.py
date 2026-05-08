"""
可扩展性能基准测试。Stage 架构，后续可加 face_detect/clustering 等阶段。

用法:
  python tests/benchmark.py D:/assets/movie/video.mp4
  python tests/benchmark.py D:/assets/movie/video.mp4 --runs 5
"""
import sys
import os
import time
import statistics
import argparse
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


# ─── 基础架构 ───────────────────────────────────────────

@dataclass
class TimingResult:
    stage: str
    times: list[float] = field(default_factory=list)   # 每轮耗时 (ms)

    @property
    def avg(self) -> float:
        return statistics.mean(self.times) if self.times else 0

    @property
    def min(self) -> float:
        return min(self.times) if self.times else 0

    @property
    def max(self) -> float:
        return max(self.times) if self.times else 0

    @property
    def std(self) -> float:
        return statistics.stdev(self.times) if len(self.times) > 1 else 0


class BenchmarkStage(ABC):
    """单个测试阶段，子类实现 run()。"""
    name: str = ""
    enabled: bool = True

    @abstractmethod
    def run(self, engine, video_path: str, ctx: dict) -> float:
        """执行阶段，返回耗时 (ms)。ctx 可跨阶段传递数据。"""
        ...

    def setup(self, engine, video_path: str, ctx: dict) -> None:
        """运行一次前的准备工作。"""
        pass

    def teardown(self, engine, video_path: str, ctx: dict) -> None:
        """运行一次后的清理工作。"""
        pass


class Benchmark:
    """编排多个 BenchmarkStage 并汇总报告。"""

    def __init__(self, stages: list[BenchmarkStage] = None, runs: int = 3):
        self.stages = stages or []
        self.runs = runs

    def add_stage(self, stage: BenchmarkStage):
        self.stages.append(stage)

    def run(self, video_path: str) -> list[TimingResult]:
        from core.engine import Engine
        from core.video import get_video_info

        info = get_video_info(video_path)
        print(f"\nBenchmark: {os.path.basename(video_path)}")
        print(f"  Duration: {info['duration']:.0f}s | {info['width']}x{info['height']} | "
              f"{info['codec']} | {info['file_size']/1024**3:.1f}GB")
        print(f"  Runs: {self.runs}")
        print()

        engine = Engine()
        active = [s for s in self.stages if s.enabled]
        results: list[TimingResult] = [TimingResult(stage=s.name) for s in active]

        for run_i in range(self.runs):
            ctx = {}  # 每轮独立的上下文
            print(f"  Run {run_i + 1}/{self.runs}")
            for stage, result in zip(active, results):
                try:
                    stage.setup(engine, video_path, ctx)
                    elapsed = stage.run(engine, video_path, ctx)
                    result.times.append(elapsed)
                    print(f"    {stage.name:20s} {elapsed:8.0f} ms")
                except Exception as e:
                    print(f"    {stage.name:20s} ERROR: {e}")
                    result.times.append(0)
                finally:
                    stage.teardown(engine, video_path, ctx)

        self._print_report(results, info)
        return results

    def _print_report(self, results: list[TimingResult], info: dict):
        print()
        print("─" * 65)
        print(f"{'Stage':<20s} {'Min':>8s}  {'Max':>8s}  {'Avg':>8s}  {'Std':>6s}")
        print("─" * 65)
        total_avg = 0
        for r in results:
            print(f"{r.stage:<20s} {r.min:7.0f}ms {r.max:7.0f}ms {r.avg:7.0f}ms {r.std:5.0f}ms")
            total_avg += r.avg
        print("─" * 65)
        print(f"{'TOTAL (avg)':<20s} {total_avg:25.0f}ms")
        print()


# ─── 内置阶段 ────────────────────────────────────────────

class MP4ParseStage(BenchmarkStage):
    """MP4 容器解析 + 关键帧时间戳提取。"""
    name = "mp4_parse"

    def run(self, engine, video_path, ctx):
        from core.video import get_keyframe_timestamps
        t0 = time.perf_counter()
        kf_ts = get_keyframe_timestamps(video_path)
        elapsed = (time.perf_counter() - t0) * 1000
        ctx["kf_timestamps"] = kf_ts
        ctx["duration"] = ctx.get("duration") or (kf_ts[-1] + 5 if kf_ts else 0)
        return elapsed


class PickFramesStage(BenchmarkStage):
    """均匀选帧 + 首尾过滤。"""
    name = "pick_frames"

    def run(self, engine, video_path, ctx):
        from core.video import pick_evenly
        total = engine.config.get("preview", {}).get("total", 10)
        duration = ctx.get("duration", 0)
        kf_ts = ctx.get("kf_timestamps", [])

        t0 = time.perf_counter()
        if kf_ts and len(kf_ts) >= total:
            timestamps = pick_evenly(kf_ts, total)
            timestamps = [t for t in timestamps if 1.0 < t < duration - 1.0]
        else:
            gap = max(duration - 2.0, 0.5) / (total + 1)
            offset = min(1.0, duration / 2)
            timestamps = [offset + gap * (i + 1) for i in range(total)]
        elapsed = (time.perf_counter() - t0) * 1000
        ctx["timestamps"] = timestamps
        return elapsed


class FFmpegExtractStage(BenchmarkStage):
    """ffmpeg GPU seek + 解码 + pipe 传输（全分辨率）。"""
    name = "ffmpeg_extract"

    def run(self, engine, video_path, ctx):
        from core.video import extract_frames_at_timestamps
        timestamps = ctx.get("timestamps", [])
        t0 = time.perf_counter()
        frames = extract_frames_at_timestamps(video_path, timestamps, detect_size=None)
        elapsed = (time.perf_counter() - t0) * 1000
        ctx["frames"] = frames
        ctx["frame_count"] = len(frames)
        return elapsed


class RemapStage(BenchmarkStage):
    """equirect → rectilinear 投影（cv2.remap）。"""
    name = "remap"

    def run(self, engine, video_path, ctx):
        from core.lr180 import split_lr180, equirect_to_rectilinear
        import numpy as np
        frames = ctx.get("frames", [])
        if not frames:
            return 0

        view = engine.config.get("view", {})
        fov = view.get("fov", 90.0)
        render_cfg = engine.config.get("render", {})
        out_w = render_cfg.get("width", 1920)
        out_h = render_cfg.get("height", 1080)

        t0 = time.perf_counter()
        for frame, _, _ in frames:
            if frame is not None:
                hemi = split_lr180(frame)
                equirect_to_rectilinear(hemi, out_size=(out_w, out_h),
                                        yaw=90.0, pitch=90.0, fov=fov)
        return (time.perf_counter() - t0) * 1000


class EncodeStage(BenchmarkStage):
    """JPEG 编码 + 写入磁盘。"""
    name = "encode"

    def run(self, engine, video_path, ctx):
        import cv2
        import tempfile
        from core.lr180 import split_lr180, equirect_to_rectilinear
        frames = ctx.get("frames", [])
        if not frames:
            return 0

        view = engine.config.get("view", {})
        fov = view.get("fov", 90.0)
        render_cfg = engine.config.get("render", {})
        out_w = render_cfg.get("width", 1920)
        out_h = render_cfg.get("height", 1080)

        tmpdir = tempfile.mkdtemp(prefix="bench_")

        t0 = time.perf_counter()
        for i, (frame, _, ts) in enumerate(frames):
            if frame is not None:
                hemi = split_lr180(frame)
                flat = equirect_to_rectilinear(hemi, out_size=(out_w, out_h),
                                               yaw=90.0, pitch=90.0, fov=fov)
                ret, buf = cv2.imencode('.jpg', flat)
                if ret:
                    with open(os.path.join(tmpdir, f"{i:02d}.jpg"), "wb") as _f:
                        _f.write(buf.tobytes())
        elapsed = (time.perf_counter() - t0) * 1000

        # 清理临时文件
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)
        return elapsed


# ─── 预留阶段（face 插件启用后可用）──────────────────────

class FaceDetectStage(BenchmarkStage):
    """人脸检测 + 嵌入提取（需 face 插件）。"""
    name = "face_detect"
    enabled = False

    def setup(self, engine, video_path, ctx):
        self.face_plugin = engine.get_face_plugin()
        if self.face_plugin:
            self.face_plugin.reset()

    def run(self, engine, video_path, ctx):
        if not self.face_plugin:
            print("      (face plugin not loaded, skipping)")
            return 0
        frames = ctx.get("frames", [])
        if not frames:
            return 0
        import numpy as np
        from core.lr180 import split_lr180
        t0 = time.perf_counter()
        for frame, frame_idx, ts in frames:
            if frame is not None:
                hemi = split_lr180(frame)
                faces = self.face_plugin._detect_faces(hemi)
                for face in faces:
                    x, y, fw, fh = face["bbox"]
                    roi = hemi[max(0,int(y)):min(hemi.shape[0],int(y+fh)),
                               max(0,int(x)):min(hemi.shape[1],int(x+fw))]
                    if roi.size > 0:
                        self.face_plugin._extract_embedding(roi)
        return (time.perf_counter() - t0) * 1000


class ClusteringStage(BenchmarkStage):
    """DBSCAN 演员聚类（需 face 插件）。"""
    name = "clustering"
    enabled = False

    def setup(self, engine, video_path, ctx):
        self.face_plugin = engine.get_face_plugin()

    def run(self, engine, video_path, ctx):
        if not self.face_plugin:
            print("      (face plugin not loaded, skipping)")
            return 0
        t0 = time.perf_counter()
        clusters = self.face_plugin.cluster_actors()
        elapsed = (time.perf_counter() - t0) * 1000
        ctx["actor_count"] = len(clusters)
        return elapsed


# ─── 默认阶段组合 ────────────────────────────────────────

def default_stages() -> list[BenchmarkStage]:
    return [
        MP4ParseStage(),
        PickFramesStage(),
        FFmpegExtractStage(),
        RemapStage(),
        EncodeStage(),
        FaceDetectStage(),   # enabled=False，预留
        ClusteringStage(),   # enabled=False，预留
    ]


# ─── 入口 ────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="VR Manager performance benchmark")
    parser.add_argument("video", help="Path to test video file")
    parser.add_argument("--runs", type=int, default=3, help="Number of runs (default: 3)")
    parser.add_argument("--stage", type=str, help="Comma-separated stage names to run (default: all enabled)")
    args = parser.parse_args()

    video_path = args.video
    if not os.path.isfile(video_path):
        print(f"Error: file not found: {video_path}")
        sys.exit(1)

    stages = default_stages()
    if args.stage:
        names = set(args.stage.split(","))
        for s in stages:
            s.enabled = s.name in names

    bench = Benchmark(stages=stages, runs=args.runs)
    bench.run(video_path)


if __name__ == "__main__":
    main()
