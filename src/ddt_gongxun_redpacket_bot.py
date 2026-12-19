#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
弹弹堂（体验服 Flash - 糖果游戏浏览器）「5级功勋红包」全自动脚本

功能
  1. 自动点「开启」开 5级功勋红包
  2. 开完看左边奖励格：只把「强化石4级」和 4 类「极武器」点进背包
     （极·黑白家电 / 极·畅通利器 / 极·医用工具箱 / 极·司马砸缸 / 极·牛顿水果篮 的基础款；红包只出基础武器）
  3. 其余奖励一律点「全部出售」
  4. 底部 5级红包数量为 0 时：点「现有功勋」→ 快速购买 → 5级 → 购买

依赖：Windows + Python 3.10+；pip install pillow numpy
运行前：把游戏里的「开启功勋红包」窗口打开（就是你截图那个样子），并选中 5 级；
**保持「连续开启」勾上**（连续开启会自动连续开，满了会自动停，不用手动一轮轮点）。

用法：
  python ddt_gongxun_redpacket_bot.py --list-windows
  python ddt_gongxun_redpacket_bot.py --dry-run         # 只截图 + 识别，不点
  python ddt_gongxun_redpacket_bot.py --run --rounds 50 # 真正执行
  python ddt_gongxun_redpacket_bot.py --run --window-title 大号

所有坐标以 1627x814 的窗口截图为基准（脚本会按当前窗口大小自动缩放）。
如果窗口不一样大，先 --dry-run 看 bot_dryrun.png 里的坐标框。
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent if HERE.name == "src" else HERE
TPL_DIR = PROJECT_ROOT / "assets" / "gongxun_templates"
POPUP_REF_PATH = PROJECT_ROOT / "assets" / "gongxun_popup_ref.png"
OUT_DIR = PROJECT_ROOT / "output"
OCR_PS1 = PROJECT_ROOT / "src" / "ocr_text.ps1"
OCR_WORDS_PS1 = PROJECT_ROOT / "src" / "ocr_words.ps1"
BASE_W, BASE_H = 1627, 814

# 坐标基准：绑定的 MacromediaFlashPlayerActiveX 子窗口截图（1000x600）
# 之前按 1627x814 的 TangoWeb 整窗截图量的坐标已不再适用（Flash 画面大小不一样）
BASE_W, BASE_H = 1000, 600

# ---- 1000x600 Flash 子窗口截图坐标系下的 UI 坐标 ----------------------------
# 依据 gongxun_popup_ref.png (912x442 的弹窗截图) 在 1000x600 PrintWindow 画面里的位置
# 偏移 (52,32) 换算：popup_ref 坐标 + (52,32) = 1000x600 画面坐标。
# 主窗口「开启功勋红包」
PT_OPEN = (500, 415)          # 「开启」按钮中心
PT_SELL_ALL = (249, 410)      # 「全部出售」按钮中心
PT_MERIT = (422, 102)         # 「现有功勋 xxxx」框（点它弹出 快速购买）
PT_LV5_TAB = (497, 304)       # 底部 5级功勋红包 tab 的中心（旧，备用）
PT_LV1_TAB = (392, 361)       # 底部 1级功勋红包 tab 的中心（左起第一个）
PT_CONTINUOUS_CHECK = (643, 431)  # 「连续开启」复选框（必须勾上：连开会自动停，满了自动停）
# 左边 5列x6行 奖励格（一共 30 个格子）
GRID_L, GRID_T, GRID_R, GRID_B = 82, 100, 311, 375
GRID_COLS, GRID_ROWS = 5, 6

# 「快速购买」小窗（点现有功勋后）
# 2026-12-19 OCR+像素实测：5级=杰5(660,255)；数量框在 ◀▶ 之间 (474,332)；购买按钮 (500,416)
PT_QUICK_BUY = (500, 416)     # 「购买」按钮中心
PT_QUICK_COUNT = (474, 332)   # 数量输入框（◀▶ 中间）
PT_QUICK_LEVEL5 = (660, 255)  # 快速购买里的 5级 红包图标中心（旧，备用）
PT_QUICK_LEVEL1 = (366, 255)  # 快速购买里的 1级 红包图标中心（左起第一个）


# ---------------------------- Win32 helpers --------------------------------
user32 = ctypes.windll.user32
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


@dataclass
class WinInfo:
    hwnd: int
    title: str
    left: int
    top: int
    right: int
    bottom: int
    pid: int = 0

    @property
    def w(self) -> int:
        return self.right - self.left

    @property
    def h(self) -> int:
        return self.bottom - self.top


def enum_windows() -> list[WinInfo]:
    out: list[WinInfo] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, _l):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            title = buf.value
            if title:
                r = wt.RECT()
                user32.GetWindowRect(h, ctypes.byref(r))
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                out.append(WinInfo(h, title, r.left, r.top, r.right, r.bottom, int(pid.value)))
        return True

    user32.EnumWindows(proc(cb), 0)
    return out


def pick_window(keyword: str | None = None) -> WinInfo:
    wins = [w for w in enum_windows() if "弹弹堂" in w.title]
    if keyword:
        wins = [w for w in wins if keyword in w.title]
    if not wins:
        raise SystemExit("找不到弹弹堂窗口，请确认游戏已打开（用 --list-windows 看窗口标题）")
    # 优先用前台窗口
    fg = user32.GetForegroundWindow()
    for w in wins:
        if w.hwnd == fg:
            return w
    # 否则选面积最大的（不要选被遮的 0 面积窗口）
    return max(wins, key=lambda w: w.w * w.h)


def win_info_of(hwnd: int) -> WinInfo:
    """按当前状态取窗口的 WinInfo（窗口大小/位置每次都要重新取，别用旧快照）。"""
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return WinInfo(hwnd, buf.value, r.left, r.top, r.right, r.bottom)


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def find_flash_child(top_hwnd: int) -> int | None:
    """找到 TangoWeb/Tango3 窗口里的 Flash 控件子窗口（类名 MacromediaFlashPlayerActiveX）。

    游戏画面是 Flash 底层窗口，光标和抓屏都要对着这个子窗口的坐标，不是整个浏览器窗口。
    """
    arr: list[int] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, _l):
        if _class_name(h) == "MacromediaFlashPlayerActiveX":
            arr.append(h)
        return True

    try:
        user32.EnumChildWindows(top_hwnd, proc(cb), 0)
    except Exception:
        return None
    return arr[0] if arr else None


# 游戏画面可能出现在这些子窗口类里（Flash ActiveX / IE 内核渲染层）
_GAME_SURFACE_CLASSES = (
    "MacromediaFlashPlayerActiveX",
    "Internet Explorer_Server",
    "Shell DocObject View",
    "Shell Embedding",
)
_CLS_PRIORITY = {cls: i for i, cls in enumerate(_GAME_SURFACE_CLASSES)}


def child_windows(top_hwnd: int) -> list[dict]:
    """列出顶层窗口的全部后代子窗口（类名、标题、屏幕矩形、大小），供用户选择真正的游戏画面。"""
    arr: list[dict] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def cb(h, _l):
        cls = _class_name(h)
        n = user32.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, buf, n + 1)
        r = wt.RECT()
        user32.GetWindowRect(h, ctypes.byref(r))
        arr.append({
            "hwnd": h, "cls": cls, "title": buf.value,
            "left": r.left, "top": r.top, "right": r.right, "bottom": r.bottom,
            "w": r.right - r.left, "h": r.bottom - r.top,
        })
        return True

    try:
        user32.EnumChildWindows(top_hwnd, proc(cb), 0)
    except Exception:
        pass
    return arr


def enum_flash_windows() -> list[dict]:
    """全局遍历所有顶层+子窗口，按类名 MacromediaFlashPlayerActiveX 收集 Flash 画面窗口。

    不依赖窗口标题（账号窗口标题可能为空），直接按 Flash 类名找。
    """
    out: list[dict] = []
    seen: set[int] = set()
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def visit(h):
        if h and h not in seen and _class_name(h) == "MacromediaFlashPlayerActiveX":
            seen.add(h)
            r = wt.RECT()
            user32.GetWindowRect(h, ctypes.byref(r))
            out.append({
                "hwnd": h, "cls": "MacromediaFlashPlayerActiveX",
                "left": r.left, "top": r.top, "right": r.right, "bottom": r.bottom,
                "w": r.right - r.left, "h": r.bottom - r.top,
            })
        return True

    child_cb = proc(lambda c, _l: visit(c))

    def top_cb(h, _l):
        visit(h)
        try:
            user32.EnumChildWindows(h, child_cb, 0)
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(proc(top_cb), 0)
    except Exception:
        pass
    return out


