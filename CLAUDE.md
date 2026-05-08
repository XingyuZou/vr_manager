# CLAUDE.md

VR Manager — SBS LR 180° VR 视频本地管理工具，带人脸识别功能。

- **后端**: Python Flask + SQLAlchemy + SQLite (`backend/`)
- **前端**: Vue 3 + Vue Router 4 + Vite 5 + Three.js (`frontend/`)
- **ML**: ONNX Runtime DirectML (GPU): YuNet 检测 + ArcFace 512 维嵌入 + HDBSCAN 聚类
- **Python venv**: `D:\trae_code\envs\vr_manager\`
- **Git**: 提交信息使用中文，根据 `git diff --stat` 和实际改动内容生成 comment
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

每条视频根据 `face_scan.enabled` 配置走两条路径之一：

**Uniform 快速路径**（人脸关闭）：直读 MP4 stss box → 选 10 个关键帧时间戳 → 无 ML 推理 → 并行 ffmpeg seek → `equirect_to_rectilinear()` 渲染 1920×1080/90° FOV。

**人脸检测路径**（人脸开启）：采样 30 帧 → 全分辨率解码 → YuNet 在 180° equirect 半球图上检测 → FOV=45° rectilinear 投影矫正畸变 → ArcFace 512 维嵌入 → HDBSCAN 聚类 + 同帧互斥约束。**不渲染人脸预览图**（只检测+聚类）。Uniform 预览照常渲染。

关键设计：已去掉 `face_closeup` 配额，改用 `face_scan.enabled` 布尔开关。Settings 修改后 `config.py` 热重载插件。

### 演员系统

- **FolderActor**：演员关联到文件夹（一部电影 = 一个文件夹），不是单个视频
- **ActorReference**：已确认演员存多张参考嵌入，用于多 shot 匹配
- **匹配逻辑**：已确认演员用 ActorReference 比对（>0.8）→ DBSCAN 候选（>0.75）→ 未匹配的人脸进 HDBSCAN 发现新演员
- **命名**：用户将"演员A"改为真名 → 质心存为第一条 ActorReference → 后续扫描自动关联
- **头像**：HDBSCAN 簇中置信度最高的人脸裁剪图，存 `avatars/`（gitignore）

### 扫描队列

单线程 `queue.Queue` + daemon 线程（`_scan_worker`）。端点：
- `POST /api/folders/<id>/scan` — 单文件夹
- `POST /api/folders/scan` — 按名称
- `POST /api/folders/scan-all` — 全部
- `GET /api/scan/status` / `POST /api/scan/cancel`

Tasks 页显示阶段：`uniform → face → clustering`。取消触发 `ScanCancelled` 异常 → `finally` 清理（rollback session、shutdown executor、clear embeddings）。

已处理视频跳过 uniform 重渲染。视频文件改名检测（时长+文件大小匹配）保留预览和演员标签。

### 插件系统

`backend/plugins/<name>/plugin.py` 继承 `PreviewPlugin`。自动发现。在 `preview.quotas` 中或 `face_scan.enabled` 且名为 `face_closeup` 时才加载。

### 配置系统

- `config.example.yaml` — git 追踪（模板）
- `config.yaml` — gitignore，首次运行自动从 example 复制
- `GET/PUT /api/config` → Settings 页面；`update_config()` 深度合并并热重载 Engine

## 前端功能

- **预览图编辑**：Three.js 半球纹理 + PerspectiveCamera GPU 实时 rectilinear 投影。鼠标拖拽/滚轮/键盘调整 yaw/pitch/FOV，后端重渲染保存
- **搜索排序**：实时文件夹名过滤 + 名称/日期排序（sessionStorage 持久化）
- **番号提取**：正则从文件夹名提取（`DSVR-1702-A` → `DSVR-1702`），卡片展示
- **磁盘占用**：顶部栏 `shutil.disk_usage` 进度条 + 文字，删除后自动刷新
- **文件夹清理**：下拉菜单（清预览/清演员），同步删除孤儿演员和头像文件
- **封面自适应**：卡片宽高比读取 Settings 渲染配置，不再写死 3/4

## VR 相关

- SBS LR 180：`split_lr180(img)` → 左眼 180° equirect 半球（1:1 宽高比，如 4096×4096）
- 坐标系：yaw 0°=左、90°=正中、180°=右；pitch 0°=上、90°=水平、180°=下
- `equirect_to_rectilinear()`：`cv2.remap` 加缓存映射表。FOV 是水平视场角

## 常见坑

- **Three.js 与后端 FOV 不一致**：后端 FOV 是水平视角，`THREE.PerspectiveCamera` 是垂直视角。Lightbox.vue 中需通过 `hFovToVFov()` 转换
- **人脸裁剪必须走 rectilinear 投影**：equirect 边缘畸变严重，直接裁剪喂给 ArcFace 嵌入质量极差。必须先用 `equirect_to_rectilinear(FOV=45°)` 矫正
- **face_scan 开关需热重载**：`config.py` 中 `update_config()` 检测到 `face_scan` 变化时调用 `_engine._load_plugins()`
- **启动清理孤儿演员**：**同时**没有 VideoActor **且**没有 FolderActor 的演员才删除（两个条件合并，不是分别判断）
- **Windows 上 subprocess 编码**：`subprocess.run(text=True)` 必须显式指定 `encoding="utf-8"`，否则中文路径触发 GBK 解码错误
- **cv2.imwrite 不支持 Unicode 路径**：Windows 上用 `cv2.imencode` + Python `open()` 替代
- **Three.js SphereGeometry 参数顺序**：第 6 个是 `phiLength`（垂直），第 8 个是 `thetaLength`（水平）。半圆球需要 `thetaLength=PI` 且 `rotation.y=PI` 才能正对默认相机
- **拖拽图片交互模型**：Home/Folder 页鼠标拖拽是"拖图片"（非 FPS 摇镜头），上下左右方向与直觉一致需要 pitch/yaw 符号配合
