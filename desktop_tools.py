# -*- coding: utf-8 -*-
"""桌面工具（P2）：截图 / 窗口列表 / 窗口聚焦。"""
import os
import sys
import time
from typing import Any, Dict, List

_BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
_DEFAULT_OUT = os.path.join(_BASE, "screenshots") if getattr(sys, "frozen", False) else os.path.join(_BASE, "logs", "screenshots")


def _cfg() -> dict:
    try:
        import json
        with open(os.path.join(_BASE, "config.json"), encoding="utf-8") as f:
            return (json.load(f).get("screenshot") or {})
    except Exception:
        return {}


def _out_dir() -> str:
    d = str(_cfg().get("dir") or _DEFAULT_OUT)
    os.makedirs(d, exist_ok=True)
    return d


def _cleanup() -> None:
    """超过最大数量时删除最早的截图。"""
    try:
        limit = int(_cfg().get("max_count") or 50)
        d = _out_dir()
        files = [os.path.join(d, f) for f in os.listdir(d)
                 if f.lower().endswith((".png", ".jpg", ".jpeg"))
                 and f.startswith(("screen_", "window_", "clip_"))]
        files.sort(key=lambda x: os.path.getmtime(x))
        while len(files) > limit:
            old = files.pop(0)
            try:
                os.remove(old)
            except Exception:
                pass
    except Exception:
        pass


def _out(prefix: str) -> str:
    path = os.path.join(_out_dir(), f"{prefix}_{int(time.time() * 1000)}.png").replace("\\", "/")
    _cleanup()
    return path


def _attach_image(path: str) -> str:
    """把截图登记为随消息传入的图片；失败返回空串。"""
    try:
        import media_reader as _mr
        b64, meta = _mr.media_image_to_base64(path)
        if b64:
            _mr.register_media("image", path, b64, meta)
            return "图片已随本消息传入，可直接查看（无需再调 read_media）。"
        return "（图片过大或转码失败，已降级为仅路径）"
    except Exception as e:
        return f"（图片随消息传入失败：{e}）"


def screenshot_full() -> str:
    try:
        import mss
        path = _out("screen")
        with mss.mss() as sct:
            mon = sct.monitors[0]
            shot = sct.grab(mon)
            mss.tools.to_png(shot.rgb, shot.size, output=path)
        _cleanup()
        return f"截图已保存：{path}\n{_attach_image(path)}"
    except Exception as e:
        return f"❌ 全屏截图失败: {e}"


def _find_window(title_part: str):
    import win32gui
    found = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        t = win32gui.GetWindowText(hwnd)
        if t and title_part.lower() in t.lower():
            found.append((hwnd, t))
    win32gui.EnumWindows(_cb, None)
    return found[0] if found else None


def list_windows() -> str:
    try:
        import win32gui
        items = []

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            t = win32gui.GetWindowText(hwnd)
            if t:
                items.append(t)
        win32gui.EnumWindows(_cb, None)
        return "\n".join(items[:80]) or "(无可见窗口)"
    except Exception as e:
        return f"❌ 列举窗口失败: {e}"


def focus_window(title: str) -> str:
    try:
        import win32gui, win32process, win32api
        w = _find_window(str(title or ""))
        if not w:
            return f"❌ 未找到窗口: {title}"
        hwnd = w[0]
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, 9)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        if win32gui.GetForegroundWindow() != hwnd:
            fg = win32gui.GetForegroundWindow()
            cur_tid = win32api.GetCurrentThreadId()
            fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
            attached = False
            try:
                if fg_tid and fg_tid != cur_tid:
                    win32process.AttachThreadInput(cur_tid, fg_tid, True)
                    attached = True
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
            finally:
                if attached:
                    try:
                        win32process.AttachThreadInput(cur_tid, fg_tid, False)
                    except Exception:
                        pass
        ok = win32gui.GetForegroundWindow() == hwnd
        return (f"✅ 已聚焦窗口: {w[1]}" if ok else
                f"⚠️ 已请求聚焦 {w[1]}，但系统未将其置前（可能被前台锁/最小化策略拦截）")
    except Exception as e:
        return f"❌ 聚焦失败: {e}"