def op_enum_bind_targets() -> list[dict]:
    """用 OP 插件全局查找游戏窗口：
    直接按类名 `MacromediaFlashPlayerActiveX` 全局枚举 Flash 子窗口（不限顶级窗口），
    再通过 GetAncestor 反查它的顶层窗口标题。

    全局找不到 Flash 时，退回顶级窗口枚举兜底。OP 不可用返回空列表。
    """
    try:
        from pyop import libop
        op = libop()
        op.SetShowErrorMsg(0)
        flash_str = op.EnumWindow(0, "", "MacromediaFlashPlayerActiveX", 2) or ""
        flash_ids = [int(x) for x in flash_str.split(",") if x]
    except Exception:
        return []
    out: list[dict] = []
    for f in flash_ids:
        try:
            fr = op.GetWindowRect(f)
            fs = op.GetClientSize(f)
            top = user32.GetAncestor(f, 2) or f       # GA_ROOT
            title = op.GetWindowTitle(top) or ""
            out.append({
                "top_hwnd": top, "top_title": title,
                "hwnd": f, "cls": "MacromediaFlashPlayerActiveX", "title": "",
                "left": int(fr[0]), "top": int(fr[1]), "right": int(fr[2]), "bottom": int(fr[3]),
                "w": int(fs[0]), "h": int(fs[1]), "kind": "CHILD",
            })
        except Exception:
            continue

    def sort_key(t):
        cls_order = _CLS_PRIORITY.get(t["cls"], 99) if t["kind"] == "CHILD" else 100
        return (cls_order, -(t["w"] * t["h"]))

    out.sort(key=sort_key)
    return out


def enum_bind_targets() -> list[dict]:
    """列出所有可绑定候选（优先用 OP 插件找窗口，失败退回原生 Win32）。

    - 遍历所有可见顶层窗口（排除本脚本、排除最小化/极小窗口）；
    - 每个窗口先列出可能的游戏子窗口（Flash/IE 渲染层，一般 1000x600）；
    - 最后补一条顶层窗口本身。
    排序：Flash > IE_Server > DocObject > Embedding > 顶层；同类型面积大的在前。
    """
    # 1) 全局按 Flash 类名遍历找游戏画面（最可靠，不依赖标题）
    flash = enum_flash_windows()
    if flash:
        out = []
        for f in flash:
            top = user32.GetAncestor(f["hwnd"], 2) or f["hwnd"]
            title = ""
            n = user32.GetWindowTextLengthW(top)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(top, buf, n + 1)
                title = buf.value
            out.append({
                "top_hwnd": top, "top_title": title,
                "hwnd": f["hwnd"], "cls": "MacromediaFlashPlayerActiveX", "title": "",
                "left": f["left"], "top": f["top"], "right": f["right"], "bottom": f["bottom"],
                "w": f["w"], "h": f["h"], "kind": "CHILD",
            })
        out.sort(key=lambda t: -(t["w"] * t["h"]))
        return out

    out_op = op_enum_bind_targets()
    if out_op:
        return out_op

    out: list[dict] = []
    own = os.getpid()
    for w in enum_windows():
        if w.pid == own or "功勋红包自动脚本" in w.title:
            continue
        # 跳过最小化（坐标 -32000）或过小的窗口
        if w.left < -30000 or w.top < -30000 or w.w < 20 or w.h < 20:
            continue
        fh = find_flash_child(w.hwnd)
        if fh:
            # 有 Flash 子窗口就只列它（真正的游戏画面），避免绑到 IE_Server / 壳窗口
            wi = win_info_of(fh)
            out.append({
                "top_hwnd": w.hwnd, "top_title": w.title,
                "hwnd": fh, "cls": "MacromediaFlashPlayerActiveX", "title": "",
                "left": wi.left, "top": wi.top, "right": wi.right, "bottom": wi.bottom,
                "w": wi.w, "h": wi.h, "kind": "CHILD",
            })
            continue
        for c in child_windows(w.hwnd):
            is_surface = (c["cls"] in _GAME_SURFACE_CLASSES) or (c["cls"] == "AfxWnd80su" and c["title"] == "Browser")
            if is_surface and c["w"] >= 80 and c["h"] >= 80:
                out.append({
                    "top_hwnd": w.hwnd, "top_title": w.title,
                    "hwnd": c["hwnd"], "cls": c["cls"], "title": c["title"],
                    "left": c["left"], "top": c["top"], "right": c["right"], "bottom": c["bottom"],
                    "w": c["w"], "h": c["h"], "kind": "CHILD",
                })
        out.append({
            "top_hwnd": w.hwnd, "top_title": w.title,
            "hwnd": w.hwnd, "cls": _class_name(w.hwnd) or "TOP", "title": w.title,
            "left": w.left, "top": w.top, "right": w.right, "bottom": w.bottom,
            "w": w.w, "h": w.h, "kind": "TOP",
        })

    def sort_key(t):
        cls_order = _CLS_PRIORITY.get(t["cls"], 99) if t["kind"] == "CHILD" else 100
        return (cls_order, -(t["w"] * t["h"]))

    out.sort(key=sort_key)
    return out


def enum_game_targets() -> list[dict]:
    """列出可绑定的游戏目标：每个带 Flash 子窗口的弹弹堂窗口一条（没有子窗口的用顶层窗口兜底）。"""
    out = []
    own = os.getpid()
    for w in enum_windows():
        # 排除本脚本自己的 GUI 窗口（标题含「功勋红包自动脚本」），否则会被当成游戏窗口
        if w.pid == own or "功勋红包自动脚本" in w.title:
            continue
        if "弹弹堂" not in w.title:
            continue
        fh = find_flash_child(w.hwnd)
        wi = win_info_of(fh) if fh else w
        out.append({
            "top_hwnd": w.hwnd, "title": w.title,
            "flash_hwnd": fh or w.hwnd, "is_flash": bool(fh),
            "left": wi.left, "top": wi.top, "right": wi.right, "bottom": wi.bottom,
            "w": wi.w, "h": wi.h,
        })
    # 有 Flash 子窗口的排前面（那才是真正的游戏画面），同类型里面积大的优先
    out.sort(key=lambda t: (0 if t["is_flash"] else 1, -(t["w"] * t["h"])))
    return out


def wake_window(hwnd: int, click_center: bool = True) -> WinInfo:
    """手动唤醒：沿父链恢复所有最小化祖先并置前；再点画面中心去掉「点击继续」遮罩。"""
    chain: list[int] = []
    h = hwnd
    while h:
        chain.append(h)
        h = user32.GetParent(h)
    for hh in chain:
        if user32.IsIconic(hh):
            user32.ShowWindow(hh, 9)   # SW_RESTORE
    top = chain[-1] if chain else hwnd
    user32.ShowWindow(top, 5)       # SW_SHOW
    user32.SetActiveWindow(top)     # 尝试激活（对跨进程窗口效果有限）
    user32.SetWindowPos(top, -1, 0, 0, 0, 0, 0x0003)  # HWND_TOPMOST | NOMOVE | NOSIZE
    user32.SetForegroundWindow(top) # 真正跨进程置前激活
    user32.BringWindowToTop(top)
    time.sleep(0.15)
    user32.SetWindowPos(top, -2, 0, 0, 0, 0, 0x0003)  # NOTOPMOST
    time.sleep(0.25)
    wi = win_info_of(hwnd)
    if click_center and wi.w > 0 and wi.h > 0:
        cx = (wi.right - wi.left) // 2
        cy = (wi.bottom - wi.top) // 2
        lp = (cy << 16) | cx
        user32.PostMessageW(hwnd, 0x0201, 1, lp)   # WM_LBUTTONDOWN
        user32.PostMessageW(hwnd, 0x0202, 0, lp)   # WM_LBUTTONUP
        time.sleep(0.25)
        wi = win_info_of(hwnd)
    return wi


def _printwindow_grab(win: WinInfo) -> Image.Image | None:
    """后台截图：PrintWindow(PW_RENDERFULLCONTENT) 直接从窗口取图 —— 不需要窗口在前台/可见。"""
    gdi32 = ctypes.windll.gdi32

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
            ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
            ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
            ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
        ]

    w, h = win.w, win.h
    if w <= 0 or h <= 0:
        return None
    hdc = user32.GetWindowDC(win.hwnd)
    mfc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mfc, bmp)
    try:
        ok = user32.PrintWindow(win.hwnd, mfc, 2)  # PW_RENDERFULLCONTENT
        if not ok:
            return None
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w; bmi.biHeight = -h; bmi.biPlanes = 1; bmi.biBitCount = 32
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mfc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
        im = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
        # 全黑多半是没渲染出来 -> 交给调用方 fallback
        if im.convert("L").getextrema()[1] < 8:
            return None
        return im
    finally:
        gdi32.SelectObject(mfc, old); gdi32.DeleteObject(bmp); gdi32.DeleteDC(mfc); user32.ReleaseDC(win.hwnd, hdc)


