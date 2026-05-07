"""
LR180 等距柱状投影 ↔ 平面视角（rectilinear）转换。

半球图坐标：单眼 180° equirectangular
  - 水平：0°~180°（左→右），对应图像宽度
  - 垂直：0°~180°（上→下），对应图像高度
  - 正前方 = (yaw=90°, pitch=90°)

输入可以是 LR180 原始帧（左右并排），自动分离取左眼/右眼半球。
"""

import cv2
import numpy as np

# 预计算映射表缓存：((h, w, out_w, out_h, yaw, pitch, fov),) → (map_x, map_y)
_RECTILINEAR_MAP_CACHE: dict[tuple, tuple[np.ndarray, np.ndarray]] = {}


def _get_or_build_remap_maps(h, w, out_w, out_h, yaw, pitch, fov):
    cache_key = (h, w, out_w, out_h, round(yaw, 1), round(pitch, 1), round(fov, 1))
    cached = _RECTILINEAR_MAP_CACHE.get(cache_key)
    if cached is not None:
        return cached

    yaw_rad = np.deg2rad(yaw)
    pitch_rad = np.deg2rad(pitch)
    fov_rad = np.deg2rad(fov)

    xs, ys = np.meshgrid(np.arange(out_w), np.arange(out_h))
    xc = xs - out_w / 2.0
    yc = ys - out_h / 2.0
    focal = out_w / (2.0 * np.tan(fov_rad / 2.0))

    dx = xc
    dy = -yc
    dz = np.full_like(xc, focal)
    norm = np.sqrt(dx**2 + dy**2 + dz**2)
    dx /= norm
    dy /= norm
    dz /= norm

    cos_y = np.cos(yaw_rad - np.pi / 2)
    sin_y = np.sin(yaw_rad - np.pi / 2)
    rx = dx * cos_y + dz * sin_y
    ry = dy
    rz = -dx * sin_y + dz * cos_y

    cos_p = np.cos(pitch_rad - np.pi / 2)
    sin_p = np.sin(pitch_rad - np.pi / 2)
    rx_final = rx
    ry_final = ry * cos_p - rz * sin_p
    rz_final = ry * sin_p + rz * cos_p

    theta = np.arctan2(rx_final, rz_final)
    phi = np.arcsin(np.clip(ry_final, -1.0, 1.0))

    map_x = ((theta + np.pi / 2) / np.pi * w).astype(np.float32)
    map_y = ((np.pi / 2 - phi) / np.pi * h).astype(np.float32)

    _RECTILINEAR_MAP_CACHE[cache_key] = (map_x, map_y)
    return map_x, map_y


def split_lr180(lr180_frame: np.ndarray) -> np.ndarray:
    """从 LR180 帧中提取左眼半球图（左半部分）。"""
    h, w = lr180_frame.shape[:2]
    return lr180_frame[:, :w // 2]


def equirect_to_rectilinear(
    hemisphere: np.ndarray,
    out_size: tuple[int, int] = (640, 640),
    yaw: float = 90.0,
    pitch: float = 90.0,
    fov: float = 100.0,
) -> np.ndarray:
    """
    将 180° equirectangular 半球图转换为平面视角（rectilinear）。
    映射表自动缓存，相同 (尺寸, 角度) 参数复用。
    """
    h, w = hemisphere.shape[:2]
    out_w, out_h = out_size
    map_x, map_y = _get_or_build_remap_maps(h, w, out_w, out_h, yaw, pitch, fov)
    return cv2.remap(hemisphere, map_x, map_y, cv2.INTER_LINEAR)


def pixel_to_angles(px: float, py: float, img_w: int, img_h: int) -> tuple[float, float]:
    """半球图像素坐标 → (yaw, pitch) 角度。"""
    yaw = (px / img_w) * 180.0
    pitch = (py / img_h) * 180.0
    return yaw, pitch


def angles_to_pixel(yaw: float, pitch: float, img_w: int, img_h: int) -> tuple[float, float]:
    """(yaw, pitch) 角度 → 半球图像素坐标。"""
    px = (yaw / 180.0) * img_w
    py = (pitch / 180.0) * img_h
    return px, py
