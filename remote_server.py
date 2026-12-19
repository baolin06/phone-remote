# -*- coding: utf-8 -*-
"""
手机遥控器（局域网）—— 用手机浏览器遥控 Windows 电脑
------------------------------------------------------
在电脑上运行本脚本，手机连同一个 WiFi，用浏览器打开电脑地址即可遥控电脑：
  · 触控板：移动鼠标 / 左键 / 右键 / 双击 / 按住拖拽 / 滚轮
  · 键盘：手机打字直接输入到电脑（支持中文）、方向键、常用组合键
  · 音量 / 媒体控制
  · 锁屏 / 关闭屏幕 / 休眠
  · 在电脑上打开指定网址

用法：
    python remote_server.py          启动服务
    python remote_server.py --open   启动并自动在电脑浏览器打开提示页（显示手机访问地址）
    python remote_server.py --firewall  以管理员身份添加 Windows 防火墙放行规则

仅使用 Python 标准库，无需安装任何第三方包；仅支持 Windows。
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

DEFAULT_PORT = 8765
VERSION = "1.0"
FIREWALL_RULE_NAME = "PhoneRemote"
IPS = []  # 启动时探测到的本机局域网 IP

try:
    user32 = ctypes.windll.user32
except AttributeError:  # 非 Windows
    print("本程序仅支持 Windows 系统。")
    sys.exit(1)

ACTION_LOCK = threading.Lock()

# =====================================================================
# Win32 结构体与 API 声明
# =====================================================================
ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ULONG_PTR]
user32.keybd_event.restype = None
user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ULONG_PTR]
user32.mouse_event.restype = None
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, ULONG_PTR, ctypes.c_ssize_t,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ULONG_PTR),
]
user32.SendMessageTimeoutW.restype = ULONG_PTR
user32.LockWorkStation.argtypes = []
user32.LockWorkStation.restype = wintypes.BOOL

# 鼠标事件
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800

MOUSE_BUTTONS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

# 虚拟键码
VK_RETURN = 0x0D
VK_TAB = 0x09
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3

MOD_VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B}


# =====================================================================
# 输入模拟
# =====================================================================
def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def mouse_move_rel(dx, dy):
    """按相对位移移动鼠标指针（逻辑像素），自动限制在屏幕范围内。"""
    x, y = cursor_pos()
    w, h = screen_size()
    nx = max(0, min(w - 1, int(round(x + dx))))
    ny = max(0, min(h - 1, int(round(y + dy))))
    if nx != x or ny != y:
        user32.SetCursorPos(nx, ny)


def _button_events(button):
    ev = MOUSE_BUTTONS.get(button)
    if not ev:
        raise ValueError("未知鼠标按键: %s" % button)
    return ev


def mouse_down(button):
    user32.mouse_event(_button_events(button)[0], 0, 0, 0, 0)


def mouse_up(button):
    user32.mouse_event(_button_events(button)[1], 0, 0, 0, 0)


def mouse_click(button, count=1):
    down, up = _button_events(button)
    count = max(1, min(3, int(count)))
    for i in range(count):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.02)
        user32.mouse_event(up, 0, 0, 0, 0)
        if i != count - 1:
            time.sleep(0.08)


def mouse_scroll(delta):
    """delta > 0 向上滚，delta < 0 向下滚；120 为一格。"""
    delta = max(-2400, min(2400, int(delta)))
    if delta:
        user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta & 0xFFFFFFFF, 0)


def _vk_down(vk):
    user32.keybd_event(vk, 0, 0, 0)


def _vk_up(vk):
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def press_vk(vk):
    _vk_down(vk)
    time.sleep(0.015)
    _vk_up(vk)


def press_vk_n(vk, steps=1):
    steps = max(1, min(10, int(steps)))
    for _ in range(steps):
        press_vk(vk)
        time.sleep(0.05)


def key_combo(vk, mods=None):
    """按一个键，可带修饰键：ctrl / alt / shift / win。"""
    if not isinstance(vk, int) or vk <= 0 or vk > 0xFF:
        raise ValueError("无效按键")
    mods = mods or []
    mod_vks = [MOD_VK[m] for m in mods if m in MOD_VK]
    for m in mod_vks:
        _vk_down(m)
        time.sleep(0.005)
    _vk_down(vk)
    time.sleep(0.02)
    _vk_up(vk)
    for m in reversed(mod_vks):
        _vk_up(m)
        time.sleep(0.005)


def send_text(text):
    """把文字（支持中文、emoji）逐字输入到电脑当前光标处；\\n 会按回车。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for ch in text:
        if ch == "\n":
            press_vk(VK_RETURN)
        elif ch == "\t":
            press_vk(VK_TAB)
        else:
            raw = ch.encode("utf-16-le")
            units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
            evts = [
                _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(0, u, KEYEVENTF_UNICODE, 0, 0))
                for u in units
            ]
            evts += [
                _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))
                for u in reversed(units)
            ]
            arr = (_INPUT * len(evts))(*evts)
            user32.SendInput(len(evts), arr, ctypes.sizeof(_INPUT))
            time.sleep(0.003)


def lock_workstation():
    user32.LockWorkStation()


def monitor_off():
    """关闭显示器（动一下鼠标/按键盘即恢复）。"""
    HWND_BROADCAST = 0xFFFF
    WM_SYSCOMMAND = 0x0112
    SC_MONITORPOWER = 0xF170
    result = ULONG_PTR()
    user32.SendMessageTimeoutW(
        HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2, 2, 1000, ctypes.byref(result)
    )


def _enable_shutdown_privilege():
    try:
        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32

        class LUID(ctypes.Structure):
            _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

        class LUID_AND_ATTRIBUTES(ctypes.Structure):
            _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

        class TOKEN_PRIVILEGES(ctypes.Structure):
            _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]

        h_token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0028, ctypes.byref(h_token)):
            return False
        luid = LUID()
        advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid))
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = 0x00000002  # SE_PRIVILEGE_ENABLED
        ok = advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
        kernel32.CloseHandle(h_token)
        return bool(ok)
    except Exception:
        return False