def background_wake(hwnd: int) -> WinInfo:
    """后台唤醒：沿父链把所有最小化的祖先窗口 SW_SHOWNOACTIVATE 恢复，再刷新画面。

    不 SetForegroundWindow、不抢焦点、不移动位置。
    """
    chain: list[int] = []
    h = hwnd
    while h:
        chain.append(h)
        h = user32.GetParent(h)
    for hh in chain:
        if user32.IsIconic(hh):
            user32.ShowWindow(hh, 4)  # SW_SHOWNOACTIVATE
            time.sleep(0.2)
    top = chain[-1] if chain else hwnd
    # SWP_NOSIZE|NOMOVE|NOZORDER|NOACTIVATE|SHOWWINDOW
    user32.SetWindowPos(top, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0040)
    user32.RedrawWindow(top, None, None, 0x0001 | 0x0100)  # RDW_INVALIDATE | RDW_UPDATENOW
    time.sleep(0.2)
    return win_info_of(hwnd)


def grab(win: WinInfo) -> Image.Image:
    """后台抓屏：只用 PrintWindow 从窗口直接取图，绝不用屏幕截图。

    屏幕截图会受用户前台窗口影响（截到的是盖在游戏上面的别的窗口），所以：
      - 先 PrintWindow；
      - 失败 -> background_wake() 无激活恢复+刷新，再 PrintWindow；
      - 仍失败 -> 抛 RuntimeError，让状态机进入 ERROR 并提示，而不是去截别的画面。
    """
    im = _printwindow_grab(win)
    if im is None:
        try:
            background_wake(win.hwnd)
            im = _printwindow_grab(win_info_of(win.hwnd))
        except Exception:
            im = None
    if im is not None:
        return im
    raise RuntimeError("后台取不到游戏画面(窗口未渲染/被最小化)。请点一次「手动唤醒窗口」，并让游戏窗口处于已恢复状态。")


def has_click_overlay(im: Image.Image) -> bool:
    """「点击游戏画面 继续操作」遮罩会让整幅画面明显变暗（均值 32 vs 正常 107）。"""
    a = np.asarray(im.convert("L"), dtype=np.float32)
    return float(a.mean()) < 75.0


def has_overlay_text(im: Image.Image) -> bool:
    """CEF 画面上的「点击游戏画面 继续操作」是文字提示（不一定整屏变暗），用 OCR 识别。"""
    t = _norm_ocr(ocr_text(im))
    return ("继续操作" in t) or ("点击游戏画面" in t)


def window_at_point(x: int, y: int) -> tuple[int, int]:
    """返回屏幕点 (x,y) 下的窗口：优先最小子窗口（游戏画面），其次顶层窗口。"""
    pt = wt.POINT(x, y)
    h = user32.WindowFromPoint(pt)
    top = user32.GetAncestor(h, 2) or h
    best, best_area = h, 10 ** 9
    for c in child_windows(top):
        if c["left"] <= x < c["right"] and c["top"] <= y < c["bottom"]:
            area = c["w"] * c["h"]
            if area < best_area:
                best, best_area = c["hwnd"], area
    return best, top


def activate_game(hwnd: int) -> None:
    """激活游戏窗口（用窗口句柄函数，不模拟点击）。

    顺序：先试 OP SetWindowState(1)（大漠同款激活），
    失败/无效再用原生 SetForegroundWindow 兜底。
    """
    try:
        import op_backend
        if op_backend.activate_window(hwnd):
            return
    except Exception:
        pass
    top = user32.GetAncestor(hwnd, 2) or hwnd
    user32.SetForegroundWindow(top)


