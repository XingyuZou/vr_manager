# DEV Checklist · 改动自检清单

> 用途：**每次修改代码前后，按本清单自检一遍再交付**。目的是拦住"新增功能引入 bug"这类问题。
> 定位：面向**开发改动**（如何避免踩坑），与 `CLAUDE.md` 的运维常见坑互补，不重复。

---

## 0. 核心原则

**改动往往跨层（前端 → 后端 → DB → 文件系统）。只验证改的那一层 = 埋雷。** 每次改动必须走完「三层验证链」再交付。

---

## 一、三层验证链（每次必做）

### 第 1 层：语法 / SFC 编译
- 改 `.vue` → 用 `@vue/compiler-sfc` 编译通过（template + script）
  ```js
  const { parse, compileTemplate, compileScript } = require('@vue/compiler-sfc')
  // parse → compileTemplate → compileScript，任一 errors 即停下
  ```
- 改纯 `.js` → `node --check <file>`
- 改 `.py` → `ast.parse(open(f, encoding='utf-8').read())`

> 注意：vite/esbuild 在受限沙箱里可能 `spawn EPERM`，别把"构建失败"当成"代码错"——用 SFC 编译单独验证语法。

### 第 2 层：隔离功能测试（后端/移动/逻辑）
- 用**临时 DB + 临时目录**（`tempfile.gettempdir()`），**不碰真实 `Z:\` 和真实 `vr_manager.db`**
- 导入前 `get_engine(临时 db 路径)`，把 `F._engine.video_root` / `preview_dir` 指到临时目录
- 用 Flask `test_client()` 调端点，验证返回 + DB + 文件系统三方一致
- **涉及文件移动**：先干跑（打印 from→to 映射），确认无误再执行；执行前**备份 DB**

### 第 3 层：真实构建 + 端到端
- 前端：`npm run build`（`exit=0`，且 `backend/static/index.html` 引用新 bundle hash）
- 重启后端，用真实 DB 走一遍关键路径

---

## 二、项目已知的坑（改动前逐条确认）

### 1. Vue：`$router` vs `router`
- **模板里**可用 `$router`、`$route`（Vue 注入）
- **`<script setup>` 里没有 `$router`**，必须用 `const router = useRouter()`，再 `router.push(...)`
- ✅ 自检：改 `<script setup>` 时，涉及路由用 `router` 而非 `$router`

### 2. 前后端契约（签名 / 字段）
- 改函数签名 → **grep 所有调用点**同步改（如 `_do_scan_all(session)` 去掉 `progress_cb`，但要同步改 `_scan_worker` 里调用处，否则 `KeyError/TypeError`）
- 改 API 返回结构 → 同步改前端 `api/index.js` 和消费组件的字段名
- ✅ 自检：改接口后 `grep` 调用方，逐一确认

### 3. Windows 平台坑
- **路径超 260** → WinError 206。用 `_preview_component()`（动态预算截断），别用固定长度
- **`subprocess.run(text=True)` 必须显式 `encoding="utf-8"`**，否则中文路径 GBK 出错
- **`cv2.imwrite` 不支持 Unicode 路径** → 用 `cv2.imencode` + Python `open()` 写
- ✅ 自检：涉及 NAS/中文路径、写入预览图时，检查这三条

### 4. 数据一致性（DB / 文件系统）
- **移动文件**（folder/视频/预览）：文件系统移动后，`Folder.path`、`Video.filepath`、`Preview.image_path` 必须**同步更新**，否则"文件移了 DB 没动"
  - ✅ 移动前：备份 DB；移动后：验证三段路径一致 + 预览 `image_path` 指向存在的文件
- **扫描/写入要幂等**：同一 video 可能被扫两次，导致 `previews` 冗余记录（按 `video_id+image_path` 分组去重）
  - ✅ 自检：批量写库前考虑"重复执行会怎样"
- **批量移动**：`session.rollback()` 会回滚整个 session——**每个成功项单独 `commit`**，否则中途失败会回滚掉已经移动文件的 DB 改动

### 5. 路径工具约定
- 预览目录名不要用固定 60 字符阈值（会把没超长的正常名字也截断），用 `_preview_component(filename, prefix_len)` 按实际长度动态判断
- 所有构造预览路径的地方（扫描/清理/重命名/启动清理/移动）**统一走 helper**，防各自算不一致

### 6. 新增缓存/数据目录（踩坑教训）
- 若新增派生目录（如缩略图缓存 `previews/.thumbs`），**必须检查 `app.py` 的 `startup_cleanup` 是否会把该目录当孤儿删掉**——需要显式加入 `keep` 集合 + 空目录清理时跳过，否则重启即被误删。

### 7. 变量声明顺序（踩坑教训）
- `watch(ref, fn, { immediate: true })` 会在 setup 里**立即执行** `fn`；回调里依赖的 ref（如 `editMode`）必须**先声明**，否则 `undefined.value` 抛 `TypeError` → 组件挂载失败。

---

## 三、交付前最后确认
1. 三个 `.vue`/`.js`/`.py` 通过语法
2. 改动功能在隔离环境跑通（前端类：SFC 编译即可；后端逻辑：test_client + DB 验证）
3. 涉及文件移动：已备份 + 干跑过 + 验证 DB 与文件系统一致
4. `npm run build` 通过（前端改动时）
5. 告知用户：需要重启后端 + 硬刷新