def sleep_pc():
    _enable_shutdown_privilege()
    ctypes.windll.powrprof.SetSuspendState(0, 1, 0)


def open_url(url):
    url = (url or "").strip()
    if not url:
        raise ValueError("网址不能为空")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("只支持 http / https 网址")
    os.startfile(url)


class _SOCKADDR_IN(ctypes.Structure):
    _fields_ = [
        ("sin_family", wintypes.USHORT),
        ("sin_port", wintypes.USHORT),
        ("sin_addr", wintypes.ULONG),
        ("sin_zero", ctypes.c_ubyte * 8),
    ]


class _IP_UNICAST(ctypes.Structure):
    # 只声明用到的前几个字段（偏移与系统结构一致）
    _fields_ = [
        ("Length", wintypes.ULONG),
        ("Flags", wintypes.DWORD),
        ("Next", ctypes.c_void_p),
        ("Address", ctypes.c_void_p),  # LPSOCKADDR
    ]


class _IP_ADAPTER(ctypes.Structure):
    # 只声明用到的字段（偏移与系统 IP_ADAPTER_ADDRESSES 一致）
    _fields_ = [
        ("Length", wintypes.ULONG),
        ("IfIndex", wintypes.DWORD),
        ("Next", ctypes.c_void_p),
        ("AdapterName", ctypes.c_void_p),
        ("FirstUnicastAddress", ctypes.c_void_p),
        ("FirstAnycastAddress", ctypes.c_void_p),
        ("FirstMulticastAddress", ctypes.c_void_p),
        ("FirstDnsServerAddress", ctypes.c_void_p),
        ("DnsSuffix", ctypes.c_void_p),
        ("Description", ctypes.c_void_p),
        ("FriendlyName", ctypes.c_void_p),
    ]


def _adapter_ipv4_list():
    """用 GetAdaptersAddresses 枚举本机所有网卡的 IPv4 地址，返回 [(网卡名, ip), ...]。"""
    out = []
    try:
        iphlpapi = ctypes.windll.iphlpapi
        AF_INET = 2
        GAA_FLAGS = 0x0002 | 0x0004 | 0x0008  # 跳过 anycast / multicast / dns
        iphlpapi.GetAdaptersAddresses.argtypes = [
            wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.ULONG),
        ]
        iphlpapi.GetAdaptersAddresses.restype = wintypes.ULONG
        size = wintypes.ULONG(16 * 1024)
        buf = None
        for _ in range(4):
            buf = ctypes.create_string_buffer(size.value)
            ret = iphlpapi.GetAdaptersAddresses(AF_INET, GAA_FLAGS, None, buf, ctypes.byref(size))
            if ret == 0:
                break
            if ret != 111:  # ERROR_BUFFER_OVERFLOW
                return out
        else:
            return out

        node = ctypes.cast(buf, ctypes.POINTER(_IP_ADAPTER))
        guard = 0
        while node and guard < 128:
            guard += 1
            a = node.contents
            try:
                name = ctypes.wstring_at(a.FriendlyName) if a.FriendlyName else ""
            except Exception:
                name = ""
            u = ctypes.cast(a.FirstUnicastAddress, ctypes.POINTER(_IP_UNICAST)) if a.FirstUnicastAddress else None
            ug = 0
            while u and ug < 32:
                ug += 1
                ua = u.contents
                if ua.Address:
                    sa = ctypes.cast(ua.Address, ctypes.POINTER(_SOCKADDR_IN)).contents
                    ip = socket.inet_ntoa(int(sa.sin_addr).to_bytes(4, "little"))
                    out.append((name, ip))
                u = ctypes.cast(ua.Next, ctypes.POINTER(_IP_UNICAST)) if ua.Next else None
            node = ctypes.cast(a.Next, ctypes.POINTER(_IP_ADAPTER)) if a.Next else None
    except Exception:
        pass
    return out


def _is_usable_lan_ip(ip):
    try:
        a, b, _, _ = [int(x) for x in ip.split(".")]
    except ValueError:
        return False
    if a in (0, 127) or a >= 224:
        return False
    if a == 169 and b == 254:      # 链路本地
        return False
    if a == 198 and b in (18, 19):  # 代理软件 TUN 虚拟网卡常用段（Clash / Mihomo 等）
        return False
    return True


def _is_private_ip(ip):
    try:
        a, b, _, _ = [int(x) for x in ip.split(".")]
    except ValueError:
        return False
    return a == 10 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31)


def local_ips():
    """返回本机可用的局域网 IPv4 列表：真实网卡/内网地址优先，跳过回环与代理虚拟网卡。"""
    candidates = []

    def add(ip, name=""):
        if ip and _is_usable_lan_ip(ip) and not any(x[0] == ip for x in candidates):
            candidates.append((ip, name))

    virtual_keywords = ("clash", "mihomo", "wintun", "tun", "tap", "vpn",
                        "zerotier", "tailscale", "wireguard", "openvpn")

    # 1) 枚举本机所有网卡（最可靠）
    for name, ip in _adapter_ipv4_list():
        lname = name.lower()
        if any(k in lname for k in virtual_keywords):
            continue
        add(ip, name)
    # 2) 默认路由探测
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    # 3) 主机名解析
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass

    # 内网地址排前面，其余保持原顺序
    candidates.sort(key=lambda x: 0 if _is_private_ip(x[0]) else 1)
    return [ip for ip, _ in candidates]