def screenshot_window(title: str) -> str:
    try:
        import mss, win32gui
        w = _find_window(str(title or ""))
        if not w:
            return f"❌ 未找到窗口: {title}"
        hwnd = w[0]
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, 9)
        else:
            win32gui.ShowWindow(hwnd, 9)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        time.sleep(0.5)
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        try:
            import ctypes
            from ctypes import wintypes
            _rc = wintypes.RECT()
            _hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                hwnd, 9, ctypes.byref(_rc), ctypes.sizeof(_rc))
            if _hr == 0 and _rc.right > _rc.left and _rc.bottom > _rc.top:
                left, top, right, bottom = _rc.left, _rc.top, _rc.right, _rc.bottom
        except Exception:
            pass
        if right - left < 60 or bottom - top < 40:
            return f"⚠️ 窗口 {w[1]} 尺寸过小（{right-left}x{bottom-top}），可能被最小化/隐藏；已取消截图"
        path = _out("window")
        with mss.mss() as sct:
            shot = sct.grab({"left": left, "top": top, "width": max(1, right - left), "height": max(1, bottom - top)})
            mss.tools.to_png(shot.rgb, shot.size, output=path)
        _cleanup()
        return f"窗口截图已保存：{path}（{w[1]}）\n{_attach_image(path)}"
    except Exception as e:
        return f"❌ 窗口截图失败: {e}"


_UIA_READY = set()


def _uia_init() -> object:
    import threading
    import uiautomation as auto
    tid = threading.get_ident()
    if tid not in _UIA_READY:
        try:
            auto.UIAutomationInitializerInThread()
        except Exception:
            pass
        _UIA_READY.add(tid)
    auto.SetGlobalSearchTimeout(5)
    return auto


def _uia_window(auto, title: str):
    if not title:
        return auto.GetForegroundControl()
    try:
        root = auto.GetRootControl()
        for w in root.GetChildren():
            try:
                nm = str(w.Name or "")
                if title.lower() in nm.lower():
                    return w
            except Exception:
                continue
    except Exception:
        pass
    return None


def _uia_walk(ctrl, out: list, max_items: int, depth: int = 0):
    if len(out) >= max_items or depth > 14:
        return
    try:
        ct = ctrl.ControlTypeName
        nm = str(ctrl.Name or "")
        aid = str(ctrl.AutomationId or "")
        r = ctrl.BoundingRectangle
        rect = f"{r.left},{r.top},{r.right},{r.bottom}"
        out.append({"type": ct, "name": nm, "id": aid, "rect": rect})
    except Exception:
        return
    try:
        kids = ctrl.GetChildren()
    except Exception:
        return
    for k in kids:
        _uia_walk(k, out, max_items, depth + 1)
        if len(out) >= max_items:
            break


def uia_tree(title: str, max_items: int = 100) -> str:
    try:
        auto = _uia_init()
        win = _uia_window(auto, str(title or ""))
        if not win:
            return f"❌ 未找到窗口: {title}"
        out = []
        _uia_walk(win, out, max(1, int(max_items or 100)))
        lines = [f"窗口: {win.Name}（{len(out)} 项，UIAutomation）"]
        for x in out:
            lines.append(f"{x['type']} | {x['name']} | id={x['id']} | rect={x['rect']}")
        return "\n".join(lines)
    except Exception as e:
        return f"❌ UIA 读取控件失败: {e}"


def _uia_find(win, name: str, automation_id: str, max_items: int = 4000):
    found = []
    def _walk(ctrl, depth=0):
        if found or depth > 14:
            return
        try:
            nm = str(ctrl.Name or "")
            aid = str(ctrl.AutomationId or "")
            if (name and name in nm) or (automation_id and automation_id == aid):
                found.append(ctrl)
                return
        except Exception:
            pass
        try:
            kids = ctrl.GetChildren()
        except Exception:
            return
        for k in kids:
            _walk(k, depth + 1)
            if found:
                return
    _walk(win)
    return found[0] if found else None


