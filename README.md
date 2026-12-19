# 手机遥控器 · phone-remote

用手机浏览器遥控 Windows 电脑 —— **手机不用装 App，电脑不用装依赖**。

电脑上双击 `启动遥控器.bat` 起一个局域网小服务（单个 Python 文件、只用标准库），手机连同一个 WiFi 打开网页，就能把手机当触控板、键盘、媒体遥控器和电源键用。

<p align="center">
  <img src="docs/screenshot-1.png" width="250" alt="触控板" />
  <img src="docs/screenshot-2.png" width="250" alt="键盘输入与按键" />
  <img src="docs/screenshot-3.png" width="250" alt="音量媒体与电脑控制" />
</p>

## 特点

- **手机零安装**：打开浏览器就能用；手机端页面内嵌在服务端文件里，零外部资源（图标都是内联 SVG），不联网也能加载
- **电脑零依赖**：只用一个 Python 文件 + Python 3 标准库（`http.server` + `ctypes` 调 Win32 API），没有 pip 包、没有 Node、没有 exe
- **纯局域网**：数据和指令只在自家 WiFi 里走，不经过任何外部服务器
- **触屏手势顺手**：触控板单指移动、轻点左键、双指轻点右键、双指上下滑滚轮；灵敏度可调并记忆
- **中文输入可用**：手机输入法打的字（含中文、emoji）直接注入到电脑当前光标处
- **Material Design 3 界面**：深色 Material You 紫调主题、药丸按钮、assist chip、悬浮标签输入框、水波纹、Snackbar
- **贴心细节**：断线自动变红点、`休眠` 带二次确认、不会提供关机/重启（防误触）、电脑本机打开提示页显示手机访问地址 + 一键停止服务

## 功能清单

| 区域 | 能做的事 |
|---|---|
| 触控板 | 单指滑动＝移动鼠标（灵敏度 0.5–5，默认 2）；轻点＝左键；双指轻点＝右键；双指上下滑＝滚轮；另配 左键 / 右键 / 双击 / 按住左键（拖拽，再点一次松开）/ 滚轮 ↑ ↓（长按连发） |
| 键盘输入 | 在手机输入框打字 → 出现在电脑当前光标处（支持中文、emoji）；`输入` 只发文字，`＋ 回车` 发送后自动按回车；一次最多 500 字符 |
| 按键 | Tab、Esc、回车、退格、Del、Home、PgUp、PgDn；方向键（图标按钮，长按连发） |
| 快捷组合键 | Ctrl+C 复制、Ctrl+V 粘贴、Ctrl+X 剪切、Ctrl+Z 撤销、Ctrl+A 全选、Ctrl+S 保存、Ctrl+W 关标签、Alt+Tab 切窗口、F5 刷新、Win+D 显示桌面、Win+E 资源管理器、Alt+F4 关闭窗口 |
| 音量 / 媒体 | 音量 － / ＋（长按连发）、静音、上一曲、播放/暂停、下一曲 |
| 电脑控制 | 锁屏、关闭屏幕（动一下鼠标/键盘即恢复）、休眠（带确认）、输入网址在电脑浏览器打开（仅 http/https） |

## 快速开始