def port_in_use(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def pick_port(start=DEFAULT_PORT):
    port = start
    while port < start + 50 and port_in_use(port):
        port += 1
    return port


def add_firewall_rule():
    """弹出 UAC 请求管理员权限，添加防火墙入站放行规则。"""
    ps = (
        "Start-Process -Verb RunAs -Wait -WindowStyle Hidden -FilePath netsh -ArgumentList "
        "'advfirewall','firewall','add','rule','name=%s','dir=in','action=allow',"
        "'protocol=TCP','localport=8765-8820','profile=any'"
    ) % FIREWALL_RULE_NAME
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=120)
        if r.returncode == 0:
            print("已添加 Windows 防火墙放行规则：%s（TCP 8765-8820）。" % FIREWALL_RULE_NAME)
        else:
            print("未添加防火墙规则（可能取消了管理员授权）。")
    except Exception as e:
        print("添加防火墙规则失败：%s" % e)
        print("可手动以管理员身份运行：netsh advfirewall firewall add rule name=%s dir=in action=allow protocol=TCP localport=8765-8820 profile=any" % FIREWALL_RULE_NAME)


# =====================================================================
# 手机端页面（HTML + CSS + JS，全部内嵌，无需联网加载任何资源）
# =====================================================================
PAGE_HTML = r'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<meta name="theme-color" content="#141218">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<title>手机遥控器</title>
<style>
:root{
  --bg:#141218;
  --sc:#1D1B20;
  --sc-high:#2B2930;
  --sc-highest:#36343B;
  --on-surface:#E6E0E9;
  --on-surface-var:#CAC4D0;
  --outline:#938F99;
  --outline-var:#49454F;
  --primary:#D0BCFF;
  --on-primary:#381E72;
  --primary-container:#4F378B;
  --on-primary-container:#EADDFF;
  --secondary-container:#4A4458;
  --on-secondary-container:#E8DEF8;
  --error:#F2B8B5;
  --on-error:#601410;
  --error-container:#8C1D18;
  --on-error-container:#F9DEDC;
  --ok:#6FDC8C;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;}
html,body{margin:0;padding:0;background:var(--bg);color:var(--on-surface);
  font-family:Roboto,"MiSans","HarmonyOS Sans SC","PingFang SC","Noto Sans SC","Microsoft YaHei",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  overscroll-behavior:none;-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;}
body{max-width:560px;margin:0 auto;padding:0 16px calc(32px + env(safe-area-inset-bottom));}

/* ---------- Top app bar ---------- */
.topbar{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:12px;height:64px;margin:0 -16px;padding:0 16px;background:var(--bg);}
.logo{width:40px;height:40px;border-radius:12px;background:var(--primary-container);color:var(--on-primary-container);display:flex;align-items:center;justify-content:center;flex:none;}
.logo svg{width:22px;height:22px;fill:currentColor;}
.topbar h1{margin:0;font-size:20px;font-weight:600;letter-spacing:.2px;white-space:nowrap;}
.status{margin-left:auto;display:flex;align-items:center;gap:6px;height:32px;padding:0 12px;border-radius:8px;background:var(--sc-high);color:var(--on-surface-var);font-size:12px;font-weight:500;max-width:190px;overflow:hidden;white-space:nowrap;}
#statusDot{width:8px;height:8px;border-radius:50%;background:#777;flex:none;}
#statusDot.ok{background:var(--ok);box-shadow:0 0 6px rgba(111,220,140,.7);}
#statusDot.bad{background:var(--error);}

/* ---------- Banner ---------- */
.banner{display:none;background:var(--primary-container);color:var(--on-primary-container);border-radius:24px;padding:16px 18px;margin:4px 0 12px;line-height:1.6;}
.banner-title{font-size:14px;}
.banner-url{margin-top:2px;}
.banner-url b{font-family:ui-monospace,SFMono-Regular,Consolas,"Courier New",monospace;font-size:19px;font-weight:600;color:#fff;letter-spacing:.3px;word-break:break-all;}
.banner-sub{font-size:12px;opacity:.78;margin-top:6px;}
.banner .btn{margin-top:14px;}

/* ---------- Cards ---------- */
.card{background:var(--sc);border-radius:24px;padding:16px;margin-bottom:12px;}
.card h2{display:flex;align-items:center;gap:8px;margin:0 0 12px 2px;font-size:13px;font-weight:600;color:var(--on-surface-var);letter-spacing:.6px;}
.card h2::before{content:"";width:4px;height:14px;border-radius:2px;background:var(--primary);flex:none;}
.card h2.mt{margin-top:18px;}

/* ---------- Grid ---------- */
.grid{display:grid;gap:8px;}
.g2{grid-template-columns:repeat(2,1fr);}
.g3{grid-template-columns:repeat(3,1fr);}
.g4{grid-template-columns:repeat(4,1fr);}

/* ---------- MD3 Buttons ---------- */
.btn{position:relative;overflow:hidden;display:inline-flex;align-items:center;justify-content:center;gap:6px;min-height:48px;padding:0 14px;border:none;border-radius:24px;font-family:inherit;font-size:14px;font-weight:500;letter-spacing:.1px;line-height:1.15;text-align:center;cursor:pointer;touch-action:manipulation;color:var(--primary);background:transparent;white-space:nowrap;}
.btn.filled{background:var(--primary);color:var(--on-primary);}
.btn.tonal{background:var(--secondary-container);color:var(--on-secondary-container);}
.btn.outlined{box-shadow:inset 0 0 0 1px var(--outline);}
.btn.error-tonal{background:var(--error-container);color:var(--on-error-container);}
.btn.inverse{background:var(--on-primary-container);color:var(--on-primary);}
.btn.block{display:flex;width:100%;}
.btn::after,.chip::after{content:"";position:absolute;inset:0;background:currentColor;opacity:0;transition:opacity .12s;pointer-events:none;}
.btn:active::after,.btn.pressed::after,.chip:active::after{opacity:.12;}
.btn.outlined.red-on{background:var(--error);color:var(--on-error);box-shadow:none;}
.grid .btn{padding:0 6px;}
.btn.icon-btn{width:52px;height:52px;min-height:52px;padding:0;border-radius:26px;justify-self:center;}
.btn.icon-btn svg{width:24px;height:24px;fill:currentColor;}

/* ---------- Ripple ---------- */
.ripple{position:absolute;border-radius:50%;background:currentColor;opacity:.22;transform:scale(0);animation:ripple .5s ease-out forwards;pointer-events:none;}
@keyframes ripple{to{transform:scale(1);opacity:0;}}

/* ---------- Chips ---------- */
.chips{display:flex;flex-wrap:wrap;gap:8px;}
.chip{position:relative;overflow:hidden;display:inline-flex;align-items:center;gap:6px;height:40px;padding:0 14px;border-radius:10px;border:1px solid var(--outline-var);background:transparent;color:var(--on-surface);font-family:inherit;font-size:13px;font-weight:500;cursor:pointer;touch-action:manipulation;}
.chip small{font-size:11px;font-weight:400;color:var(--on-surface-var);}

/* ---------- Touchpad ---------- */
.pad{position:relative;height:42vh;min-height:230px;max-height:380px;margin-bottom:12px;border-radius:20px;border:1px solid var(--outline-var);
  background:radial-gradient(120% 90% at 50% 0%,#3a3644 0%,#2a2731 48%,#222028 100%);
  touch-action:none;display:flex;align-items:center;justify-content:center;overflow:hidden;}
.pad .hint{pointer-events:none;text-align:center;color:var(--on-surface-var);font-size:12.5px;line-height:1.95;padding:0 12px;}
.pad .pad-icon{width:60px;height:60px;border-radius:20px;margin:0 auto 12px;background:var(--primary-container);color:var(--on-primary-container);display:flex;align-items:center;justify-content:center;}
.pad .pad-icon svg{width:30px;height:30px;fill:currentColor;}
.pad .pad-title{font-size:16px;font-weight:500;color:var(--on-surface);margin-bottom:4px;}

/* ---------- Slider ---------- */
.sens{display:flex;align-items:center;gap:12px;margin:0 4px 12px;font-size:13px;color:var(--on-surface-var);}
.sens input[type=range]{flex:1;min-width:0;height:28px;accent-color:var(--primary);}
.sens .val{color:var(--primary);font-weight:600;min-width:26px;text-align:right;}

/* ---------- MD3 Text fields ---------- */
.field{position:relative;}
.field input{width:100%;height:56px;padding:24px 16px 8px;border:none;border-radius:12px 12px 4px 4px;background:var(--sc-highest);color:var(--on-surface);font-family:inherit;font-size:16px;outline:none;-webkit-user-select:text;user-select:text;}
.field label{position:absolute;left:16px;top:50%;transform:translateY(-50%);color:var(--on-surface-var);font-size:16px;pointer-events:none;transition:top .15s,font-size .15s,transform .15s,color .15s;}
.field input:focus + label,.field input:not(:placeholder-shown) + label{top:9px;transform:none;font-size:12px;}
.field input:focus + label{color:var(--primary);}
.field::after{content:"";position:absolute;left:0;right:0;bottom:0;height:2px;border-radius:0 0 4px 4px;background:var(--primary);transform:scaleX(0);transition:transform .2s;pointer-events:none;}
.field:focus-within::after{transform:scaleX(1);}

/* ---------- Snackbar ---------- */
#toast{position:fixed;left:50%;bottom:calc(24px + env(safe-area-inset-bottom));transform:translateX(-50%) translateY(10px);background:#E6E0E9;color:#322F35;padding:14px 18px;border-radius:12px;font-size:14px;font-weight:500;opacity:0;transition:opacity .2s,transform .2s;pointer-events:none;z-index:99;white-space:nowrap;box-shadow:0 4px 14px rgba(0,0,0,.45);}
#toast.show{opacity:1;transform:translateX(-50%) translateY(0);}
</style>
</head>
<body>
<svg xmlns="http://www.w3.org/2000/svg" style="display:none">
  <symbol id="i-remote" viewBox="0 0 24 24"><path d="M15 9H9c-.55 0-1 .45-1 1v12c0 .55.45 1 1 1h6c.55 0 1-.45 1-1V10c0-.55-.45-1-1-1zm-3 6c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zM7.05 6.05l1.41 1.41C9.37 6.56 10.62 6 12 6s2.63.56 3.54 1.46l1.41-1.41C15.68 4.78 13.93 4 12 4s-3.68.78-4.95 2.05zM12 0C8.96 0 6.21 1.23 4.22 3.22l1.41 1.41C7.26 3.01 9.51 2 12 2s4.74 1.01 6.36 2.64l1.41-1.41C17.79 1.23 15.04 0 12 0z"/></symbol>
  <symbol id="i-touch" viewBox="0 0 24 24"><path d="M9 11.24V7.5C9 6.12 10.12 5 11.5 5S14 6.12 14 7.5v3.74c1.21-.81 2-2.18 2-3.74C16 5.01 13.99 3 11.5 3S7 5.01 7 7.5c0 1.56.79 2.93 2 3.74zm9.84 4.63l-4.54-2.26c-.17-.07-.35-.11-.54-.11H13v-6c0-.83-.67-1.5-1.5-1.5S10 6.67 10 7.5v10.74l-3.43-.72c-.08-.01-.15-.03-.24-.03-.31 0-.59.13-.79.33l-.79.8 4.94 4.94c.27.27.65.44 1.06.44h6.79c.75 0 1.33-.55 1.44-1.28l.75-5.27c.01-.07.02-.14.02-.2 0-.62-.38-1.16-.91-1.38z"/></symbol>
  <symbol id="i-up" viewBox="0 0 24 24"><path d="M4 12l1.41 1.41L11 7.83V20h2V7.83l5.58 5.59L20 12l-8-8-8 8z"/></symbol>
  <symbol id="i-down" viewBox="0 0 24 24"><path d="M20 12l-1.41-1.41L13 16.17V4h-2v12.17l-5.58-5.59L4 12l8 8 8-8z"/></symbol>
  <symbol id="i-left" viewBox="0 0 24 24"><path d="M20 11H7.83l5.59-5.59L12 4l-8 8 8 8 1.41-1.41L7.83 13H20v-2z"/></symbol>
  <symbol id="i-right" viewBox="0 0 24 24"><path d="M12 4l-1.41 1.41L16.17 11H4v2h12.17l-5.58 5.59L12 20l8-8z"/></symbol>
</svg>

<header class="topbar">
  <div class="logo"><svg><use href="#i-remote"/></svg></div>
  <h1>手机遥控器</h1>
  <span class="status"><i id="statusDot"></i><span id="statusText">连接中…</span></span>
</header>

<div id="banner" class="banner">
  <div class="banner-title">📱 手机连同一个 WiFi，浏览器打开：</div>
  <div class="banner-url"><b id="lanUrls">…</b></div>
  <div class="banner-sub">打不开？请在电脑弹出的 Windows 防火墙提示里点“允许访问”，或运行“放行防火墙.bat”。</div>
  <button class="btn inverse block" id="btnStop">停止电脑端服务</button>
</div>

<section class="card">
  <h2>触控板</h2>
  <div class="pad" id="pad">
    <div class="hint">
      <div class="pad-icon"><svg><use href="#i-touch"/></svg></div>
      <div class="pad-title">在这里滑动</div>
      <div>单指滑动 ＝ 移动鼠标　轻点 ＝ 左键</div>
      <div>双指轻点 ＝ 右键　双指上下滑 ＝ 滚轮</div>
    </div>
  </div>
  <div class="sens"><span>灵敏度</span><input type="range" id="sens" min="0.5" max="5" step="0.1" value="2"><span class="val" id="sensVal">2.0</span></div>
  <div class="grid g4">
    <button class="btn filled" data-click="left">左键</button>
    <button class="btn tonal" data-click="right">右键</button>
    <button class="btn tonal" data-click="double">双击</button>
    <button class="btn outlined" id="btnHold">按住左键</button>
  </div>
  <div class="grid g2" style="margin-top:8px;">
    <button class="btn tonal" data-scroll="120">滚轮 ↑</button>
    <button class="btn tonal" data-scroll="-120">滚轮 ↓</button>
  </div>
</section>

<section class="card">
  <h2>键盘输入</h2>
  <form id="typeForm" autocomplete="off">
    <div class="field">
      <input type="text" id="typeText" placeholder=" " enterkeyhint="send" autocapitalize="off" autocorrect="off">
      <label for="typeText">输入文字，发送到电脑</label>
    </div>
    <div class="grid g2" style="margin-top:12px;">
      <button type="submit" class="btn filled">输入</button>
      <button type="button" class="btn tonal" id="btnTypeEnter">＋ 回车</button>
    </div>
  </form>
</section>

<section class="card">
  <h2>按键</h2>
  <div class="grid g4">
    <button class="btn tonal" data-vk="tab">Tab</button>
    <button class="btn tonal" data-vk="esc">Esc</button>
    <button class="btn tonal" data-vk="enter">回车</button>
    <button class="btn tonal" data-vk="backspace">退格</button>
  </div>
  <div class="grid g4" style="margin-top:8px;">
    <button class="btn tonal icon-btn" data-vk="up" data-repeat="1" aria-label="上"><svg><use href="#i-up"/></svg></button>
    <button class="btn tonal icon-btn" data-vk="left" data-repeat="1" aria-label="左"><svg><use href="#i-left"/></svg></button>
    <button class="btn tonal icon-btn" data-vk="down" data-repeat="1" aria-label="下"><svg><use href="#i-down"/></svg></button>
    <button class="btn tonal icon-btn" data-vk="right" data-repeat="1" aria-label="右"><svg><use href="#i-right"/></svg></button>
  </div>
  <div class="grid g4" style="margin-top:8px;">
    <button class="btn tonal" data-vk="delete">Del</button>
    <button class="btn tonal" data-vk="home">Home</button>
    <button class="btn tonal" data-vk="pgup">PgUp</button>
    <button class="btn tonal" data-vk="pgdn">PgDn</button>
  </div>
  <h2 class="mt">快捷组合键</h2>
  <div class="chips">
    <button class="chip" data-key="c" data-mods="ctrl">复制 <small>Ctrl+C</small></button>
    <button class="chip" data-key="v" data-mods="ctrl">粘贴 <small>Ctrl+V</small></button>
    <button class="chip" data-key="x" data-mods="ctrl">剪切 <small>Ctrl+X</small></button>
    <button class="chip" data-key="z" data-mods="ctrl">撤销 <small>Ctrl+Z</small></button>
    <button class="chip" data-key="a" data-mods="ctrl">全选 <small>Ctrl+A</small></button>
    <button class="chip" data-key="s" data-mods="ctrl">保存 <small>Ctrl+S</small></button>
    <button class="chip" data-key="w" data-mods="ctrl">关标签 <small>Ctrl+W</small></button>
    <button class="chip" data-key="tab" data-mods="alt">切窗口 <small>Alt+Tab</small></button>
    <button class="chip" data-key="f5">刷新 <small>F5</small></button>
    <button class="chip" data-key="d" data-mods="win">显示桌面 <small>Win+D</small></button>
    <button class="chip" data-key="e" data-mods="win">资源管理器 <small>Win+E</small></button>
    <button class="chip" data-key="f4" data-mods="alt">关闭窗口 <small>Alt+F4</small></button>
  </div>
</section>

<section class="card">
  <h2>音量 / 媒体</h2>
  <div class="grid g3">
    <button class="btn tonal" data-vol="down" data-repeat="1">音量 －</button>
    <button class="btn tonal" data-vol="mute">静音</button>
    <button class="btn tonal" data-vol="up" data-repeat="1">音量 ＋</button>
    <button class="btn tonal" data-media="prev">上一曲</button>
    <button class="btn tonal" data-media="play_pause">播放/暂停</button>
    <button class="btn tonal" data-media="next">下一曲</button>
  </div>
</section>

<section class="card">
  <h2>电脑控制</h2>
  <div class="grid g3">
    <button class="btn tonal" data-power="lock">锁屏</button>
    <button class="btn tonal" data-power="monitor_off">关闭屏幕</button>
    <button class="btn error-tonal" data-power="sleep">休眠</button>
  </div>
  <div style="margin-top:12px;">
    <div class="field">
      <input type="text" id="urlText" placeholder=" " inputmode="url" autocomplete="off" autocapitalize="off" autocorrect="off">
      <label for="urlText">输入网址，在电脑浏览器打开</label>
    </div>
    <button class="btn filled block" id="btnOpenUrl" style="margin-top:12px;">在电脑上打开</button>
  </div>
</section>
<div id="toast"></div>

<script>
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));

// ---------- MD3 水波纹 ----------
document.addEventListener('pointerdown', e => {
  const el = e.target && e.target.closest ? e.target.closest('.btn,.chip') : null;
  if (!el || el.disabled) return;
  const r = el.getBoundingClientRect();
  const d = Math.max(r.width, r.height) * 2.2;
  const s = document.createElement('span');
  s.className = 'ripple';
  s.style.width = s.style.height = d + 'px';
  s.style.left = (e.clientX - r.left - d / 2) + 'px';
  s.style.top = (e.clientY - r.top - d / 2) + 'px';
  el.appendChild(s);
  setTimeout(() => s.remove(), 520);
});

// ---------- 提示 & 状态 ----------
let toastTimer = null;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 1800);
}