def uia_action(title: str, action: str = "click", name: str = "", automation_id: str = "", text: str = "") -> str:
    try:
        auto = _uia_init()
        win = _uia_window(auto, str(title or ""))
        if not win:
            return f"❌ 未找到窗口: {title}"
        ctrl = _uia_find(win, str(name or ""), str(automation_id or ""))
        if not ctrl:
            return f"❌ 未找到控件: name={name!r} id={automation_id!r}"
        act = str(action or "click").lower()
        if act == "set_text":
            try:
                vp = ctrl.GetValuePattern()
                vp.SetValue(str(text or ""))
                return f"✅ 已设置控件文本: {ctrl.Name}"
            except Exception:
                try:
                    ctrl.Click()
                    ctrl.SendKeys(str(text or ""), waitTime=0.1)
                    return f"✅ 已输入（SendKeys）: {ctrl.Name}"
                except Exception as e:
                    return f"❌ 设置文本失败: {e}"
        if act in ("click", "invoke"):
            try:
                ip = ctrl.GetInvokePattern()
                ip.Invoke()
                return f"✅ 已调用控件: {ctrl.Name}"
            except Exception:
                try:
                    ctrl.Click()
                    return f"✅ 已点击控件: {ctrl.Name}"
                except Exception as e:
                    return f"❌ 点击失败: {e}"
        return f"❌ 不支持的操作: {action}（支持 click / set_text）"
    except Exception as e:
        return f"❌ UIA 操作失败: {e}"


def dispatch(name: str, params: Dict[str, Any]) -> str:
    p = params or {}
    if name == "screenshot_full":
        return screenshot_full()
    if name == "screenshot_window":
        return screenshot_window(str(p.get("title") or ""))
    if name == "list_windows":
        return list_windows()
    if name == "focus_window":
        return focus_window(str(p.get("title") or ""))
    if name == "mouse_click":
        return mouse_click(p.get("x"), p.get("y"), str(p.get("button") or "left"),
                           bool(p.get("double")), bool(p.get("raw")))
    if name == "key_type":
        return key_type(str(p.get("text") or ""))
    if name == "hotkey":
        return hotkey(str(p.get("keys") or ""))
    if name == "clipboard_write":
        return clipboard_write(str(p.get("text") or ""))
    if name == "clipboard_read":
        return clipboard_read()
    if name == "clipboard_write_image":
        return clipboard_write_image(str(p.get("path") or ""))
    if name == "clipboard_read_image":
        return clipboard_read_image(str(p.get("path") or ""))
    if name == "uia_tree":
        return uia_tree(str(p.get("title") or ""), int(p.get("max_items") or 100))
    if name == "uia_action":
        return uia_action(str(p.get("title") or ""), str(p.get("action") or "click"),
                          str(p.get("name") or ""), str(p.get("automation_id") or ""),
                          str(p.get("text") or ""))
    if name == "screen_info":
        return screen_info()
    if name == "wechat_search_contact":
        return wechat_search_contact(str(p.get("name") or ""))
    if name == "ui_tree":
        return ui_tree(str(p.get("title") or ""))
    return f"❌ 未知桌面工具: {name}"


def _vk(name: str) -> int:
    import win32api
    key = str(name or "").strip().lower()
    mapping = {
        "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
        "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
        "delete": 0x2E, "home": 0x24, "end": 0x23, "up": 0x26, "down": 0x28,
        "left": 0x25, "right": 0x27,
        **{f"f{i}": 0x6F + i for i in range(1, 13)},
    }
    if key in mapping:
        return mapping[key]
    if len(key) == 1:
        return ord(key.upper())
    raise ValueError(f"未知按键: {name}")


def clipboard_write(text: str) -> str:
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(str(text or ""), win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return f"✅ 已写入剪贴板（{len(str(text or ''))} 字符）"
    except Exception as e:
        return f"❌ 写剪贴板失败: {e}"


def clipboard_write_image(path: str) -> str:
    """把图片文件写入剪贴板（CF_DIB），可在微信/Word 等直接 Ctrl+V 粘贴图片。"""
    try:
        import io, win32clipboard, win32con
        from PIL import Image
        ap = str(path or "").strip()
        if not os.path.exists(ap):
            return f"❌ 图片不存在: {ap}"
        im = Image.open(ap).convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "BMP")
        data = buf.getvalue()[14:]  # 去掉 BMP 文件头，保留 DIB
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_DIB, data)
        finally:
            win32clipboard.CloseClipboard()
        return f"✅ 图片已写入剪贴板（{im.width}x{im.height}），可直接 Ctrl+V 粘贴"
    except Exception as e:
        return f"❌ 写图片剪贴板失败: {e}"