1. **电脑有 Python 3 就行**（3.8+，只测过 Windows 10/11）。没装的话去 [python.org](https://www.python.org/downloads/) 装一个。
2. **双击 `启动遥控器.bat`**：后台启动服务，并自动在电脑浏览器打开提示页，上面写着手机要访问的地址，形如 `http://192.168.x.x:8765`。
3. **手机连同一个 WiFi（或电脑连手机热点）**，浏览器打开提示页上的地址，即可开始遥控。
4. 电脑上那个最小化的黑色窗口就是服务，**关掉它即停止**；也可以在电脑提示页点「停止电脑端服务」。

> 建议把手机页面添加到主屏幕，下次一键打开。
> 想手动运行也可以：`python remote_server.py`（加 `--open` 会自动打开提示页）。

## 手机打不开怎么办

- 确认手机和电脑在**同一个 WiFi / 热点**下（电脑也可以连手机开的热点）。
- 看电脑上有没有弹出 **Windows 防火墙**提示：有就点“允许访问”。错过或没弹出来：双击 `放行防火墙.bat`，在 UAC 弹窗点“是”（规则名 `PhoneRemote`，放行 TCP 8765-8820）。
- 地址要用提示页显示的那个（`http://<电脑局域网IP>:8765`），**不要**在手机上填 `127.0.0.1`。
- 校园网 / 酒店 WiFi / 路由器开了“AP 隔离”时设备之间互相不通，改用手机热点即可。
- 移除防火墙规则：`netsh advfirewall firewall delete rule name=PhoneRemote`。

## 注意事项

- **仅支持 Windows**（依赖 Win32 API 模拟输入）；**仅限局域网**使用。
- **没有鉴权**：同一网络里知道地址的人都能操作你的电脑。别在公共 WiFi / 公共热点下开启；用完点「停止电脑端服务」或关掉控制台窗口。
- 默认端口 8765，被占用会自动往后顺延（8765–8814），以控制台/提示页显示的为准。
- 以管理员身份运行的窗口（任务管理器、UAC 界面等）收不到模拟输入，这是 Windows 的安全机制（UIPI）。
- 不提供关机/重启，只提供锁屏 / 关闭屏幕 / 休眠。

## 技术说明

- **服务端**（`remote_server.py`，单文件）：
  - `http.server.ThreadingHTTPServer` + `HTTP/1.1` keep-alive，支持手机端高频鼠标移动请求
  - 鼠标：`GetCursorPos` / `SetCursorPos` 相对移动（限制在屏幕内）+ `mouse_event` 处理点击 / 按住 / 滚轮
  - 组合键：`keybd_event`（ctrl / alt / shift / win 修饰）
  - 文字输入：`SendInput` + `KEYEVENTF_UNICODE` 逐字注入，天然支持中文与 emoji（代理对按 UTF-16 高低位成对下发）
  - 电源：`LockWorkStation` 锁屏、`SendMessageTimeoutW(WM_SYSCOMMAND, SC_MONITORPOWER)` 关屏、`SetSuspendState` 休眠（先提权 `SeShutdownPrivilege`）
  - 局域网 IP 探测：`GetAdaptersAddresses` 枚举全部网卡 → 过滤回环、169.254 链路本地、198.18–19 代理 TUN 虚拟网段 → 内网地址优先（电脑开着 Clash 等代理时也不会显示假地址）
  - 端口占用检测 + 自动顺延；所有输入动作加了全局锁，避免多请求交错
- **手机端页面**（内嵌在 `PAGE_HTML` 里）：
  - Pointer Events 手势：单指移动 / 轻点、双指轻点、双指滑动滚轮；轻点阈值 12px / 320ms
  - 鼠标位移先累计再合并发送（在途请求不堆积）；滚轮按 44px 累计换算成 120 的整数格
  - 每 3 秒轮询 `/api/info` 显示在线状态；组合键 / 音量 / 方向键长按连发（380ms 后每 110ms 一次）
- **HTTP 接口**（JSON POST）：
  `/api/mouse/move`、`/api/mouse/click`、`/api/mouse/down`、`/api/mouse/up`、`/api/mouse/scroll`、`/api/key`、`/api/type`、`/api/volume`、`/api/media`、`/api/power`、`/api/openurl`、`/api/shutdown`；`GET /api/info` 返回主机名、局域网 IP、屏幕尺寸等

## 项目结构

```
phone-remote/
├── remote_server.py    服务端：HTTP 服务 + Win32 输入模拟 + 内嵌手机端页面（MD3）
├── 启动遥控器.bat        双击启动（py -3 / python 自动选择，启动后打开电脑提示页）
├── 放行防火墙.bat        弹 UAC 添加 Windows 防火墙入站规则（TCP 8765-8820）
├── docs/               界面截图
├── CHANGELOG.md        更新日志
├── LICENSE             MIT
└── .gitignore
```

## 更新日志

- **v1.1** · 2026-12-20：手机端界面改版为 Material Design 3；修复代理虚拟网卡导致局域网地址显示错误
- **v1.0** · 2026-12-20：首个版本 —— 触控板 / 键盘 / 按键 / 媒体 / 电脑控制

详见 [CHANGELOG.md](CHANGELOG.md)。

## License

[MIT](LICENSE) © 2026 百麟