let online = null;
function setOnline(ok, text) {
  const dot = $('#statusDot'), st = $('#statusText');
  online = ok;
  dot.className = ok ? 'ok' : 'bad';
  st.textContent = ok ? (text || '已连接') : '连接断开';
}

async function post(path, body) {
  try {
    const r = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body || {})
    });
    if (!r.ok) { setOnline(false, '出错'); return null; }
    const j = await r.json();
    if (j && j.ok === false) toast(j.error || '操作失败');
    return j;
  } catch (e) {
    setOnline(false);
    return null;
  }
}

// ---------- 电脑端横幅 & 在线轮询 ----------
const isDesktop = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
if (isDesktop) $('#banner').style.display = 'block';
let pcInfo = null;

function renderBanner() {
  if (!isDesktop || !pcInfo) return;
  const ips = (pcInfo.ips && pcInfo.ips.length) ? pcInfo.ips : [location.hostname];
  $('#lanUrls').textContent = ips.map(ip => 'http://' + ip + ':' + location.port).join('  或  ');
}

async function poll() {
  try {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 2500);
    const r = await fetch('/api/info', {cache: 'no-store', signal: ctl.signal});
    clearTimeout(timer);
    if (!r.ok) throw new Error('bad');
    pcInfo = await r.json();
    setOnline(true, '在线 · ' + pcInfo.hostname);
    renderBanner();
  } catch (e) {
    setOnline(false);
  }
}