def clipboard_read_image(path: str = "") -> str:
    """把剪贴板里的位图保存为 PNG；未给 path 则存到 screenshots/clip_*.png。"""
    try:
        import win32clipboard, win32con
        from PIL import Image
        import io
        win32clipboard.OpenClipboard()
        try:
            data = win32clipboard.GetClipboardData(win32con.CF_DIB)
        finally:
            win32clipboard.CloseClipboard()
        im = Image.open(io.BytesIO(data))
        out = str(path or "").strip() or os.path.join(_out_dir(), f"clip_{int(time.time() * 1000)}.png").replace("\\", "/")
        im.save(out, "PNG")
        return f"✅ 剪贴板图片已保存：{out}\n{_attach_image(out)}"
    except Exception as e:
        return f"❌ 读取图片剪贴板失败: {e}"


def clipboard_read() -> str:
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            data = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
        return str(data or "")
    except Exception as e:
        return f"❌ 读剪贴板失败: {e}"


def _screen_scale():
    """返回虚拟屏幕的物理/逻辑比例和逻辑原点；兼容多显示器与 DPI 缩放。"""
    try:
        import mss, win32api
        with mss.mss() as sct:
            mon = sct.monitors[0]
            pw, ph = int(mon["width"]), int(mon["height"])
        lw = int(win32api.GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
        lh = int(win32api.GetSystemMetrics(79))
        lx = int(win32api.GetSystemMetrics(76))  # SM_XVIRTUALSCREEN
        ly = int(win32api.GetSystemMetrics(77))
        sx = lw / pw if pw else 1.0
        sy = lh / ph if ph else 1.0
        return sx, sy, pw, ph, lw, lh, lx, ly
    except Exception:
        return 1.0, 1.0, 0, 0, 0, 0, 0, 0


def screen_info() -> str:
    try:
        import mss, win32api
        with mss.mss() as sct:
            mons = list(sct.monitors)
        sx, sy, pw, ph, lw, lh, lx, ly = _screen_scale()
        prim = mons[1] if len(mons) > 1 else (mons[0] if mons else {})
        return (f"虚拟屏幕物理: {pw}x{ph}；虚拟屏幕逻辑: {lw}x{lh}（逻辑原点 {lx},{ly}）；"
                f"缩放 x={sx:.3f}, y={sy:.3f}；显示器数={max(0, len(mons) - 1)}；"
                f"主屏物理: {prim.get('width', '?')}x{prim.get('height', '?')}")
    except Exception as e:
        return f"❌ 读取屏幕信息失败: {e}"


def mouse_click(x, y, button: str = "left", double: bool = False, raw: bool = False) -> str:
    try:
        import win32api, win32con, time as _t
        px, py = int(x), int(y)
        if str(raw).lower() not in ("1", "true", "yes"):
            sx, sy, _pw, _ph, _lw, _lh, lx, ly = _screen_scale()
            px, py = int(round(lx + px * sx)), int(round(ly + py * sy))
        win32api.SetCursorPos((px, py))
        down, up = ((win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP)
                    if str(button).lower() != "right"
                    else (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP))
        for i in range(2 if str(double).lower() in ("1", "true", "yes") else 1):
            win32api.mouse_event(down, 0, 0, 0, 0)
            win32api.mouse_event(up, 0, 0, 0, 0)
            if i == 0:
                _t.sleep(0.08)
        return f"✅ 已点击 ({x},{y}) → 实际 ({px},{py}) {button}{' 双击' if double else ''}"
    except Exception as e:
        return f"❌ 点击失败: {e}"


def wechat_search_contact(name: str = "") -> str:
    """聚焦微信 → Ctrl+F 搜索 → 输入联系人 → 截图返回结果（不自动按 Enter，避免误进会话）。"""
    try:
        f = focus_window("微信")
        if f.startswith("❌"):
            return f
        import time as _t
        _t.sleep(0.3)
        hotkey("ctrl+f")
        _t.sleep(0.5)
        if str(name or "").strip():
            # 旧搜索词可能残留：先全选，再粘贴覆盖，避免重复累积
            hotkey("ctrl+a")
            _t.sleep(0.1)
            key_type(str(name))
            _t.sleep(1.0)
        r = screenshot_full()
        return f"已在微信搜索框输入 {name!r}，请查看截图确认目标后点击；{r}"
    except Exception as e:
        return f"❌ 微信搜索失败: {e}"


def key_type(text: str) -> str:
    """用剪贴板 + Ctrl+V 输入，避免中文/特殊字符逐个模拟失败。"""
    try:
        import win32api, win32con, time as _t
        w = clipboard_write(str(text or ""))
        if w.startswith("❌"):
            return w
        vk_ctrl, vk_v = 0x11, 0x56
        win32api.keybd_event(vk_ctrl, 0, 0, 0)
        win32api.keybd_event(vk_v, 0, 0, 0)
        win32api.keybd_event(vk_v, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32api.keybd_event(vk_ctrl, 0, win32con.KEYEVENTF_KEYUP, 0)
        _t.sleep(0.1)
        return f"✅ 已输入 {len(str(text or ''))} 字符（剪贴板粘贴）"
    except Exception as e:
        return f"❌ 输入失败: {e}"


def hotkey(keys: str) -> str:
    try:
        import win32api, win32con, time as _t
        parts = [x for x in str(keys or "").replace(" ", "").split("+") if x]
        if not parts:
            return "❌ hotkey 需要组合键，如 ctrl+s"
        vks = [ _vk(x) for x in parts ]
        for v in vks:
            win32api.keybd_event(v, 0, 0, 0)
        for v in reversed(vks):
            win32api.keybd_event(v, 0, win32con.KEYEVENTF_KEYUP, 0)
        _t.sleep(0.05)
        return f"✅ 已发送组合键 {keys}"
    except Exception as e:
        return f"❌ 组合键失败: {e}"


def ui_tree(title: str, max_items: int = 80) -> str:
    try:
        import win32gui, win32con
        w = _find_window(str(title or ""))
        if not w:
            return f"❌ 未找到窗口: {title}"
        out = []

        def _cb(hwnd, _):
            if len(out) >= max_items:
                return
            text = win32gui.GetWindowText(hwnd)
            cls = win32gui.GetClassName(hwnd)
            if text or cls:
                out.append(f"{hwnd} | {cls} | {text}")
        win32gui.EnumChildWindows(w[0], _cb, None)
        return f"窗口: {w[1]}（{len(out)} 项）\n" + "\n".join(out)
    except Exception as e:
        return f"❌ 读取控件失败: {e}"
def key_type(text: str) -> str:
    """用剪贴板 + Ctrl+V 输入，避免中文/特殊字符逐个模拟失败。"""
    try:
        import win32api, win32con, time as _t
        w = clipboard_write(str(text or ""))
        if w.startswith("❌"):
            return w
        vk_ctrl, vk_v = 0x11, 0x56
        win32api.keybd_event(vk_ctrl, 0, 0, 0)
        win32api.keybd_event(vk_v, 0, 0, 0)
        win32api.keybd_event(vk_v, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32api.keybd_event(vk_ctrl, 0, win32con.KEYEVENTF_KEYUP, 0)
        _t.sleep(0.1)
        return f"✅ 已输入 {len(str(text or ''))} 字符（剪贴板粘贴）"
    except Exception as e:
        return f"❌ 输入失败: {e}"


def hotkey(keys: str) -> str:
    try:
        import win32api, win32con, time as _t
        parts = [x for x in str(keys or "").replace(" ", "").split("+") if x]
        if not parts:
            return "❌ hotkey 需要组合键，如 ctrl+s"
        vks = [ _vk(x) for x in parts ]
        for v in vks:
            win32api.keybd_event(v, 0, 0, 0)
        for v in reversed(vks):
            win32api.keybd_event(v, 0, win32con.KEYEVENTF_KEYUP, 0)
        _t.sleep(0.05)
        return f"✅ 已发送组合键 {keys}"
    except Exception as e:
        return f"❌ 组合键失败: {e}"


def ui_tree(title: str, max_items: int = 80) -> str:
    try:
        import win32gui, win32con
        w = _find_window(str(title or ""))
        if not w:
            return f"❌ 未找到窗口: {title}"
        out = []

        def _cb(hwnd, _):
            if len(out) >= max_items:
                return
            text = win32gui.GetWindowText(hwnd)
            cls = win32gui.GetClassName(hwnd)
            if text or cls:
                out.append(f"{hwnd} | {cls} | {text}")
        win32gui.EnumChildWindows(w[0], _cb, None)
        return f"窗口: {w[1]}（{len(out)} 项）\n" + "\n".join(out)
    except Exception as e:
        return f"❌ 读取控件失败: {e}"
