# CLAUDE.md

VR Manager — SBS LR 180° VR 视频本地管理工具。

- **后端**: Python Flask + SQLAlchemy + SQLite (`backend/`)
- **前端**: Vue 3 + Vue Router 4 + Vite 5 + Three.js (`frontend/`)
- **Python venv**: `D:\code-projects\trae_code\envs\vr_manager\`(base 指向 `D:\SOFTWARE\anaconda` 的 Python 3.12)
- **Git**: 提交信息使用中文
- **回答语言**: 使用中文回复，代码和终端命令除外

## 启动命令

```bash
# 后端
source d:/code-projects/trae_code/envs/vr_manager/Scripts/activate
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
- `POST /api/folders/scan` — 按相对路径（body `{path}`，兼容旧 `{name}`）
- `POST /api/folders/scan-all` — 全部（递归遍历所有直接含视频的目录）
- `GET /api/scan/status` / `POST /api/scan/cancel`

已处理视频跳过重渲染。视频文件改名检测（时长+文件大小匹配）。

### 多级文件夹（海报页层级浏览）

- `GET /api/folders?dir=<相对路径>` 返回 `{path, name, parent, breadcrumbs, entries[]}`，entries 每项 `kind=dir`（子目录，含递归 `dir_count`/`movie_count`）或 `kind=movie`（直接含视频的目录）
- Folder 记录一律按**绝对路径**（`Folder.path` 唯一约束）解析，不再按 name；同名不同父目录互不冲突
- 预览图目录 = `previews/<相对路径>/<视频名>/...`（顶层目录相对路径 == 原名，向后兼容旧数据）
- 路径工具：`_norm_rel` / `_to_posix` / `_rel_of_folder` / `_collect_dir_info`（backend/api/folders.py）
- 前端 Home 用 URL `?dir=` 记录当前位置；Folder 详情页返回 `rel_path` + `subdirs`（混合目录入口）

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

## 改动自检规则（每次改代码必须遵守）

> 完整版见 `docs/DEV_CHECKLIST.md`。以下为**强制规则**，改动前先自检，改动后按「三层验证链」验证再交付。

**三层验证链（缺一不可）**
1. **语法/SFC 编译**：`.vue` 用 `@vue/compiler-sfc` 编译通过；`.js` 用 `node --check`；`.py` 用 `ast.parse`。注意：受限沙箱下 `vite/esbuild` 可能 `spawn EPERM`，**别把构建失败当代码错**，用 SFC 编译单独验证。
2. **隔离功能测试**：后端/移动逻辑用**临时 DB + 临时目录**（`tempfile.gettempdir()`），**不碰真实 `Z:\` 和真实 `vr_manager.db`**；用 Flask `test_client()` 验证返回+DB+文件系统一致。
3. **真实构建+端到端**：前端 `npm run build`（`exit=0`，`backend/static/index.html` 引用新 bundle hash）；重启后端跑关键路径。

**已知坑（逐条自检）**
- **`$router` vs `router`**：`<script setup>` 里**没有 `$router`**，必须 `const router = useRouter()` 再 `router.push(...)`（模板里才能用 `$router`）。
- **前后端契约**：改函数签名 → `grep` 所有调用点同步改（如 `_do_scan_all` 去 `progress_cb` 需同步 `_scan_worker`）；改 API 返回 → 同步前端 `api/index.js` + 消费组件字段。
- **Windows 坑**：路径超 260 用 `_preview_component()`（动态预算截断，勿用固定长度）；`subprocess.run(text=True)` 必须 `encoding="utf-8"`；`cv2.imwrite` 不支持 Unicode → 用 `cv2.imencode` + `open()`。
- **数据一致性**：**移动文件**（folder/视频/预览）→ 文件系统移动后 `Folder.path`/`Video.filepath`/`Preview.image_path` **三段必须同步**，移动前**备份 DB**，移动后验证三段一致；写库要**幂等**（重复扫描防 `previews` 冗余）；**批量移动每个成功项单独 `commit`**（防中途失败回滚掉已移动文件）。
- **预览路径 helper**：所有构造预览目录的地方（扫描/清理/重命名/启动清理/移动）**统一走 `_preview_component`**，防各算不一致。
- **新增缓存/数据目录**：若新增派生目录（如缩略图缓存 `previews/.thumbs`），**必须检查 `app.py` 的 `startup_cleanup` 是否会把该目录当孤儿删掉**——需要显式加入 `keep` 集合 + 空目录清理时跳过，否则重启即被误删。
- **变量声明顺序**：`watch(ref, fn, { immediate: true })` 会在 setup 里**立即执行** `fn`；回调里依赖的 ref（如 `editMode`）必须**先声明**，否则 `undefined.value` 抛 `TypeError` → 组件挂载失败。声明了 `immediate: true` 的 watch，其依赖变量放 watch 之前。

**交付时**：前端改动必须 `npm run build`；告知用户**重启后端 + 硬刷新**。