// ---------- 触控板手势 ----------
const pad = $('#pad');
const pointers = new Map();
let tapStart = 0, singleMoved = 0, lastX = 0, lastY = 0;
let twoMode = false, twoMoved = 0, twoLastY = 0;
let dragHold = false;

let sensValue = parseFloat(localStorage.getItem('remote_sens') || '2');
if (!(sensValue >= 0.5 && sensValue <= 5)) sensValue = 2;
const sensEl = $('#sens');
sensEl.value = sensValue;
$('#sensVal').textContent = sensValue.toFixed(1);
sensEl.addEventListener('input', () => {
  sensValue = parseFloat(sensEl.value);
  $('#sensVal').textContent = sensValue.toFixed(1);
  localStorage.setItem('remote_sens', sensValue);
});

// 鼠标相对移动（合并积压的位移，避免请求堆积）
let pendX = 0, pendY = 0, moving = false;
function queueMove(dx, dy) {
  pendX += dx; pendY += dy;
  if (!moving) sendMove();
}
async function sendMove() {
  moving = true;
  while (true) {
    const dx = Math.round(pendX), dy = Math.round(pendY);
    if (!dx && !dy) break;
    pendX -= dx; pendY -= dy;
    const r = await post('/api/mouse/move', {dx: dx, dy: dy});
    if (!r) break;
  }
  moving = false;
}

