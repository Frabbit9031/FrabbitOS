# 更新日志

FrabbitOS 自有改动的记录，按日期倒序排列。仅记录本仓库的提交，上游 ROCKNIX 的变更不在此列。

维护方式：每次提交后，在最新日期下追加一条 `- 模块：说明（短哈希）`；同一天多次提交按先后顺序排列。

## 2026-12-19

- 前端：移植童年任意门 Python 前端到 `projects/ROCKNIX/frontend/`，品牌与文案改为 FrabbitOS，替换开场动画与品牌图（`c2a2b07`）
- 前端：启动流程改为动画与建库并行，搜索索引/精选分组按内容指纹缓存，启动时间由约 19 秒降到约 6 秒（`c2a2b07`）
- 前端：基础运行包（约 180MB）与 `mkimage` 集成尚未入库，待打包方案确定后再补

## 2026-12-16

- DTB 选择器：重做终端界面，并新增 Windows 图形版 `dtb_selector_gui.py`；RK3326 分类与机型名称恢复原名（稀范科技），补齐缺失的英文名条目（`3fff78f`）
- 首次开机：默认语言固定为简体中文，去掉按键选择与超时等待（`eb230dc`）

## 2026-12-15

- 系统：root 默认密码统一为 carrot，与 `ROOT_PASSWORD` 保持一致（`b58c594`）
- 品牌：内存管理服务描述改为 FrabbitOS（`9a25451`）
- 品牌：清除全系统 ROCKNIX/AURKNIX 用户可见残留，并移除上游统计上报（`b43d390`）

## 2026-12-10

- 构建：百度网盘登录与上传失败不再阻塞任务（`f36710a`）
- 构建：nightly 发布仓库改为 FrabbitOS-nightly，与原仓库彻底分离（`08520c8`）
- 构建：ccache 缓存仓库改名 FrabbitOS-cache（`3bb4b21`）
- 修复：emu-standalone 缓存查找分卷失败时回退旧单文件归档（`a3f21bf`）
- 优化：主镜像缓存提升至 6GB 并按 Release 限制分卷（`be0c718`）

## 2026-12-02

- 回滚：移除原生 SDL2 前端与锁定主题包（`36f3245`）
- 前端：新增原生 SDL2 前端与锁定主题包（`008d461`，已由上一提交回滚）
- 修复：retroarch 缺失 bezels 资源时不再中断构建（`847a5ff`）

## 2026-12-01

- 修复：恢复 MOD_TOOLS 可执行位，与上游 preflight 行为一致（`e1e7b85`）
- 修复：MOD_TOOLS 移动到 `virtual/emulators/sources`，与 package.mk 安装路径匹配（`389e982`）
- 修复：DuckStation 独立版下载地址；NGP45H 的 extlinux.conf 默认 DTB（`f5fd9c5`）
- 修复：emulationstation 品牌化改用 sed 的 post_unpack 实现，替换失效的补丁（`5e0239c`）

## 2026-11-30

- 清理：整体收尾 + 开机画面进入系统层 + MOD_TOOLS 整理（`721b47b`）
- 系统：ROOT_PASSWORD 改为 carrot（`8376b9b`）
- 修复：关闭 rsync 重置并预置 retroarch 配置（`55fcc52`）
- 修复：首次开机不再重置任何用户设置（`ddd550c`）
- 修复：停止每次重启都重置用户设置（`82c8bd1`）
- 修复：MOD_TOOLS 移动到 `modules/sources/`，修正错误的 emulators 路径（`3daa405`）
- 修复：恢复 rocknix-splash 的 PKG_URL（`5a7e21b`）
- 修复：`OS_BUILD` 改为 frabbitos（`17565d7`）
- 文档：为 MOD_TOOLS 补充 SPDX 头，README 增加署名（`7f295fe`）
- 合并：整合 KK 的 AURKNIX 工具，并进行全面的品牌替换（`ac8c965`）
- 修复：duckstation 独立版使用 preview tag 的 arm64 AppImage（`98eb35b`）

## 2026-11-29

- 修复：CI 使用可访问的 AveyondFly 分发源镜像（`88936ca`）
- CI：preflight 读取循环不再覆盖 PATH（`bb7a6a9`）
- CI：运行静态检查前确保 git 在 PATH 中（`18120f4`）
- CI：新增 preflight 静态检查，恢复安装脚本可执行位（`ecd68cc`）
- 修复：恢复符号链接并使用可达的 BusyBox 镜像（`a65b42d`）
- 修复：改用可达的源码地址，保留 aic8800 补丁的行尾格式（`72d2ddb`）

## 2026-11-28

- 修复：恢复构建脚本的可执行位（Windows 重建时丢失）（`fade434`）
- CI：构建镜像名改为 frabbitos-build，避免 GHCR 包权限冲突（`961038e`）
- CI：为 GHCR 镜像推送授予 `packages:write`（`e7c7d2b`）
- 初始：FrabbitOS 个人构建（`746d43d`）