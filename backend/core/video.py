"""
视频解码与流式抽帧。优先使用 NVDEC GPU 硬解，失败自动回退 CPU。
帧数据通过 pipe 流入 Python 内存，不写入磁盘。
"""

import os
import subprocess
import sys
import numpy as np
import cv2


_video_info_cache: dict[str, dict] = {}


def get_video_info(filepath: str) -> dict:
    """使用 ffprobe 获取视频信息（带缓存）。"""
    if filepath in _video_info_cache:
        return _video_info_cache[filepath]

    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", filepath
    ]
    import json
    result = subprocess.run(cmd, capture_output=True, text=True)
    info = json.loads(result.stdout)

    video_stream = None
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            video_stream = s
            break

    duration = float(info.get("format", {}).get("duration", 0))
    width = int(video_stream.get("width", 0)) if video_stream else 0
    height = int(video_stream.get("height", 0)) if video_stream else 0

    result = {
        "duration": duration,
        "width": width,
        "height": height,
        "codec": video_stream.get("codec_name", "") if video_stream else "",
        "file_size": int(info.get("format", {}).get("size", 0)),
    }
    _video_info_cache[filepath] = result
    return result


# 编码 → cuvid 解码器映射
_CUVID_DECODERS = {
    "hevc": "hevc_cuvid",
    "h264": "h264_cuvid",
    "av1": "av1_cuvid",
    "vp9": "vp9_cuvid",
    "vp8": "vp8_cuvid",
    "mpeg4": "mpeg4_cuvid",
    "mpeg2video": "mpeg2_cuvid",
    "mpeg1video": "mpeg1_cuvid",
    "mjpeg": "mjpeg_cuvid",
    "vc1": "vc1_cuvid",
}


def _decode_with_ffmpeg(filepath: str, fps: float, use_gpu: bool,
                        scale: tuple[int, int] | None = None):
    info = get_video_info(filepath)
    width = info["width"]
    height = info["height"]
    codec = info.get("codec", "")
    if width == 0 or height == 0:
        return None, 0, 0, "Cannot get video dimensions"

    # 输出分辨率：若指定 scale 则用 scale 后的尺寸
    out_w = scale[0] if scale else width
    out_h = scale[1] if scale else height

    if use_gpu:
        cuvid = _CUVID_DECODERS.get(codec)
        if cuvid:
            # GPU: cuvid解码 → fps筛选 → scale(可选) → 下载 → BGR
            vf = f"fps={fps}"
            if scale:
                vf += f",scale={out_w}:{out_h}"
            vf += ",hwdownload,format=nv12"
            args = [
                "ffmpeg",
                "-hwaccel", "cuda",
                "-hwaccel_output_format", "cuda",
                "-c:v", cuvid,
                "-i", filepath,
                "-vf", vf,
                "-pix_fmt", "bgr24",
                "-f", "rawvideo",
                "-"
            ]
        else:
            return None, 0, 0, f"No cuvid decoder for codec '{codec}'"
    else:
        vf = f"fps={fps}"
        if scale:
            vf += f",scale={out_w}:{out_h}"
        args = [
            "ffmpeg",
            "-i", filepath,
            "-vf", vf,
            "-pix_fmt", "bgr24",
            "-f", "rawvideo",
            "-"
        ]

    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    ret = proc.poll()
    if ret is not None:
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        return None, 0, 0, stderr

    return proc, out_w, out_h, None


def stream_frames(filepath: str, interval: float = 2.0,
                  detect_size: tuple[int, int] | None = None):
    """
    流式解码视频，按间隔采样帧。优先 GPU，失败回退 CPU。
    若指定 detect_size，缩放由 ffmpeg GPU 侧完成，pipe 只传小图。

    Yields:
        (frame_ndarray, frame_index, timestamp_seconds)
    """
    info = get_video_info(filepath)
    if info["duration"] == 0:
        print(f"[Video] Cannot read video info: {filepath}")
        return

    fps = 1.0 / interval

    codec = info.get("codec", "?")
    # 先尝试 GPU
    proc, width, height, err = _decode_with_ffmpeg(filepath, fps, use_gpu=True, scale=detect_size)
    if proc is None:
        if err:
            print(f"[Video] GPU({codec}): {err[:200]}")
            print(f"[Video] Falling back to CPU...")
        proc, width, height, err = _decode_with_ffmpeg(filepath, fps, use_gpu=False, scale=detect_size)
        if proc is None:
            print(f"[Video] CPU also failed: {err[:200] if err else 'unknown'}")
            return
    else:
        print(f"[Video] Stream decode ({codec}): {width}x{height}")

    raw_frame_size = width * height * 3
    frame_index = 0

    try:
        while True:
            raw = proc.stdout.read(raw_frame_size)
            if len(raw) < raw_frame_size:
                break

            frame = np.frombuffer(raw, dtype=np.uint8).reshape((height, width, 3))
            timestamp = frame_index * interval

            yield frame, frame_index, timestamp
            frame_index += 1

    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    if frame_index == 0:
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        if stderr:
            print(f"[Video] No frames decoded. FFmpeg: {stderr[:500]}")
        else:
            print(f"[Video] No frames decoded from {filepath}")