// 双指滚轮：每累计约 44px 发一格（120）
let scrollAcc = 0, pendWheel = 0, wheelBusy = false;
function sign(v) { return v > 0 ? 1 : (v < 0 ? -1 : 0); }
function flushScroll() {
  while (Math.abs(scrollAcc) >= 44) {
    const s = sign(scrollAcc);
    scrollAcc -= s * 44;
    pendWheel += s * 120;
  }
  if (pendWheel && !wheelBusy) sendWheel();
}
async function sendWheel() {
  wheelBusy = true;
  while (pendWheel) {
    const d = pendWheel; pendWheel = 0;
    const r = await post('/api/mouse/scroll', {delta: d});
    if (!r) { pendWheel = 0; break; }
  }
  wheelBusy = false;
}

function avgY() {
  let s = 0;
  pointers.forEach(p => { s += p.y; });
  return s / pointers.size;
}

pad.addEventListener('pointerdown', e => {
  e.preventDefault();
  try { pad.setPointerCapture(e.pointerId); } catch (_) {}
  pointers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (pointers.size === 1) {
    twoMode = false; singleMoved = 0; tapStart = performance.now();
    lastX = e.clientX; lastY = e.clientY;
  } else if (pointers.size === 2) {
    twoMode = true; twoMoved = 0; twoLastY = avgY();
  }
});

