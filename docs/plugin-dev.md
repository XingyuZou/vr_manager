# 预览图插件开发指南

## 概述

预览图插件通过统一的接口扩展缩略图生成逻辑。每个插件分析半球图帧，返回候选帧列表，引擎负责最终渲染。

## 快速开始

### 1. 目录结构

```
plugins/
└── my_plugin/
    ├── __init__.py
    └── plugin.py       # 必须：包含一个继承 PreviewPlugin 的类
```

### 2. 最小可用插件

```python
# plugins/my_plugin/plugin.py
from plugins.base import PreviewPlugin
from core.candidate import FrameCandidate

class MyPlugin(PreviewPlugin):
    name = "my_plugin"
    display_name = "我的插件"
    version = "1.0.0"
    requires_gpu = False

    def score_frame(self, hemisphere, frame_index, video_duration):
        # hemisphere: numpy array (H, W, 3) BGR, 180° equirectangular 单眼半球图
        # 返回候选帧列表
        return [FrameCandidate(
            type="my_type",           # 类型标签（需在 config.yaml 中配置配额）
            confidence=0.8,           # 0.0~1.0 置信度
            frame_index=frame_index,
            timestamp=frame_index * 2,  # 可覆盖，建议用实际时间戳
            yaw=90.0,                 # 水平视角 0°~180°，90°=正前
            pitch=90.0,               # 垂直视角 0°~180°，90°=水平
            fov=100.0,                # 视野角度
        )]
```

### 3. 配置配额

在 `config.yaml` 中添加你的插件类型：

```yaml
preview:
  quotas:
    uniform: 4
    my_type: 2   # 新增
```

## 接口详解

### PreviewPlugin 基类

| 成员 | 说明 |
|------|------|
| `name: str` | 唯一标识，用于配额匹配和数据库记录 |
| `display_name: str` | 在日志/UI 中显示的名称 |
| `version: str` | 版本号 |
| `requires_gpu: bool` | 是否需要 GPU，用于提示用户 |

### 生命周期

- `on_load(context)` — 插件加载时调用。`context` 包含：
  - `gpu_enabled` (bool)
  - `detect_size` (tuple: width, height) — 当前帧的检测分辨率
  - `config` (dict) — 完整配置
- `on_unload()` — 插件卸载时调用

### score_frame()

```python
def score_frame(
    self,
    hemisphere: np.ndarray,  # 半球图 (H, W, 3), uint8 BGR
    frame_index: int,        # 从 0 开始的帧序号
    video_duration: float,   # 视频总时长（秒）
) -> list[FrameCandidate]:
```

**重要**：`hemisphere` 是原始 180° equirectangular 图像，**不是**平面视角。插件需要在完整半球上检测目标。

### FrameCandidate 字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `type` | str | 类型标签，必须与 config.yaml 中的配额 key 匹配 |
| `confidence` | float | 0.0~1.0 置信度，引擎按此排序择优 |
| `frame_index` | int | 帧序号 |
| `timestamp` | float | 视频内时间戳（秒） |
| `yaw` | float | 水平视角中心 0°~180°，**90°=正前方** |
| `pitch` | float | 垂直视角中心 0°~180°，**90°=水平** |
| `fov` | float | 渲染视野角度（人脸特写 60-70°，普通 100°） |
| `bbox` | tuple\|None | 半球图上的 (x, y, w, h) 边界框（可选） |
| `face_embedding` | np.ndarray\|None | 人脸特征向量（face 插件专用） |
| `metadata` | dict | 自定义附加数据 |

## 坐标系统

半球图为 180° equirectangular 投影：

```
    0°(左)          yaw →        180°(右)
  0° ┌─────────────────────────────┐
  ↑  │                             │
pitch│         * 正前方             │
  ↓  │      (yaw=90, pitch=90)     │
180° └─────────────────────────────┘
       图像宽度(pixels) → w
```

像素坐标 → 角度转换：

```python
from core.lr180 import pixel_to_angles, angles_to_pixel

yaw, pitch = pixel_to_angles(px, py, img_width, img_height)
px, py = angles_to_pixel(yaw, pitch, img_width, img_height)
```

## GPU 加速

需要 GPU 的插件设置 `requires_gpu = True`。使用 `onnxruntime-gpu` 进行推理：

```python
import onnxruntime as ort

providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
session = ort.InferenceSession("model.onnx", providers=providers)
```

2080 Ti (Turing SM75) 支持的 CUDA 版本：11.x / 12.x，确保安装匹配的 `onnxruntime-gpu` 版本。

## 安装插件

将插件文件夹复制到 `backend/plugins/` 目录下即可。引擎启动时自动发现并加载。

插件加载规则：
1. 扫描 `plugins/` 下的每个子目录
2. 查找其中的 `plugin.py`
3. 加载继承 `PreviewPlugin` 的类
4. 检查插件名是否在 `config.yaml` 的 `quotas` 中（`uniform` 除外，始终加载）

## 示例：运动强度插件

```python
class MotionPlugin(PreviewPlugin):
    name = "motion"
    display_name = "运动检测"
    version = "1.0.0"
    requires_gpu = False

    def __init__(self):
        self.prev_frame = None

    def score_frame(self, hemisphere, frame_index, video_duration):
        gray = cv2.cvtColor(hemisphere, cv2.COLOR_BGR2GRAY)
        gray = cv2.resize(gray, (320, 160))  # 降采样加速

        if self.prev_frame is None:
            self.prev_frame = gray
            return []

        diff = cv2.absdiff(gray, self.prev_frame)
        motion_score = float(diff.mean()) / 255.0
        self.prev_frame = gray

        return [FrameCandidate(
            type="action",
            confidence=min(motion_score * 3, 1.0),
            frame_index=frame_index,
            timestamp=frame_index * 2,
            yaw=90.0,
            pitch=90.0,
            fov=100.0,
        )]
```
