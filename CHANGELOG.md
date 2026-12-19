# 更新日志

本项目所有值得记录的变更都写在这里。版本号按功能批次递增，不严格遵循语义化版本。

## v1.1 · 2026-12-20

### 变更
- 手机端界面整体改版为 **Material Design 3**（深色 Material You 紫调主题）：
  - MD3 颜色令牌：surface / surfaceContainer / primary / primaryContainer / secondaryContainer / errorContainer 等
  - 顶部应用栏：主色圆角图标徽标 + 标题 + 状态胶囊（绿点在线 / 红点断线）
  - 药丸按钮三种变体：填充（主操作）、色调（次要操作）、描边（按住左键）；`休眠` 用错误色调
  - 快捷组合键改为自动换行的 assist chip；方向键改为圆形色调图标按钮（内联 SVG）
  - 输入框改为 MD3 悬浮标签样式（聚焦时标签上浮、主色指示线）
  - 所有按钮 / 芯片加入水波纹（ripple）与按下状态层；提示条改为 MD3 Snackbar
  - 触控板改为渐变大圆角面板 + 主色图标
- 电脑端提示横幅改为 `primaryContainer` 大圆角卡片 + 反色按钮

### 修复
- 电脑开着代理软件（FlClash 等 TUN 虚拟网卡，198.18.0.x）时，`/api/info` 返回的“局域网 IP”变成虚拟网卡地址，页面横幅显示的地址手机打不开。改为用 `GetAdaptersAddresses` 枚举真实网卡，过滤回环、169.254 链路本地、198.18–19 代理网段，内网地址优先。

## v1.0 · 2026-12-20

### 新增
- 首个版本：单文件 Python 局域网遥控服务（仅标准库：`http.server.ThreadingHTTPServer` + `ctypes` 调 Win32 API），手机端网页内嵌在 `remote_server.py` 中，零外部资源
- 触控板：单指移动鼠标（灵敏度 0.5–5 可调并记忆）、轻点左键、双指轻点右键、双指上下滑滚轮；左键 / 右键 / 双击 / 按住左键拖拽 / 滚轮按钮（长按连发）
- 键盘输入：`SendInput` + `KEYEVENTF_UNICODE` 逐字注入，支持中文与 emoji；「＋ 回车」一键回车；一次最多 500 字符
- 按键：Tab / Esc / 回车 / 退格 / Del / Home / PgUp / PgDn / 方向键（长按连发）
- 快捷组合键：Ctrl+C/V/X/Z/A/S/W、Alt+Tab、F5、Win+D、Win+E、Alt+F4
- 音量 / 媒体：音量 ±（长按连发）、静音、上一曲、播放/暂停、下一曲
- 电脑控制：锁屏（`LockWorkStation`）、关闭屏幕（`SC_MONITORPOWER`）、休眠（`SetSuspendState`，带确认弹窗）、在电脑浏览器打开网址（仅 http/https）
- 在线状态轮询（每 3 秒 `/api/info`），断线变红点提示
- 电脑本机访问时显示提示横幅：手机访问地址 + 「停止电脑端服务」按钮
- `启动遥控器.bat`：自动选择 `py -3` / `python`，启动服务并打开电脑提示页
- `放行防火墙.bat`：弹 UAC 添加防火墙入站规则（规则名 `PhoneRemote`，TCP 8765-8820）
- 端口自动顺延：默认 8765，被占用时往后找（最多尝试 50 个）