pad.addEventListener('pointermove', e => {
  const p = pointers.get(e.pointerId);
  if (!p) return;
  p.x = e.clientX; p.y = e.clientY;
  if (pointers.size === 1 && !twoMode) {
    const dx = e.clientX - lastX, dy = e.clientY - lastY;
    lastX = e.clientX; lastY = e.clientY;
    singleMoved += Math.abs(dx) + Math.abs(dy);
    if (dx || dy) queueMove(dx * sensValue, dy * sensValue);
  } else if (pointers.size >= 2) {
    const y = avgY();
    const dy = y - twoLastY;
    twoLastY = y;
    twoMoved += Math.abs(dy);
    scrollAcc += dy * 1.6;
    flushScroll();
  }
});

function padEnd(e) {
  if (!pointers.has(e.pointerId)) return;
  pointers.delete(e.pointerId);
  if (pointers.size === 0) {
    const dur = performance.now() - tapStart;
    if (!twoMode) {
      // 单指轻点 = 左键
      if (singleMoved < 12 && dur < 320 && !dragHold) post('/api/mouse/click', {button: 'left'});
    } else {
      // 双指轻点 = 右键
      if (twoMoved < 14 && dur < 400) post('/api/mouse/click', {button: 'right'});
    }
    twoMode = false;
  }
}
pad.addEventListener('pointerup', padEnd);
pad.addEventListener('pointercancel', padEnd);
pad.addEventListener('contextmenu', e => e.preventDefault());

// ---------- 鼠标按钮 ----------
$$('[data-click]').forEach(b => b.addEventListener('click', () => {
  const k = b.dataset.click;
  if (k === 'double') post('/api/mouse/click', {button: 'left', count: 2});
  else post('/api/mouse/click', {button: k});
}));

const btnHold = $('#btnHold');
btnHold.addEventListener('click', () => {
  if (!dragHold) {
    post('/api/mouse/down', {button: 'left'});
    dragHold = true;
    btnHold.classList.add('red-on');
    btnHold.textContent = '松开左键';
  } else {
    post('/api/mouse/up', {button: 'left'});
    dragHold = false;
    btnHold.classList.remove('red-on');
    btnHold.textContent = '按住左键';
  }
});

// ---------- 按住连发（滚轮 / 方向键 / 音量） ----------
function bindRepeat(el, fn) {
  let holdT = null, timer = null, active = false;
  const start = e => {
    if (active) return;
    e.preventDefault();
    active = true;
    try { el.setPointerCapture(e.pointerId); } catch (_) {}
    el.classList.add('pressed');
    fn();
    holdT = setTimeout(() => { timer = setInterval(fn, 110); }, 380);
  };
  const stop = () => {
    if (!active) return;
    active = false;
    clearTimeout(holdT); clearInterval(timer);
    holdT = null; timer = null;
    el.classList.remove('pressed');
  };
  el.addEventListener('pointerdown', start);
  el.addEventListener('pointerup', stop);
  el.addEventListener('pointercancel', stop);
  el.addEventListener('lostpointercapture', stop);
}

$$('[data-scroll]').forEach(b => bindRepeat(b, () => post('/api/mouse/scroll', {delta: Number(b.dataset.scroll)})));

// ---------- 按键 ----------
const VK = {
  enter: 0x0D, esc: 0x1B, tab: 0x09, backspace: 0x08, delete: 0x2E, space: 0x20,
  left: 0x25, up: 0x26, right: 0x27, down: 0x28, home: 0x24, end: 0x23, pgup: 0x21, pgdn: 0x22,
  f1: 0x70, f2: 0x71, f3: 0x72, f4: 0x73, f5: 0x74, f6: 0x75, f7: 0x76, f8: 0x77, f9: 0x78, f10: 0x79, f11: 0x7A, f12: 0x7B
};
function vkOf(name) {
  if (VK[name] !== undefined) return VK[name];
  return name.toUpperCase().charCodeAt(0);
}
$$('[data-vk],[data-key]').forEach(b => {
  const name = b.dataset.vk || b.dataset.key;
  const mods = (b.dataset.mods || '').split(',').filter(Boolean);
  const payload = {vk: vkOf(name), mods: mods};
  const fire = () => post('/api/key', payload);
  if (b.dataset.repeat) bindRepeat(b, fire);
  else b.addEventListener('click', fire);
});

// ---------- 键盘输入 ----------
const typeText = $('#typeText');
$('#typeForm').addEventListener('submit', e => {
  e.preventDefault();
  const v = typeText.value;
  if (!v) return;
  post('/api/type', {text: v});
  typeText.value = '';
  typeText.focus();
});
$('#btnTypeEnter').addEventListener('click', () => {
  post('/api/type', {text: typeText.value + '\n'});
  typeText.value = '';
  typeText.focus();
});

// ---------- 音量 / 媒体 / 电源 ----------
$$('[data-vol]').forEach(b => {
  const a = b.dataset.vol;
  const fire = () => post('/api/volume', {action: a});
  if (b.dataset.repeat) bindRepeat(b, fire);
  else b.addEventListener('click', fire);
});
$$('[data-media]').forEach(b => b.addEventListener('click', () => post('/api/media', {action: b.dataset.media})));
$$('[data-power]').forEach(b => b.addEventListener('click', () => {
  const a = b.dataset.power;
  if (a === 'sleep' && !confirm('让电脑进入休眠？')) return;
  post('/api/power', {action: a});
}));