def _seek_single_frame(filepath, ts, cuvid, out_w, out_h, raw_size, detect_size):
    """提取单帧（供 ThreadPoolExecutor 并行调用）。"""
    import time as _time
    _t0 = _time.perf_counter()
    if cuvid:
        args = ["ffmpeg", "-ss", str(ts), "-c:v", cuvid, "-i", filepath]
        if detect_size:
            args += ["-vf", f"scale={out_w}:{out_h}"]
    else:
        args = ["ffmpeg", "-ss", str(ts), "-i", filepath]
        if detect_size:
            args += ["-vf", f"scale={out_w}:{out_h}"]
    args += ["-vframes", "1", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]

    try:
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        raw = proc.stdout.read(raw_size)
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        raw = b""
    _t_cuvid = _time.perf_counter() - _t0
    if len(raw) >= raw_size:
        if _t_cuvid > 1.0:
            print(f"[Video]   ts={ts:.0f}s: cuvid ok ({_t_cuvid:.1f}s)")
        return (np.frombuffer(raw, dtype=np.uint8).reshape((out_h, out_w, 3)), ts)

    # cuvid 对非标 HEVC 码流可能失败，去掉 -c:v 让 ffmpeg 自动选解码器重试
    if cuvid:
        args = ["ffmpeg", "-ss", str(ts), "-i", filepath]
        if detect_size:
            args += ["-vf", f"scale={out_w}:{out_h}"]
        args += ["-vframes", "1", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
        try:
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            raw = proc.stdout.read(raw_size)
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            return None
        _t_fallback = _time.perf_counter() - _t0
        if len(raw) >= raw_size:
            print(f"[Video]   ts={ts:.0f}s: cuvid failed ({_t_cuvid:.2f}s), fallback ok ({_t_fallback:.2f}s)")
            return (np.frombuffer(raw, dtype=np.uint8).reshape((out_h, out_w, 3)), ts)
        print(f"[Video]   ts={ts:.0f}s: cuvid failed ({_t_cuvid:.2f}s), fallback also failed ({_t_fallback:.2f}s)")
    return None


def extract_frames_at_timestamps(
    filepath: str,
    timestamps: list[float],
    detect_size: tuple[int, int] | None = None,
) -> list[tuple[np.ndarray, int, float]]:
    """
    在指定时间戳列表提取帧。并行 seek，GPU 解码。

    Returns:
        [(frame_ndarray, frame_index, timestamp_seconds), ...]
    """
    if not timestamps:
        return []

    info = get_video_info(filepath)
    width = info["width"]
    height = info["height"]
    codec = info.get("codec", "")
    if width == 0 or height == 0:
        return []

    cuvid = _CUVID_DECODERS.get(codec)
    out_w, out_h = detect_size if detect_size else (width, height)
    raw_size = out_w * out_h * 3

    sorted_ts = sorted(timestamps)

    import time as _time
    from concurrent.futures import ThreadPoolExecutor, as_completed
    # 8K HEVC HDD 上单路串行最快，避免 IO/GPU 争抢
    max_workers = 1 if cuvid else 6

    _t_total = _time.perf_counter()
    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {
            ex.submit(_seek_single_frame, filepath, ts, cuvid, out_w, out_h, raw_size, detect_size): (i, ts)
            for i, ts in enumerate(sorted_ts)
        }
        for f in as_completed(futures):
            i, ts = futures[f]
            r = f.result()
            if r is not None:
                frame, _ = r
                results.append((frame, i, ts))

    # 按 index 排序恢复原始顺序
    results.sort(key=lambda x: x[1])
    _t_total = _time.perf_counter() - _t_total
    print(f"[Video]   Total {len(timestamps)} frames in {_t_total:.1f}s "
          f"({_t_total/len(timestamps):.1f}s/frame avg, {max_workers} workers)")

    out = results
    if len(out) < len(timestamps):
        print(f"[Video] Extracted {len(out)}/{len(timestamps)} frames from {os.path.basename(filepath)}")
    return out


def _read_mp4_keyframes(filepath: str) -> list[float] | None:
    """直接解析 MP4 容器获取关键帧时间戳（只读 stss+stts，几 KB）。"""
    import struct

    def _read_box(f, target: bytes, start: int, end: int) -> tuple[int, int] | None:
        """在 [start, end) 范围内查找指定 box，返回 (offset, size)。"""
        pos = start
        while pos + 8 <= end:
            f.seek(pos)
            raw = f.read(8)
            if len(raw) < 8:
                break
            size, typ = struct.unpack(">I4s", raw)
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
            elif size == 0:
                size = end - pos
            if size < 8:
                break
            if typ == target:
                return pos, int(size)
            pos += int(size)
        return None

    try:
        with open(filepath, "rb") as f:
            f.seek(0, os.SEEK_END)
            file_size = f.tell()

            # 1. 找 moov box — 尾搜（99% 的 MP4 在末尾），遇 fragmented 再全扫
            moov = None
            TAIL = 1_000_000
            search_start = max(0, file_size - TAIL)
            f.seek(search_start)
            tail_data = f.read(min(TAIL, file_size - search_start))
            idx = tail_data.rfind(b'moov')
            if idx >= 8:
                candidate = search_start + idx - 4
                f.seek(candidate)
                header = f.read(8)
                if len(header) == 8:
                    sz = struct.unpack(">I", header[:4])[0]
                    if header[4:] == b'moov' and sz >= 8 and candidate + sz <= file_size:
                        moov = (candidate, sz)
            if moov is None:
                moov = _read_box(f, b"moov", 0, file_size)
            if moov is None:
                return None
            moov_start, moov_size = moov

            # 2. moov → trak → mdia → minf → stbl
            trak = _read_box(f, b"trak", moov_start + 8, moov_start + moov_size)
            if trak is None:
                return None
            trak_start, trak_size = trak

            mdia = _read_box(f, b"mdia", trak_start + 8, trak_start + trak_size)
            if mdia is None:
                return None
            mdia_start, mdia_size = mdia

            # mdhd: 获取 timescale
            mdhd = _read_box(f, b"mdhd", mdia_start + 8, mdia_start + mdia_size)
            timescale = 1
            if mdhd:
                f.seek(mdhd[0] + 8)
                ver = f.read(1)[0]
                # mdhd box layout (after 8-byte header):
                #   ver(1)+flags(3) + creation(4|8) + modification(4|8) + timescale(4)
                offset = 20 if ver == 0 else 28
                f.seek(mdhd[0] + offset)
                timescale = struct.unpack(">I", f.read(4))[0]

            minf = _read_box(f, b"minf", mdia_start + 8, mdia_start + mdia_size)
            if minf is None:
                return None
            minf_start, minf_size = minf

            stbl = _read_box(f, b"stbl", minf_start + 8, minf_start + minf_size)
            if stbl is None:
                return None
            stbl_start, stbl_size = stbl

            # 3. stss: 关键帧索引
            stss = _read_box(f, b"stss", stbl_start + 8, stbl_start + stbl_size)
            if stss is None:
                return None
            f.seek(stss[0] + 12)
            entry_count = struct.unpack(">I", f.read(4))[0]
            keyframe_indices = set()
            for _ in range(entry_count):
                idx = struct.unpack(">I", f.read(4))[0]
                keyframe_indices.add(idx)

            # 4. stts: 时间戳映射
            stts_box = _read_box(f, b"stts", stbl_start + 8, stbl_start + stbl_size)
            if stts_box is None:
                return None
            f.seek(stts_box[0] + 12)
            entry_count = struct.unpack(">I", f.read(4))[0]
            stts_entries = []
            for _ in range(entry_count):
                count, delta = struct.unpack(">II", f.read(8))
                stts_entries.append((count, delta))

            # 5. 计算关键帧时间戳（避免逐样本遍历）
            sorted_kfs = sorted(keyframe_indices)
            timestamps = []
            sample_idx = 1
            cum_time = 0.0
            kf_pos = 0

            for count, delta in stts_entries:
                cnt = int(count)
                end_sample = sample_idx + cnt
                # 处理落在此 stts 段内的所有关键帧
                while kf_pos < len(sorted_kfs) and sorted_kfs[kf_pos] < end_sample:
                    kf_sample = sorted_kfs[kf_pos]
                    timestamps.append((cum_time + (kf_sample - sample_idx) * delta) / timescale)
                    kf_pos += 1
                cum_time += cnt * delta
                sample_idx = end_sample

            return timestamps if timestamps else None

    except Exception:
        return None


def get_keyframe_timestamps(filepath: str) -> list[float]:
    """获取关键帧时间戳，优先直读 MP4 容器，回退 ffprobe。"""
    ext = os.path.splitext(filepath)[1].lower()
    if ext in (".mp4", ".mov", ".m4v"):
        result = _read_mp4_keyframes(filepath)
        if result:
            return result

    # 回退: ffprobe
    cmd = [
        "ffprobe", "-v", "quiet",
        "-select_streams", "v:0",
        "-show_entries", "packet=pts_time,flags",
        "-of", "csv=p=0",
        filepath
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    timestamps = []
    for line in result.stdout.strip().split("\n"):
        parts = line.split(",")
        if len(parts) >= 2 and "K" in parts[1]:
            try:
                timestamps.append(float(parts[0]))
            except ValueError:
                continue
    return timestamps


def pick_evenly(items: list[float], n: int) -> list[float]:
    """从有序列表中均匀选取 n 个元素。"""
    if len(items) <= n:
        return items
    step = (len(items) - 1) / (n - 1) if n > 1 else 0
    return [items[int(round(i * step))] for i in range(n)]


def extract_single_frame(filepath: str, timestamp: float) -> np.ndarray | None:
    """从视频提取单帧（全分辨率），用于最终渲染。复用批量函数。"""
    frames = extract_frames_at_timestamps(filepath, [timestamp], detect_size=None)
    return frames[0][0] if frames else None


def is_blurry(frame: np.ndarray, threshold: float = 50.0) -> bool:
    """Laplacian 方差模糊检测。阈值降低以适应 VR 半球图。"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()
    return laplacian_var < threshold

