# CLAUDE.md

VR Manager — SBS LR 180° VR 视频本地管理工具。

- **后端**: Python Flask + SQLAlchemy + SQLite (`backend/`)
- **前端**: Vue 3 + Vue Router 4 + Vite 5 + Three.js (`frontend/`)
- **Python venv**: `D:\trae_code\envs\vr_manager\`
- **Git**: 提交信息使用中文
- **回答语言**: 使用中文回复，代码和终端命令除外

## 启动命令

```bash
# 后端
source d:/trae_code/envs/vr_manager/Scripts/activate
cd backend && python app.py          # http://0.0.0.0:5000

# 前端开发/构建
cd frontend && npm run dev           # Vite 开发服务器
cd frontend && npm run build         # → ../backend/static/
```

## 架构

### 预览图生成管线

直读 MP4 stss box → 选 10 个关键帧时间戳 → 并行 ffmpeg seek → `equirect_to_rectilinear()` 渲染 1920×1080/90° FOV。

### 扫描队列

单线程 `queue.Queue` + daemon 线程（`_scan_worker`）。端点：
- `POST /api/folders/<id>/scan` — 单文件夹
- `POST /api/folders/scan` — 按名称
- `POST /api/folders/scan-all` — 全部
- `GET /api/scan/status` / `POST /api/scan/cancel`

已处理视频跳过重渲染。视频文件改名检测（时长+文件大小匹配）。

### 插件系统

`backend/plugins/<name>/plugin.py` 继承 `PreviewPlugin`。自动发现加载。

### 配置系统

- `config.example.yaml` — git 追踪（模板）
- `config.yaml` — gitignore，首次运行自动从 example 复制
- `GET/PUT /api/config` → Settings 页面

## 前端功能

- **预览图编辑**：Three.js 半球纹理 + PerspectiveCamera GPU 实时 rectilinear 投影
- **搜索排序**：实时文件夹名过滤 + 名称/日期排序（sessionStorage 持久化）
- **番号提取**：正则从文件夹名提取（`DSVR-1702-A` → `DSVR-1702`）
- **磁盘占用**：顶部栏 `shutil.disk_usage` 进度条
- **文件夹清理**：清预览功能
- **封面自适应**：卡片宽高比读取 Settings 渲染配置

## VR 相关

- SBS LR 180：`split_lr180(img)` → 左眼 180° equirect 半球
- 坐标系：yaw 0°=左、90°=正中、180°=右；pitch 0°=上、90°=水平、180°=下
- `equirect_to_rectilinear()`：`cv2.remap` 加缓存映射表。FOV 是水平视场角

## 常见坑

- **Three.js 与后端 FOV 不一致**：后端 FOV 是水平视角，`THREE.PerspectiveCamera` 是垂直视角。Lightbox.vue 中需通过 `hFovToVFov()` 转换
- **Windows 上 subprocess 编码**：`subprocess.run(text=True)` 必须显式指定 `encoding="utf-8"`，否则中文路径触发 GBK 解码错误
- **cv2.imwrite 不支持 Unicode 路径**：Windows 上用 `cv2.imencode` + Python `open()` 替代
- **Three.js SphereGeometry 参数顺序**：第 6 个是 `phiLength`（垂直），第 8 个是 `thetaLength`（水平）。半圆球需要 `thetaLength=PI` 且 `rotation.y=PI` 才能正对默认相机
- **拖拽图片交互模型**：Home/Folder 页鼠标拖拽是"拖图片"（非 FPS 摇镜头），上下左右方向与直觉一致需要 pitch/yaw 符号配合