// ---------- 在电脑上打开网址 ----------
const urlText = $('#urlText');
$('#btnOpenUrl').addEventListener('click', async () => {
  const v = urlText.value.trim();
  if (!v) return;
  const r = await post('/api/openurl', {url: v});
  if (r && r.ok) toast('已在电脑上打开');
});
urlText.addEventListener('keydown', e => {
  if (e.key === 'Enter') { e.preventDefault(); $('#btnOpenUrl').click(); }
});

// ---------- 停止电脑端服务（仅电脑本机页面显示） ----------
$('#btnStop').addEventListener('click', async () => {
  if (!confirm('确定停止电脑端的遥控服务吗？之后需要重新双击“启动遥控器.bat”。')) return;
  await post('/api/shutdown', {});
  setOnline(false);
  toast('服务已停止，可关闭本页面');
});

poll();
setInterval(poll, 3000);
</script>
</body>
</html>
'''


# =====================================================================
# HTTP 服务
# =====================================================================
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PhoneRemote/" + VERSION
    sys_version = ""

    def log_message(self, fmt, *args):
        msg = fmt % args
        if "/api/info" in msg:
            return
        try:
            sys.stdout.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
            sys.stdout.flush()
        except Exception:
            pass

    def _send(self, code, body=b"", ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _info(self):
        w, h = screen_size()
        x, y = cursor_pos()
        return {
            "ok": True,
            "version": VERSION,
            "hostname": socket.gethostname(),
            "ips": IPS,
            "port": self.server.server_address[1],
            "width": w,
            "height": h,
            "cursor": [x, y],
        }

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path in ("/", "/index.html"):
                self._send(200, PAGE_HTML, "text/html; charset=utf-8")
            elif path == "/api/info":
                self._send(200, json.dumps(self._info(), ensure_ascii=False))
            elif path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
            else:
                self._send(404, json.dumps({"ok": False, "error": "not found"}))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length > 65536:
                self._send(413, json.dumps({"ok": False, "error": "request too large"}))
                return
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(data, dict):
                    data = {}
            except Exception:
                data = {}

            if path == "/api/shutdown":
                self._send(200, json.dumps({"ok": True}))
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return

            with ACTION_LOCK:
                self._dispatch(path, data)
            self._send(200, json.dumps({"ok": True}))
        except ValueError as e:
            self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as e:
            try:
                self._send(500, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            except Exception:
                pass

    def _dispatch(self, path, data):
        if path == "/api/mouse/move":
            dx = float(data.get("dx", 0) or 0)
            dy = float(data.get("dy", 0) or 0)
            dx = max(-3000.0, min(3000.0, dx))
            dy = max(-3000.0, min(3000.0, dy))
            mouse_move_rel(dx, dy)
        elif path == "/api/mouse/click":
            mouse_click(str(data.get("button", "left")), int(data.get("count", 1) or 1))
        elif path == "/api/mouse/down":
            mouse_down(str(data.get("button", "left")))
        elif path == "/api/mouse/up":
            mouse_up(str(data.get("button", "left")))
        elif path == "/api/mouse/scroll":
            mouse_scroll(int(data.get("delta", 0) or 0))
        elif path == "/api/key":
            key_combo(int(data.get("vk", 0) or 0), data.get("mods") or [])
        elif path == "/api/type":
            text = str(data.get("text", ""))
            if len(text) > 500:
                raise ValueError("一次最多输入 500 个字符，长文字请用电脑上的 Ctrl+V")
            send_text(text)
        elif path == "/api/volume":
            action = data.get("action")
            steps = int(data.get("steps", 1) or 1)
            if action == "up":
                press_vk_n(VK_VOLUME_UP, steps)
            elif action == "down":
                press_vk_n(VK_VOLUME_DOWN, steps)
            elif action == "mute":
                press_vk(VK_VOLUME_MUTE)
            else:
                raise ValueError("未知音量操作")
        elif path == "/api/media":
            action = str(data.get("action", ""))
            m = {
                "play_pause": VK_MEDIA_PLAY_PAUSE,
                "next": VK_MEDIA_NEXT_TRACK,
                "prev": VK_MEDIA_PREV_TRACK,
                "stop": VK_MEDIA_STOP,
            }
            if action not in m:
                raise ValueError("未知媒体操作")
            press_vk(m[action])
        elif path == "/api/power":
            action = str(data.get("action", ""))
            if action == "lock":
                lock_workstation()
            elif action == "monitor_off":
                monitor_off()
            elif action == "sleep":
                sleep_pc()
            else:
                raise ValueError("未知电源操作")
        elif path == "/api/openurl":
            open_url(str(data.get("url", "")))
        else:
            raise ValueError("未知接口: " + path)


def main():
    global IPS
    args = sys.argv[1:]

    if "--firewall" in args:
        add_firewall_rule()
        return

    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    open_browser = "--open" in args or "-o" in args

    IPS = local_ips()
    port = pick_port()
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError as e:
        print("启动失败：端口 %d 无法监听（%s）" % (port, e))
        return
    server.daemon_threads = True

    print("=" * 58)
    print("  手机遥控器已启动（保持本窗口打开，关闭窗口即停止服务）")
    print("=" * 58)
    if IPS:
        for ip in IPS:
            print("  手机浏览器访问：  http://%s:%d" % (ip, port))
    else:
        print("  未检测到局域网 IP，请检查网络连接")
    print("  电脑本机访问：    http://127.0.0.1:%d" % port)
    print("-" * 58)
    print("  手机需和电脑连同一个 WiFi / 热点；若手机打不开，")
    print("  请允许 Windows 防火墙弹窗，或运行 放行防火墙.bat。")
    print("=" * 58)
    sys.stdout.flush()

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open("http://127.0.0.1:%d/" % port)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        print("服务已停止。")


if __name__ == "__main__":
    main()