def click_center_op(hwnd: int) -> None:
    """用 OP 后台点击窗口中心，去掉「点击游戏画面 继续操作」。"""
    wi = win_info_of(hwnd)
    cx = max(1, (wi.right - wi.left) // 2)
    cy = max(1, (wi.bottom - wi.top) // 2)
    import op_backend
    op_backend.click_background(hwnd, cx, cy)


def background_prepare(hwnd: int) -> WinInfo:
    """每次识别/点击前调用：后台唤醒 + 去掉「点击继续」遮罩，不抢焦点。"""
    wi = background_wake(hwnd)
    try:
        im = _printwindow_grab(wi)
    except Exception:
        im = None
    if im is not None and has_click_overlay(im):
        cx = max(1, (wi.right - wi.left) // 2)
        cy = max(1, (wi.bottom - wi.top) // 2)
        # 优先用 OP 后台点击去遮罩（CEF 画面不认 PostMessage 点击）；失败再退回原生
        try:
            import op_backend
            op_backend.click_background(hwnd, cx, cy)
        except Exception:
            lp = (cy << 16) | (cx & 0xFFFF)
            user32.PostMessageW(hwnd, 0x0200, 0, lp)
            user32.PostMessageW(hwnd, 0x0201, 1, lp)
            user32.PostMessageW(hwnd, 0x0202, 0, lp)
        time.sleep(0.3)
        wi = win_info_of(hwnd)
    return wi


def _sc(win: WinInfo, pt):
    """把 1000x600 基准坐标换算成实际窗口截图坐标。

    若已经用 locate_popup 定位到「开启功勋红包」弹窗，就按弹窗位置映射；
    否则退回按窗口尺寸等比例缩放。
    """
    loc = _get_popup_loc()
    if loc is not None:
        px, py, s = loc
        return int(round(px + (pt[0] - POPUP_L) * s)), int(round(py + (pt[1] - POPUP_T) * s))
    return int(round(pt[0] * win.w / BASE_W)), int(round(pt[1] * win.h / BASE_H))


def click_abs(win: WinInfo, x: int, y: int, pause: float = 0.25):
    """后台点击：PostMessage 给 Flash 子窗口(客户区坐标)，不移动鼠标、不抢焦点。"""
    lp = (int(y) << 16) | (int(x) & 0xFFFF)
    user32.PostMessageW(win.hwnd, 0x0200, 0, lp)  # WM_MOUSEMOVE
    user32.PostMessageW(win.hwnd, 0x0201, 1, lp)  # WM_LBUTTONDOWN
    user32.PostMessageW(win.hwnd, 0x0202, 0, lp)  # WM_LBUTTONUP
    time.sleep(pause)


def click(win: WinInfo, pt, pause=0.25):
    x, y = _sc(win, pt)
    click_abs(win, x, y, pause)


def post_key(hwnd: int, vk: int, pause: float = 0.05):
    user32.PostMessageW(hwnd, 0x0100, vk, 0)  # WM_KEYDOWN
    user32.PostMessageW(hwnd, 0x0101, vk, 0)  # WM_KEYUP
    time.sleep(pause)


def post_text(hwnd: int, text: str, pause: float = 0.05):
    """后台输入文本：每个字符发 WM_KEYDOWN + WM_CHAR + WM_KEYUP（Flash 输入框需要完整序列）。"""
    for ch in text:
        vk = ord(ch)
        sc = (user32.MapVirtualKeyW(vk, 0) & 0xFF)
        user32.PostMessageW(hwnd, 0x0100, vk, (sc << 16) | 1)      # WM_KEYDOWN
        user32.PostMessageW(hwnd, 0x0102, vk, 1)                  # WM_CHAR
        user32.PostMessageW(hwnd, 0x0101, vk, (sc << 16) | 0xC1)  # WM_KEYUP
        time.sleep(pause)


def press_enter(pause=0.4, hwnd: int | None = None):
    if hwnd:
        post_key(hwnd, 0x0D, pause)
    else:
        user32.keybd_event(0x0D, 0, 0, 0); user32.keybd_event(0x0D, 0, 2, 0); time.sleep(pause)


def press_esc(pause=0.3, hwnd: int | None = None):
    if hwnd:
        post_key(hwnd, 0x1B, pause)
    else:
        user32.keybd_event(0x1B, 0, 0, 0); user32.keybd_event(0x1B, 0, 2, 0); time.sleep(pause)


# ----------------------------- 图像识别 ------------------------------------
# 多点颜色特征思路：从每个 keep 图标里取一个锚点色 + 若干偏移点的颜色，
# 在格子里找锚点色，再核对偏移点颜色，命中比例即颜色特征分。
# 同时保留灰度形状相关（对缩放/底色更稳），两者融合做最终识别。

_TPL_FP: dict[str, tuple] = {}    # name -> (anchor_rgb, [(dx,dy,rgb), ...])（旧多点，保留）
_TPL_GRAY: dict[str, np.ndarray] = {}  # name -> 原始灰度 2D（旧灰度，保留）
_TPL_GROUPS: dict[str, list[str]] = {}  # 逻辑物品名 -> [同物品的多个模板文件名]
_TPL_FEAT: dict[str, list] = {}   # 逻辑物品名 -> 特征图 [(fx,fy,(r,g,b)), ...]（fx/fy 为 0..1 相对坐标）
_MATCH_TOL = 60                   # 多点颜色每通道容差
_MATCH_RATIO = 0.60               # 确认识别阈值（特征点命中比例）
_MATCH_MARGIN = 0.10              # 确认识别时第一名要比第二名高出这么多
_MATCH_SUSPECT = 0.45             # 旧可疑阈值（当前逻辑未使用）


def _sample_fingerprint(icon_path: Path) -> tuple:
    """从图标里提取「锚点色 + 偏移点色」指纹。锚点取饱和度最高的不透明像素。"""
    im = Image.open(icon_path)
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    rgba = np.asarray(im)
    rgb = rgba[:, :, :3].astype(np.int32)
    alpha = rgba[:, :, 3]
    mask = alpha > 128
    if int(mask.sum()) < 12:
        mask = np.ones(alpha.shape, dtype=bool)
    ys, xs = np.where(mask)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    idx = int(np.argmax(sat.astype(np.float32) * mask.astype(np.float32)))
    ay, ax = ys[idx], xs[idx]
    anchor = (int(rgb[ay, ax, 0]), int(rgb[ay, ax, 1]), int(rgb[ay, ax, 2]))
    h, w = alpha.shape
    offsets: list[tuple[int, int, tuple[int, int, int]]] = []
    for k in range(18):
        fx = 0.08 + 0.84 * ((k * 0.61803398875) % 1.0)
        fy = 0.08 + 0.84 * ((k * 0.754877666) % 1.0)
        x, y = int(fx * w), int(fy * h)
        if not mask[y, x]:
            continue
        offsets.append((x - ax, y - ay, (int(rgb[y, x, 0]), int(rgb[y, x, 1]), int(rgb[y, x, 2]))))
    return (anchor, offsets)


def load_keep_templates() -> list[str]:
    """读 gongxun_templates/keep_*.png，生成多点颜色指纹 + 灰度模板。

    同一个物品可有多个模板（如 `keep_ji_牛顿水果篮_7020.png` 商城图标、
    `keep_ji_牛顿水果篮_7020__real.png` 游戏内截图），`__` 前缀部分是逻辑物品名。
    返回逻辑物品名列表（去重）。
    """
    _TPL_FP.clear()
    _TPL_GRAY.clear()
    _TPL_GROUPS.clear()
    _TPL_FEAT.clear()
    files = sorted(TPL_DIR.glob("keep_*.png"))
    for p in files:
        _TPL_FP[p.stem] = _sample_fingerprint(p)
        _TPL_GRAY[p.stem] = np.asarray(Image.open(p).convert("L"), dtype=np.float32)
        _TPL_FEAT[p.stem] = _build_feature_map(p)
    for p in files:
        base = p.stem.split("__")[0]
        _TPL_GROUPS.setdefault(base, []).append(p.stem)
    return sorted(_TPL_GROUPS.keys())


def _build_feature_map(icon_path: Path, gx: int = 6, gy: int = 5) -> list:
    """把图标做成「特征图」：在图标上取 6x5 网格点，每个点记 (相对坐标, RGB)。

    透明底图标会跳过透明点，就近取最饱和的不透明点；网格点覆盖整个图标，
    匹配时只比对这 30 个特征点，比整图滑窗快得多，也更抗误匹配。
    """
    im = Image.open(icon_path)
    rgba = np.asarray(im.convert("RGBA"))
    rgb = rgba[:, :, :3].astype(np.int32)
    alpha = rgba[:, :, 3]
    mask = alpha > 128
    if int(mask.sum()) < 20:
        mask = np.ones(alpha.shape, dtype=bool)
    H, W = mask.shape
    feats: list = []
    for j in range(gy):
        for i in range(gx):
            fx = (i + 0.5) / gx
            fy = (j + 0.5) / gy
            x = min(W - 1, int(fx * W))
            y = min(H - 1, int(fy * H))
            if not mask[y, x]:
                x0, x1 = max(0, x - 4), min(W, x + 5)
                y0, y1 = max(0, y - 4), min(H, y + 5)
                wm = mask[y0:y1, x0:x1]
                wr = rgb[y0:y1, x0:x1]
                ws = (wr.max(axis=2) - wr.min(axis=2)) * wm
                if int(ws.max()) == 0:
                    continue
                iy, ix = np.unravel_index(int(ws.argmax()), ws.shape)
                x, y = x0 + ix, y0 + iy
                fx = x / max(1, W - 1)
                fy = y / max(1, H - 1)
            feats.append((fx, fy, (int(rgb[y, x, 0]), int(rgb[y, x, 1]), int(rgb[y, x, 2]))))
    return feats


def _feature_score(cell_rgb: np.ndarray, feats: list) -> float:
    """特征图匹配：把特征点按比例投到格子上，允许 ±3px 平移，数命中比例。

    不再做整图滑窗，速度快；要求多个特征点颜色同时命中才给高分，误匹配少。
    """
    if not feats:
        return 0.0
    H, W = cell_rgb.shape[:2]
    best = 0.0
    for scale in (0.55, 0.7, 0.85, 1.0):
        pts = [(int(fx * (W - 1) * scale), int(fy * (H - 1) * scale), rgb) for fx, fy, rgb in feats]
        for dy in (-3, 0, 3):
            for dx in (-3, 0, 3):
                ok = total = 0
                for px, py, (r, g, b) in pts:
                    x, y = px + dx, py + dy
                    if 0 <= x < W and 0 <= y < H:
                        total += 1
                        pr, pg, pb = cell_rgb[y, x]
                        if abs(pr - r) <= _MATCH_TOL and abs(pg - g) <= _MATCH_TOL and abs(pb - b) <= _MATCH_TOL:
                            ok += 1
                if total:
                    sc = ok / total
                    if sc > best:
                        best = sc
    return best


def _match_fp(cell_rgb: np.ndarray, fp: tuple) -> float:
    """多点颜色匹配：找锚点色候选，按偏移点核对颜色，返回最高命中比例。"""
    anchor, offsets = fp
    if not offsets:
        return 0.0
    H, W = cell_rgb.shape[:2]
    diff = np.abs(cell_rgb.astype(np.int32) - np.array(anchor)).max(axis=2)
    ys, xs = np.where(diff <= _MATCH_TOL)
    if len(xs) == 0:
        return 0.0
    cand = list(zip(xs.tolist(), ys.tolist()))
    if len(cand) > 150:
        cand = cand[::max(1, len(cand) // 150)][:150]
    best = 0.0
    for scale in (0.45, 0.60, 0.75, 0.90):
        off = [(int(round(dx * scale)), int(round(dy * scale)), rgb) for dx, dy, rgb in offsets]
        for ax, ay in cand:
            ok = 0
            for dx, dy, (r, g, b) in off:
                px, py = ax + dx, ay + dy
                if 0 <= px < W and 0 <= py < H:
                    pr, pg, pb = cell_rgb[py, px]
                    if abs(pr - r) <= _MATCH_TOL and abs(pg - g) <= _MATCH_TOL and abs(pb - b) <= _MATCH_TOL:
                        ok += 1
            sc = ok / len(off)
            if sc > best:
                best = sc
    return best


def _gray_slide_score(cell_gray: np.ndarray, tpl_gray: np.ndarray) -> float:
    """灰度多尺度滑窗归一化相关（形状特征，抗缩放）。做降采样+步长2，控制耗时。"""
    from numpy.lib.stride_tricks import sliding_window_view

    h, w = cell_gray.shape
    k = max(1, max(h, w) // 48)          # 降采样到 ≤48
    c = cell_gray[::k, ::k].astype(np.float32)
    hh, ww = c.shape
    best = -1.0
    ti = Image.fromarray(tpl_gray.astype(np.uint8))
    for frac in (0.55, 0.7, 0.85, 1.0):
        s = int(round(min(hh, ww) * frac))
        if s < 8 or s > min(hh, ww):
            continue
        v = np.asarray(ti.resize((s, s)), dtype=np.float32).ravel()
        v = (v - v.mean()) / (v.std() + 1e-6)
        wins = sliding_window_view(c, (s, s))[::2, ::2].reshape(-1, s * s)
        if wins.shape[0] == 0:
            continue
        wm = wins.mean(axis=1, keepdims=True)
        ws = wins.std(axis=1, keepdims=True) + 1e-6
        sc = ((wins - wm) / ws @ v) / (s * s)
        mx = float(sc.max())
        if mx > best:
            best = mx
    return best


def _gray_norm(im: Image.Image) -> np.ndarray:
    g = np.asarray(im.convert("L")).astype(np.float32)
    return (g - g.mean()) / (g.std() + 1e-6)


def cell_boxes(win: WinInfo):
    """返回 5x6=30 个格子的 (r,c, (l,t,r,b)) -- 实际窗口截图坐标。"""
    x0, y0 = _sc(win, (GRID_L, GRID_T))
    x1, y1 = _sc(win, (GRID_R, GRID_B))
    cw = (x1 - x0) / GRID_COLS
    ch = (y1 - y0) / GRID_ROWS
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS):
            yield r, c, (int(x0 + c * cw), int(y0 + r * ch), int(x0 + (c + 1) * cw), int(y0 + (r + 1) * ch))


def cell_is_empty(cell: Image.Image) -> bool:
    """空格子是均匀的浅米黄（std 约 23-32）；有物品时颜色杂乱（std 约 60-85）。"""
    a = np.asarray(cell.convert("L")).astype(np.float32)
    return a.std() < 45 or a.mean() > 220


def _cell_icon_crop(cell: Image.Image) -> Image.Image:
    """识别前把格子上下左右各裁去 1/4，只留中间图标区域，减少边框/底色干扰、提高速度。"""
    w, h = cell.size
    l = int(w * 0.25); t = int(h * 0.25)
    r = w - int(w * 0.25); b = h - int(h * 0.25)
    return cell.crop((l, t, max(l + 1, r), max(t + 1, b)))


def match_keep_scored(cell: Image.Image, tpls):
    """特征图匹配：返回 (最像的物品名, 最高分, 第二名分)。物品名只是“最像”，不代表确认。"""
    if not tpls:
        return None, -1.0, -1.0
    rgb = np.asarray(cell.convert("RGB"), dtype=np.int32)
    top1 = top2 = -1.0
    name = None
    for base in tpls:
        best_sc = -1.0
        for f in _TPL_GROUPS.get(base, [base]):
            sc = _feature_score(rgb, _TPL_FEAT.get(f, []))
            if sc > best_sc:
                best_sc = sc
        if best_sc > top1:
            top2, top1 = top1, best_sc
            name = base
        elif best_sc > top2:
            top2 = best_sc
    return name, top1, top2


def match_keep(cell: Image.Image, tpls, verbose: bool = True) -> str | None:
    """确认识别：最高分 >= _MATCH_RATIO 且领先第二名 _MATCH_MARGIN 才返回物品名。"""
    nm, top1, top2 = match_keep_scored(cell, tpls)
    ok = (nm is not None) and (top1 >= _MATCH_RATIO) and (top1 - top2 >= _MATCH_MARGIN)
    if verbose:
        print(f"    best fused score: {round(top1,3)} {nm} margin={round(top1-top2,3)}") if top1 > 0.2 else None
    return nm if ok else None


def annotate(im: Image.Image, win: WinInfo) -> Image.Image:
    im = im.copy()
    d = ImageDraw.Draw(im)
    for pt, lab in [(PT_OPEN, "OPEN"), (PT_SELL_ALL, "SELL_ALL"), (PT_MERIT, "MERIT"),
                    (PT_QUICK_BUY, "QB_BUY"), (PT_QUICK_COUNT, "QB_CNT"), (PT_QUICK_LEVEL5, "QB_LV5")]:
        x, y = _sc(win, pt)
        d.ellipse((x - 4, y - 4, x + 4, y + 4), outline="red", width=2)
        d.text((x + 5, y - 5), lab, fill="red")
    for r, c, b in cell_boxes(win):
        d.rectangle(b, outline="lime", width=1)
    return im


def annotate_detected(im: Image.Image, win: WinInfo, tpls):
    """在画面上把识别结果圈出来：绿框=可留物(keep)，红框=有物品但未识别(垃圾/未知)。

    返回 (标注后的图, keep数量, 未识别数量)。
    """
    im = im.copy()
    d = ImageDraw.Draw(im)
    keep_n = unk_n = 0
    for r, c, b in cell_boxes(win):
        cell = im.crop(b)
        if cell_is_empty(cell):
            continue
        nm = match_keep(cell, tpls, verbose=False)
        if nm:
            color = (0, 255, 0)
            label = nm.replace("keep_ji_", "极·").replace("keep_qianghuashi4", "强化石4级")
            keep_n += 1
        else:
            color = (255, 70, 70)
            label = "?"
            unk_n += 1
        d.rectangle(b, outline=color, width=2)
        d.text((b[0] + 1, max(0, b[1] - 12)), label, fill=color)
    return im, keep_n, unk_n


# ----------------------------- 自动化主流程 --------------------------------

# 「开启功勋红包」弹窗 参考截图是 gongxun_popup_ref.png (912x442)。不再假定它固定在 (52,32)，
# 而是每次用多尺度滑窗在整幅抓屏里定位它（这样绑定 Flash 子窗口 / IE_Server / 整个壳窗口都能找到）。
POPUP_L, POPUP_T = 52, 32          # 参考弹窗在 1000x600 Flash 画面里的默认偏移
POPUP_W, POPUP_H = 912, 442
POPUP_SCORE_MIN = 0.35             # popup 结构相似度阈值

_popup_loc: tuple | None = None    # 最近一次定位: (px, py, scale)（弹窗左上角 + 缩放比）

# 多开：每个线程独立的弹窗定位，避免多实例互相覆盖
_tl = threading.local()


def _get_popup_loc() -> tuple | None:
    return getattr(_tl, "popup_loc", None)


def _set_popup_loc(v: tuple | None) -> None:
    _tl.popup_loc = v


def _ocr_tmp_path() -> Path:
    """每个线程独立的 OCR 临时文件，多开时不会互相覆盖。"""
    return OUT_DIR / f"ocr_tmp_{threading.get_ident()}.png"

_ref_cache: dict[tuple[int, int], np.ndarray] = {}


def _popup_ref_resized(w: int, h: int) -> np.ndarray:
    key = (w, h)
    if key not in _ref_cache:
        ref = Image.open(POPUP_REF_PATH).convert("L").resize((w, h))
        _ref_cache[key] = np.asarray(ref, dtype=np.float32)
    return _ref_cache[key]


def _masked_score_at(gray: np.ndarray, px: int, py: int, scale: float) -> float:
    """在 (px,py,scale) 处，把奖励格区域遮掉后和参考弹窗做归一化相关。"""
    tw, th = int(POPUP_W * scale), int(POPUP_H * scale)
    if px < 0 or py < 0 or px + tw > gray.shape[1] or py + th > gray.shape[0]:
        return -1.0
    crop = np.asarray(Image.fromarray(gray[py:py + th, px:px + tw]).resize((96, 44)), dtype=np.float32)
    ref = _popup_ref_resized(96, 44)
    gx0, gx1 = int(30 / POPUP_W * 96), int(259 / POPUP_W * 96)
    gy0, gy1 = int(68 / POPUP_H * 44), int(343 / POPUP_H * 44)
    mask = np.ones((44, 96), dtype=bool)
    mask[gy0:gy1, gx0:gx1] = False
    a = crop[mask]
    r = ref[mask]
    a = (a - a.mean()) / (a.std() + 1e-6)
    r = (r - r.mean()) / (r.std() + 1e-6)
    return float((a * r).mean())


def locate_popup(im: Image.Image) -> tuple[float, tuple | None]:
    """多尺度滑窗定位「开启功勋红包」弹窗，返回 (score, (px,py,scale))。"""
    from numpy.lib.stride_tricks import sliding_window_view

    g0 = np.asarray(im.convert("L"), dtype=np.float32)
    H, W = g0.shape
    best = (-1.0, None)
    for scale in (0.7, 0.8, 0.9, 1.0, 1.1, 1.25, 1.4, 1.6):
        tw, th = int(POPUP_W * scale), int(POPUP_H * scale)
        if tw + 8 > W or th + 8 > H:
            continue
        k = max(1, tw // 114)          # 降采样，让模板宽≈114，滑窗才不爆内存
        g = g0[::k, ::k]
        t = np.asarray(Image.fromarray(_popup_ref_resized(tw, th)).resize((tw // k, th // k)), dtype=np.float32)
        tv = t.ravel()
        tv = (tv - tv.mean()) / (tv.std() + 1e-6)
        win_h, win_w = th // k, tw // k
        if win_h >= g.shape[0] or win_w >= g.shape[1]:
            continue
        wins = sliding_window_view(g, (win_h, win_w))
        wins = wins[::2, ::2].reshape(-1, win_h * win_w)
        wm = wins.mean(axis=1, keepdims=True)
        ws = wins.std(axis=1, keepdims=True) + 1e-6
        sc = ((wins - wm) / ws @ tv) / (win_h * win_w)
        idx = int(sc.argmax())
        ny = (g.shape[0] - win_h) // 2 + 1
        by, bx = divmod(idx, (g.shape[1] - win_w) // 2 + 1)
        py, px = by * 2 * k, bx * 2 * k
        refined = _masked_score_at(g0, px, py, scale)
        if refined > best[0]:
            best = (refined, (px, py, scale))
    return best


def popup_score(im: Image.Image) -> float:
    """兼容旧调用：定位弹窗并返回结构相似度。"""
    return locate_popup(im)[0]


def lv5_tab_present(im: Image.Image) -> bool:
    """5级红包 tab 是橙色：在弹窗里 (644,357) 附近找橙色像素（有定位就按定位坐标）。"""
    loc = _get_popup_loc()
    if loc is not None:
        px, py, s = loc
        cx = int(round(px + (644 - POPUP_L) * s))
        cy = int(round(py + (357 - POPUP_T) * s))
    else:
        cx = int(644 * im.width / BASE_W)
        cy = int(357 * im.height / BASE_H)
    crop = im.crop((max(0, cx - 30), max(0, cy - 18), min(im.width, cx + 30), min(im.height, cy + 18)))
    a = np.asarray(crop).astype(int)
    if a.size == 0:
        return False
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    orange = (r > 150) & (g > 60) & (g < 170) & (b < 110)
    return int(orange.sum()) > 60


def ocr_text(im: Image.Image, box: tuple | None = None) -> str:
    """用 Windows 自带 OCR 识别画面里的文字。box=(x0,y0,x1,y1) 可限定识别区域。"""
    try:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        p = _ocr_tmp_path()
        (im.crop(box) if box else im).save(p)
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_PS1), str(p)],
            capture_output=True, timeout=25,
            creationflags=0x08000000,   # CREATE_NO_WINDOW：不闪出 PowerShell 控制台，不抢游戏焦点/准心
        )
        text = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
        return text
    except Exception:
        return ""


def ocr_words(im: Image.Image, box: tuple | None = None) -> list[tuple[str, int, int, int, int]]:
    """OCR 返回 [(文字, x, y, w, h), ...]。box 可限定区域；返回坐标仍为全图坐标。"""
    try:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        p = _ocr_tmp_path()
        (im.crop(box) if box else im).save(p)
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(OCR_WORDS_PS1), str(p)],
            capture_output=True, timeout=25,
            creationflags=0x08000000,
        )
        ox, oy = (box[0], box[1]) if box else (0, 0)
        out = []
        for line in ((r.stdout or b"").decode("utf-8", "replace")).splitlines():
            parts = line.split("\t")
            if len(parts) == 5:
                out.append((parts[0], ox + int(float(parts[1])), oy + int(float(parts[2])),
                            int(float(parts[3])), int(float(parts[4]))))
        return out
    except Exception:
        return []


def find_level5_tab(im: Image.Image, win: WinInfo) -> tuple[int, int]:
    """用 OCR 找到「5级功勋红包」tab 的中心点，点它选 5级（找不到时退回基准坐标）。"""
    words = ocr_words(im)
    # 找 tab 带里的数字「5」，取最靠右的那个（5级在 3级 右边）
    cands = []
    for t, x, y, w, h in words:
        s = t.strip()
        if 250 <= y <= 360 and 300 <= x <= 760 and ("5" in s) and len(s) <= 3:
            cands.append((x, y, w, h))
    if not cands:
        return _sc(win, PT_LV5_TAB)
    cands.sort(key=lambda c: -c[0])
    x5, y5, w5, h5 = cands[0]
    # 把「5」附近的 tab 文字都框进来，点整个 tab 的中心
    xs = [x5, x5 + w5]; ys = [y5, y5 + h5]
    for t, x, y, w, h in words:
        if 250 <= y <= 360 and x5 - 20 <= x <= x5 + 120 and abs(y - y5) <= 22:
            xs.append(x); xs.append(x + w); ys.append(y); ys.append(y + h)
    return ((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)


def level5_tab_selected(im: Image.Image, pt: tuple[int, int]) -> bool:
    """5级 tab 被选中时呈橙色高亮，统计该 tab 附近的橙色像素判断是否选中。"""
    x, y = pt
    crop = im.crop((max(0, x - 75), max(0, y - 16), min(im.width, x + 75), min(im.height, y + 16)))
    a = np.asarray(crop).astype(int)
    if a.size == 0:
        return False
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    orange = (r > 150) & (g > 60) & (g < 170) & (b < 110)
    return int(orange.sum()) > 500


def level5_selected_by_ocr(im: Image.Image) -> bool:
    """按文字判断当前是否选中/打开的是 5级功勋红包：
    OCR 到「5级功勋红包」且没有「3级功勋红包」才算选中。"""
    t = ocr_text(im)
    has5 = ("5级功勋红包" in t) or ("5 级 功 勋 红 包" in t)
    has3 = ("3级功勋红包" in t) or ("3 级 功 勋 红 包" in t)
    return has5 and not has3


def _norm_ocr(t: str) -> str:
    """OCR 文本去空格归一化，便于匹配「N级功勋红包」。"""
    return "".join(t.split())


def _selected_level_in_title(im: Image.Image) -> int | None:
    """从预览标题区 OCR 出当前选中的等级（1/2/3/4/5），读不出返回 None。

    标题是「N级功勋红包」，在预览图上方；区域读不到时退回全屏文本匹配。
    """
    words = ocr_words(im)
    seg = []
    for t, x, y, w, h in words:
        if 270 <= y <= 330 and 400 <= x <= 640:
            seg.append(t)
    text = _norm_ocr("".join(seg))
    if not text:
        text = _norm_ocr(ocr_text(im))
    for lv in (1, 2, 3, 4, 5):
        if f"{lv}级功勋红包" in text:
            return lv
    return None


def level1_selected_by_ocr(im: Image.Image) -> bool:
    """按文字判断是否选中 1级功勋红包（标题区读到「1级功勋红包」且不是其他等级）。"""
    return _selected_level_in_title(im) == 1


def find_quickbuy_level1(im: Image.Image, win: WinInfo) -> tuple[int, int]:
    """在快速购买页面用 OCR 找 1级 选项（数字「1」），找不到退回基准坐标。"""
    cands = []
    for t, x, y, w, h in ocr_words(im):
        s = t.strip()
        if 220 <= y <= 300 and 300 <= x <= 760 and s in ("1", "L1", "LV.1", "EV.1"):
            cands.append((x + w // 2 + 28, y + h // 2))
    if cands:
        return cands[0]
    return _sc(win, PT_QUICK_LEVEL1)


# 功勋红包页面 / 快速购买页面 的关键字（OCR 命中即认为在该页）
_GX_TEXT_KEYS = ("开启功勋红包", "快速购买", "现有功勋", "功勋红包")


def screen_kind(im: Image.Image) -> tuple[str, float]:
    """检测当前画面是不是「开启功勋红包 / 快速购买」页面。

    1. 结构比对（Flash 1000x600 固定位置 / 其他尺寸滑窗定位）；
    2. 结构分不够时用 Windows OCR 按字识别兜底，更准确。
    """
    W, H = im.size
    if abs(W - BASE_W) <= 40 and abs(H - BASE_H) <= 40:
        gray = np.asarray(im.convert("L"), dtype=np.float32)
        score = _masked_score_at(gray, POPUP_L, POPUP_T, 1.0)
        loc = (POPUP_L, POPUP_T, 1.0)
    else:
        score, loc = locate_popup(im)
    if loc is not None:
        _set_popup_loc(loc)
        orange = lv5_tab_present(im)
        if score >= POPUP_SCORE_MIN and (score >= 0.55 or orange):
            return "GONGXUN", score
    # OCR 按字兜底（去空格归一化，因为 Windows OCR 逐字带空格）
    text = _norm_ocr(ocr_text(im))
    if text and any(k in text for k in _GX_TEXT_KEYS):
        loc2 = (POPUP_L, POPUP_T, 1.0) if (abs(W - BASE_W) <= 40 and abs(H - BASE_H) <= 40) else _get_popup_loc()
        if loc2 is None:
            _, loc2 = locate_popup(im)
        _set_popup_loc(loc2)
        return "GONGXUN", max(score, 0.5)
    _set_popup_loc(None)
    return "OTHER", score


def grid_stats(win: WinInfo, im: Image.Image) -> tuple[int, bool]:
    """奖励格占用数、是否已满(30格全占)。"""
    occ = 0
    for _r, _c, b in cell_boxes(win):
        if not cell_is_empty(im.crop(b)):
            occ += 1
    return occ, occ >= GRID_COLS * GRID_ROWS


def opening_button_state(im: Image.Image, win: WinInfo) -> str:
    """看「开启」按钮颜色判断是否正在开启：
    - 橙色/有饱和度 = IDLE（没在开，可点）
    - 灰/低饱和度 = OPENING（正在开启/按钮禁用）
    """
    x, y = _sc(win, PT_OPEN)
    x0, y0 = max(0, x - 22), max(0, y - 13)
    x1, y1 = min(im.width, x + 22), min(im.height, y + 13)
    crop = np.asarray(im.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.int32)
    if crop.size == 0:
        return "UNKNOWN"
    sat = float((crop.max(axis=2) - crop.min(axis=2)).mean())
    return "IDLE" if sat >= 40 else "OPENING"


def read_count_hint(im: Image.Image) -> int | None:
    """尝试用 pytesseract 读「5级红包」数量（没有装就返回 None -> 用 --assume-empty）。"""
    try:
        import pytesseract  # type: ignore

        # 5级数量框在大 tab 正下方，1000x600 Flash 下约 (534..624, 357..389)
        x0 = int(534 * im.width / BASE_W); x1 = int(624 * im.width / BASE_W)
        y0 = int(357 * im.height / BASE_H); y1 = int(389 * im.height / BASE_H)
        s = pytesseract.image_to_string(im.crop((x0, y0, x1, y1)), config="--psm 7 digits").strip()
        digits = "".join(ch for ch in s if ch.isdigit())
        return int(digits) if digits else None
    except Exception:
        return None


def _shot_diff(a: Image.Image, b: Image.Image) -> float:
    """两张截图平均绝对差（缩小后算，够用）。"""
    x = np.asarray(a.resize((200, 100)).convert("L"), dtype=np.float32)
    y = np.asarray(b.resize((200, 100)).convert("L"), dtype=np.float32)
    return float(np.abs(x - y).mean())


def wait_settle(win: WinInfo, quiet_s: float = 1.5, timeout_s: float = 120.0,
                stop_event=None) -> Image.Image:
    """等「连续开启」跑完：画面连续 quiet_s 秒不再变化就算停了（满了/红包用完会自动停）。"""
    t0 = time.time(); prev = grab(win); last = time.time()
    while time.time() - t0 < timeout_s:
        if stop_event is not None and stop_event.is_set():
            return prev
        time.sleep(0.5); cur = grab(win)
        if _shot_diff(prev, cur) > 1.0:
            prev = cur; last = time.time()
        elif time.time() - last >= quiet_s:
            return cur
    return prev


def continuous_checked(win: WinInfo, shot: Image.Image) -> bool:
    """看「连续开启」复选框是否已勾上：勾上后框会变蓝边+黑色对勾。

    实测：未勾时蓝色像素 0，勾上后蓝色像素 >100 → 用蓝色像素数判断更稳。
    """
    x, y = _sc(win, PT_CONTINUOUS_CHECK)
    c = np.asarray(shot.crop((x - 13, y - 13, x + 13, y + 13)).convert("RGB")).astype(np.int32)
    r, g, b = c[:, :, 0], c[:, :, 1], c[:, :, 2]
    blue = (b > r + 20) & (b > 120)
    return int(blue.sum()) > 20


def do_one_round(win: WinInfo, tpls, stop_event=None, allow_sell_unknown: bool = False) -> bool:
    """开一次（连续开启自动连开、满了自动停）-> 分类 -> 只点 keep -> 全部出售。

    ⚠️ 保守模式（默认）：只要有格子没被识别出来（unknown），就绝不点「全部出售」，
    直接中止本轮并提示，防止把没识别到的极武器/强化石卖店。
    只有 allow_sell_unknown=True 才会放行「全部出售」。
    """
    shot = grab(win)
    if not continuous_checked(win, shot):
        print("  continuous checkbox not checked -> click it")
        click(win, PT_CONTINUOUS_CHECK, 0.25); shot = grab(win)
    # 点开启：自动连续开，满了会自动停；等画面稳定后再挑物品
    click(win, PT_OPEN, 0.25)
    shot = wait_settle(win, stop_event=stop_event)

    # 先分类：分别记录识别到的 keep 和 没识别出来的格子
    pending = []   # (r,c,b,nm)
    unknown = []   # (r,c)
    for r, c, b in cell_boxes(win):
        if stop_event is not None and stop_event.is_set():
            return False
        cell = shot.crop(b)
        if cell_is_empty(cell):
            continue
        nm = match_keep(cell, tpls)
        if nm:
            pending.append((r, c, b, nm))
        else:
            unknown.append((r, c))

    if unknown and not allow_sell_unknown:
        print(f"!! 未识别 {len(unknown)} 个格子 {unknown} -> 不点「全部出售」，本轮中止（保守模式）")
        print("   请先调好模板或人工确认后再继续；未识别格子原样留在奖励格的，没有动它。")
        return False

    # 逐个点击要留的物品
    for r, c, b, nm in pending:
        cx, cy = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
        print(f"  KEEP {nm} at cell {r},{c}")
        click_abs(win, cx, cy, 0.35)   # 后台 PostMessage 点击（不抢焦点）
        shot = grab(win)   # 重新截图，因为格子状态会变

    # 只有确认没有未知物品，才点「全部出售」
    click(win, PT_SELL_ALL, 0.3)
    time.sleep(0.3)
    press_enter(0.3, win.hwnd)  # 如有确认框 -> Enter
    time.sleep(0.3)
    return True


def read_level1_count(im: Image.Image, win: WinInfo | None = None) -> int | None:
    """读「1级功勋红包」tab 下面的数量（比如 61 / 0）。读不出返回 None。

    1级 tab 在 (392,361)，数量显示在 tab 正下方约 (383,384)；给 win 时按窗口/弹窗定位换算。
    """
    try:
        cx, cy = _sc(win, (383, 384)) if win is not None else (383, 384)
        crop = im.crop((cx - 25, cy - 12, cx + 25, cy + 14)).resize((200, 104))
        txt = _norm_ocr(ocr_text(crop))
        digits = "".join(ch for ch in txt if ch.isdigit())
        return int(digits) if digits else None
    except Exception:
        return None


LVL1_ZERO_TPL = PROJECT_ROOT / "assets" / "pics" / "lvl1_count_zero.png"


def level1_count_is_zero(im: Image.Image, win: WinInfo | None = None) -> bool | None:
    """判断 1级功勋红包 tab 下的数量是否为 0。

    那个金色小数字 Windows OCR 读不出 → 用像素掩码与「0」模板比对 (IoU)。
    返回 True=显示 0, False=非 0, None=比对失败。
    """
    try:
        if win is not None and (win.w != BASE_W or win.h != BASE_H):
            sx, sy = win.w / BASE_W, win.h / BASE_H
            box = (int(364 * sx), int(366 * sy), int(386 * sx), int(388 * sy))
        else:
            box = (364, 366, 386, 388)
        cur = np.asarray(im.crop(box).convert("L"), dtype=np.int32) > 150
        ref = np.asarray(Image.open(LVL1_ZERO_TPL).convert("L"), dtype=np.int32) > 150
        if cur.shape != ref.shape:
            return None
        # 只比上面 15 行（下面几行是亮黄色边框，会干扰 IoU）
        cur, ref = cur[:15], ref[:15]
        iou = float((cur & ref).sum()) / max(1, int((cur | ref).sum()))
        return iou > 0.7
    except Exception:
        return None


def read_merit_panel(im: Image.Image) -> int | None:
    """读「个人资料」面板上的「功勋 xxx」（背包/道具页时没有开启功勋红包窗口可读）。"""
    try:
        txt = _norm_ocr(ocr_text(im, (360, 160, 480, 200)))
        digits = "".join(ch for ch in txt if ch.isdigit())
        return int(digits) if digits else None
    except Exception:
        return None


def read_merit(im: Image.Image) -> int | None:
    """读「现有功勋」数量（开启功勋红包窗口左上角 现有功勋 后面那个数字）。

    实测 1000x600 下「现有功勋」在 (355..410, 97..111)，数字在 (418..492, 88..114)。
    数字小（<20px 高）OCR 直读会截断成前两位（如 974600→97），**放大 3 倍后可正确读出**。
    """
    try:
        crop = im.crop((418, 88, 492, 114)).resize((444, 156))
        txt = _norm_ocr(ocr_text(crop))
        digits = "".join(ch for ch in txt if ch.isdigit())
        return int(digits) if digits else None
    except Exception:
        return None


def quickbuy_page(im: Image.Image) -> bool:
    """判断当前是否在「快速购买」弹窗。

    弹窗标题「快速购买」或正文「您总共需要支付」（OCR 去空格后匹配）。
    注意：点「现有功勋」也会弹出这个窗，是**打开红包数量入口**，不是没红包才出现。
    """
    t = _norm_ocr(ocr_text(im))
    return ("快速购买" in t) or ("总共需要支付" in t) or ("您总共需要支付" in t)


def find_quickbuy_buy_button(im: Image.Image) -> tuple[int, int] | None:
    """OCR 找「快速购买」弹窗里的「购买」按钮中心；找不到返回 None。

    注意页面上有「快速购买」tab（上面）和「购买」按钮（下面），都含“购/买”，
    所以取所有候选里 y 最大的那个（按钮在下方）。
    """
    words = ocr_words(im)
    cands: list[tuple[int, tuple[int, int]]] = []
    # 独立成词的「购买」
    for t, x, y, w, h in words:
        if t.strip() == "购买":
            cands.append((y, (x + w // 2, y + h // 2)))
    # 「购」「买」分成两个字时，配对取中点
    gou = [w for w in words if w[0].strip() == "购"]
    mai = [w for w in words if w[0].strip() == "买"]
    for g in gou:
        for m in mai:
            if abs((g[1] + g[3] // 2) - (m[1] + m[3] // 2)) <= 60:
                x = (min(g[1], m[1]) + max(g[1] + g[3], m[1] + m[3])) // 2
                y = max(g[2], m[2])
                cands.append((y, (x, y + 8)))
    if not cands:
        return None
    cands.sort(key=lambda c: -c[0])
    return cands[0][1]


def set_clipboard_text(text: str) -> None:
    """把文本写入剪贴板（CF_UNICODETEXT）。"""
    CF_UNICODETEXT = 13
    user32.OpenClipboard(None)
    try:
        user32.EmptyClipboard()
        hmem = ctypes.windll.kernel32.GlobalAlloc(0x0042, (len(text) + 1) * 2)  # GMEM_MOVEABLE
        ptr = ctypes.windll.kernel32.GlobalLock(hmem)
        ctypes.memmove(ptr, text.encode("utf-16-le") + b"\x00\x00", (len(text) + 1) * 2)
        ctypes.windll.kernel32.GlobalUnlock(hmem)
        user32.SetClipboardData(CF_UNICODETEXT, hmem)
    finally:
        user32.CloseClipboard()


def _post_ctrl_combo(hwnd: int, key_vk: int) -> None:
    """后台发 Ctrl+A / Ctrl+V（PostMessage，不抢焦点）。"""
    user32.PostMessageW(hwnd, 0x0100, 0x11, 0)          # Ctrl down
    user32.PostMessageW(hwnd, 0x0100, key_vk, 0)        # key down
    user32.PostMessageW(hwnd, 0x0101, key_vk, 0)        # key up
    user32.PostMessageW(hwnd, 0x0101, 0x11, 0)          # Ctrl up
    time.sleep(0.06)


def input_99_background(hwnd: int) -> None:
    """后台输入 99：剪贴板 + Ctrl+A 全选 + Ctrl+V 粘贴（Flash 常支持粘贴）。"""
    set_clipboard_text("99")
    _post_ctrl_combo(hwnd, 0x41)   # Ctrl+A
    _post_ctrl_combo(hwnd, 0x56)   # Ctrl+V
    time.sleep(0.3)


def send_text_dm_style(hwnd: int, text: str) -> None:
    """后台文本发送：用 SendMessageTimeout 给窗口发 WM_KEYDOWN/WM_CHAR/WM_KEYUP。

    有些 Flash 输入框对 PostMessage 没反应、对同步 SendMessage 有反应，先试这个。
    """
    SMTO_ABORTIFHUNG = 0x0002
    for ch in text:
        vk = ord(ch)
        sc = (user32.MapVirtualKeyW(vk, 0) & 0xFF)
        res = wt.DWORD(0)
        user32.SendMessageTimeoutW(hwnd, 0x0100, vk, (sc << 16) | 1, SMTO_ABORTIFHUNG, 200, ctypes.byref(res))
        user32.SendMessageTimeoutW(hwnd, 0x0102, vk, 1, SMTO_ABORTIFHUNG, 200, ctypes.byref(res))
        user32.SendMessageTimeoutW(hwnd, 0x0101, vk, (sc << 16) | 0xC1, SMTO_ABORTIFHUNG, 200, ctypes.byref(res))
        time.sleep(0.03)


def type_text_foreground(hwnd: int, text: str) -> None:
    """真实键盘输入（keybd_event 走系统焦点）：Flash 输入框通常不认 PostMessage，
    只能短暂把游戏窗口置前再敲键。仅用于购买数量这类必须真键盘的地方。"""
    top = user32.GetAncestor(hwnd, 2) or hwnd
    if user32.IsIconic(top):
        user32.ShowWindow(top, 9)   # SW_RESTORE
    user32.ShowWindow(top, 5)       # SW_SHOW
    user32.SetActiveWindow(top)
    user32.SetForegroundWindow(top)
    time.sleep(0.25)
    for ch in text:
        vk = ord(ch)
        user32.keybd_event(vk, 0, 0, 0)   # 按下
        user32.keybd_event(vk, 0, 2, 0)   # 抬起
        time.sleep(0.05)


def quickbuy_qty_is_99(win: WinInfo, btn: tuple[int, int]) -> bool:
    """把数量框放大 OCR，看是否已经是 99（用于验证输入是否成功）。"""
    try:
        im = grab(win)
        crop = im.crop((btn[0] - 54, btn[1] - 96, btn[0] + 4, btn[1] - 60)).resize((232, 144))
        return "99" in _norm_ocr(ocr_text(crop))
    except Exception:
        return False


def do_buy(win: WinInfo, buy_count: int = 99) -> None:
    """点 现有功勋 -> 快速购买 -> 1级 -> 数量(默认99) -> 购买。

    只有 OCR 识别到「购买」按钮后，才会选 1级、点数量框输入 99，
    并且「购买」按钮的位置以 OCR 识别到的为准。
    """
    print("  no 1-level packet -> open quick buy -> count", buy_count)
    try:
        im = grab(win)
        already = quickbuy_page(im)
    except Exception:
        already = False
    if not already:
        click(win, PT_MERIT, 0.4)
        time.sleep(0.8)
    btn = None
    for _ in range(3):
        try:
            im = grab(win)
        except Exception:
            im = grab(background_prepare(win.hwnd))
        btn = find_quickbuy_buy_button(im)
        if btn:
            break
        if not already:
            click(win, PT_MERIT, 0.3)
            time.sleep(0.8)
    if not btn:
        print("  未识别到「购买」按钮（快速购买弹窗未打开），跳过本次购买")
        return
    print(f"  OCR 识别到购买按钮 @ {btn}")
    # 选 1级（OCR 找数字 1，找不到用基准坐标）
    try:
        pt_lv = find_quickbuy_level1(grab(win), win)
    except Exception:
        pt_lv = _sc(win, PT_QUICK_LEVEL1)
    click_abs(win, pt_lv[0], pt_lv[1], 0.3)
    # 数量框在购买按钮正上方偏左（实测相对偏移 -26,-84）
    cpt = (btn[0] - 26, btn[1] - 84)
    click_abs(win, cpt[0], cpt[1], 0.2)
    time.sleep(0.3)
    # 优先用 OP 插件后台绑定+后台粘贴/发送文本；失败再回退原生剪贴板 Ctrl+V / SendMessage
    try:
        import op_backend
        op_backend.bind_background(win.hwnd)
        op_backend.send_paste_background(win.hwnd, str(buy_count))
        time.sleep(0.3)
        op_backend.send_string_background(win.hwnd, str(buy_count))
    except Exception as e:
        print("  OP 后台输入失败，回退原生方案:", repr(e))
        input_99_background(win.hwnd)
        time.sleep(0.4)
        send_text_dm_style(win.hwnd, str(buy_count))
    time.sleep(0.4)
    click_abs(win, btn[0], btn[1], 0.4)   # 点识别到的「购买」按钮
    time.sleep(0.8)
    press_enter(0.4, win.hwnd)  # 可能有确认框
    time.sleep(0.5)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-windows", action="store_true")
    ap.add_argument("--window-title", default=None, help="窗口标题包含的字，例如 大号")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--rounds", type=int, default=1, help="最多开多少轮")
    ap.add_argument("--buy-count", type=int, default=99, help="没有5级红包时买几个（默认 99）")
    ap.add_argument("--assume-empty", action="store_true", help="不依赖OCR，直接调用一次自动购买")
    args = ap.parse_args()

    if args.list_windows:
        for w in enum_windows():
            print(w.hwnd, repr(w.title), (w.left, w.top, w.right, w.bottom), w.w, w.h)
        return 0

    win = pick_window(args.window_title)
    print("window:", win.hwnd, win.title, (win.left, win.top, win.right, win.bottom), win.w, win.h)

    tpls = load_keep_templates()
    print("keep templates:", tpls)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shot = grab(win)
    shot.save(OUT_DIR / "bot_dryrun.png")
    annotate(shot, win).save(OUT_DIR / "bot_dryrun_annotated.png")
    print("saved bot_dryrun.png / bot_dryrun_annotated.png")
    if not args.run:
        # dry-run 时列一下每个格子的 empty/match，方便调
        for r, c, b in cell_boxes(win):
            cell = shot.crop(b)
            print(r, c, "EMPTY" if cell_is_empty(cell) else f"CELL match={match_keep(cell, tpls)}")
        print("dry-run only. add --run to actually click.")
        return 0

    n = read_count_hint(shot)
    print("read 5-level count:", n)
    # 主流程 = 显式有限状态机（见 ddt_gongxun_state_machine.py）
    from ddt_gongxun_state_machine import GongxunStateMachine
    import threading
    sm = GongxunStateMachine(win.hwnd, buy_count=args.buy_count, max_rounds=args.rounds,
                             stop_event=threading.Event(), assume_empty_first=args.assume_empty)
    sm.run()
    print("state machine final:", sm.state.value, "rounds:", sm.rounds_done)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
