r"""
单视频预览图生成测试。
用法: python tests/test_preview.py <video_path>
示例: python tests/test_preview.py D:/assets/movie/video.mp4
"""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import cv2
import numpy as np
from core.engine import Engine
from core.video import get_video_info
from db import get_session, get_engine
from models import Base


def test_uniform(engine, video_path, output_dir):
    """测试 uniform 插件：均匀采样预览图。"""
    print("\n" + "=" * 50)
    print("[Test] Uniform mode")
    print("=" * 50)

    orig_plugins = engine.plugins[:]
    engine.plugins = [p for p in engine.plugins if p.name == "uniform"]

    t0 = time.time()
    candidates = engine.process_video(video_path)
    t1 = time.time()

    uniform_dir = os.path.join(output_dir, "uniform")
    results = engine.render_previews(video_path, candidates, uniform_dir)
    t2 = time.time()

    print(f"  Process: {t1 - t0:.1f}s, Render: {t2 - t1:.1f}s")
    print(f"  Candidates: {len(candidates)}, Previews: {len(results)}")
    for r in results:
        print(f"    {r['type']} @ {r['timestamp']:.0f}s → {r['image_path']}")

    engine.plugins = orig_plugins
    return results


def test_face(engine, video_path, output_dir):
    """测试 face 插件：人脸特写预览图。"""
    print("\n" + "=" * 50)
    print("[Test] Face mode")
    print("=" * 50)

    face_plugin = engine.get_face_plugin()
    if face_plugin is None:
        print("  Face plugin not loaded - skipping")
        return []

    face_plugin.reset()

    t0 = time.time()
    candidates = engine.process_video(video_path)
    t1 = time.time()

    face_dir = os.path.join(output_dir, "face_closeup")
    results = engine.render_previews(video_path, candidates, face_dir)
    t2 = time.time()

    face_count = sum(1 for c in candidates if c.type == "face_closeup")
    print(f"  Process: {t1 - t0:.1f}s, Render: {t2 - t1:.1f}s")
    print(f"  Candidates: {len(candidates)} (face: {face_count}, uniform: {len(candidates) - face_count})")
    print(f"  Previews: {len(results)}")

    by_type = {}
    for r in results:
        t = r["type"]
        by_type.setdefault(t, []).append(r)

    for t, items in by_type.items():
        print(f"  [{t}] {len(items)} previews:")
        for r in items:
            print(f"    @ {r['timestamp']:.0f}s yaw={r['yaw']:.1f} pitch={r['pitch']:.1f} fov={r['fov']:.1f}")

    clusters = face_plugin.cluster_actors()
    print(f"  Actors found: {len(clusters)}")
    for c in clusters:
        print(f"    {c.get('label', '?')}: {c['count']} faces")

    return results


def main():
    if len(sys.argv) < 2:
        print("Usage: python tests/test_preview.py <video_path>")
        return

    video_path = sys.argv[1]
    if not os.path.isfile(video_path):
        print(f"Error: File not found: {video_path}")
        return

    folder_name = os.path.basename(os.path.dirname(video_path))
    video_name = os.path.splitext(os.path.basename(video_path))[0]
    output_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "test_output", folder_name, video_name)
    )

    print("[Test] Initializing...")
    get_engine()
    engine = Engine()

    info = get_video_info(video_path)
    print(f"[Test] Video: {os.path.basename(video_path)}")
    print(f"  Duration: {info['duration']:.0f}s ({info['duration'] / 60:.1f}min)")
    print(f"  Resolution: {info['width']}x{info['height']}")
    print(f"  Codec: {info['codec']}")
    print(f"  Size: {info['file_size'] / (1024**3):.2f}GB")
    print(f"  Output: {output_dir}")
    print(f"  Plugins: {[p.display_name for p in engine.plugins]}")

    # 1. Uniform 测试
    uniform_results = test_uniform(engine, video_path, output_dir)

    # 2. Face 测试
    face_results = []
    if engine.get_face_plugin():
        face_results = test_face(engine, video_path, output_dir)

    total = len(uniform_results) + len(face_results)
    print(f"\n[Test] Done. {total} previews → {output_dir}")


if __name__ == "__main__":
    main()
