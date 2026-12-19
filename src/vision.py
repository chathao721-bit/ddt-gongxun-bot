# -*- coding: utf-8 -*-
"""位图找图（OP FindPic）封装 + 页面锚点判定。

每个页面用「OCR 文字锚点」判断；按钮/图标用「位图模板」找图点击。
模板放在 assets/pics/*.bmp，用 OP FindPic 在绑定窗口内搜索。
"""
from __future__ import annotations

import ctypes
import time
from pathlib import Path

import numpy as np
from PIL import Image

import ddt_gongxun_redpacket_bot as bot
import op_backend

PIC_DIR = bot.PROJECT_ROOT / "assets" / "pics"


def pic_path(name: str) -> str:
    return str(PIC_DIR / f"{name}.bmp")


# 位图特征缓存：name -> (icon_w, icon_h, [(fx,fy,(r,g,b)),...])
_PIC_FEATS: dict[str, tuple] = {}
_PIC_GRAY: dict[str, np.ndarray] = {}


def _pic_gray(name: str) -> np.ndarray:
    """模板灰度图（归一化：均值0 方差1），用于二次验证（灰度相关）。"""
    if name not in _PIC_GRAY:
        p = PIC_DIR / f"{name}.png"
        if not p.exists():
            p = PIC_DIR / f"{name}.bmp"
        g = np.asarray(Image.open(p).convert("L"), dtype=np.float32)
        _PIC_GRAY[name] = (g - g.mean()) / (g.std() + 1e-6)
    return _PIC_GRAY[name]


def _gray_corr_at(im, name: str, cx: int, cy: int) -> float:
    """候选中心的灰度模板相关（-1..1）。"""
    try:
        iw, ih, _ = _pic_feats(name)
        g = np.asarray(im.convert("L"), dtype=np.float32)
        x0, y0 = cx - iw // 2, cy - ih // 2
        if x0 < 0 or y0 < 0 or x0 + iw > g.shape[1] or y0 + ih > g.shape[0]:
            return -1.0
        crop = g[y0:y0 + ih, x0:x0 + iw]
        c = (crop - crop.mean()) / (crop.std() + 1e-6)
        return float((c * _pic_gray(name)).mean())
    except Exception:
        return -1.0


def _pic_feats(name: str):
    if name not in _PIC_FEATS:
        p = PIC_DIR / f"{name}.png"
        if not p.exists():
            p = PIC_DIR / f"{name}.bmp"
        im = Image.open(p).convert("RGB")
        feats = bot._build_feature_map(Path(str(p)), gx=5, gy=4)
        _PIC_FEATS[name] = (im.size[0], im.size[1], feats)
    return _PIC_FEATS[name]


def find_icon(im, name: str, tol: int = 45, min_ratio: float = 0.6, box=None, min_corr: float = 0.0):
    """几何投票找图：特征点颜色匹配 + 位置一致性投票，返回图标中心 (x,y) 或 None。

    box=(x0,y0,x1,y1) 可限定搜索区域（提高效率与精准度）。
    min_corr>0 时再加「灰度模板相关」二次验证（防把别的东西误认成该图标）。
    """
    iw, ih, feats = _pic_feats(name)
    if not feats:
        return None
    a = np.asarray(im.convert("RGB"), dtype=np.int32)
    if box is not None:
        x0, y0, x1, y1 = box
        a = a[y0:y1, x0:x1]
        bx, by = x0, y0
    else:
        bx, by = 0, 0
    H, W = a.shape[:2]
    from collections import defaultdict
    votes: dict[tuple, set] = defaultdict(set)
    for fi, (fx, fy, (r, g, b)) in enumerate(feats):
        ox_t = int(fx * (iw - 1)); oy_t = int(fy * (ih - 1))
        diff = np.abs(a - np.array([r, g, b])).max(axis=2)
        ys, xs = np.where(diff <= tol)
        for y, x in zip(ys.tolist(), xs.tolist()):
            key = ((x - ox_t) // 3, (y - oy_t) // 3)
            votes[key].add(fi)          # 按“特征点个数”投票，不是像素数
    if not votes:
        return None
    # 取票数靠前的候选；若设了 min_corr 再用灰度模板相关二次验证（防误识别）
    cands = sorted(votes.items(), key=lambda kv: len(kv[1]), reverse=True)[:8]
    for (gx, gy), vset in cands:
        if len(vset) < len(feats) * min_ratio:
            break
        cx = bx + gx * 3 + iw // 2
        cy = by + gy * 3 + ih // 2
        if min_corr <= 0 or _gray_corr_at(im, name, cx, cy) >= min_corr:
            return (cx, cy)
    return None


def click_icon_box(win, name: str, tol: int = 45, box=None, min_corr: float = 0.0) -> bool:
    """在限定区域找图标并后台 SendMessage 双击。"""
    im = bot.grab(win)
    pt = find_icon(im, name, tol, box=box, min_corr=min_corr)
    if pt:
        lp = (int(pt[1]) << 16) | (int(pt[0]) & 0xFFFF)
        for _ in range(2):
            bot.user32.SendMessageW(win.hwnd, 0x0200, 0, lp)
            bot.user32.SendMessageW(win.hwnd, 0x0201, 1, lp)
            bot.user32.SendMessageW(win.hwnd, 0x0202, 0, lp)
            time.sleep(0.12)
        time.sleep(1.0)
        return True
    return False


def click_icon(win, name: str, tol: int = 45) -> bool:
    """找到图标并后台 SendMessage 双击（不限区域，旧接口保留）。"""
    im = bot.grab(win)
    pt = find_icon(im, name, tol)
    if pt:
        lp = (int(pt[1]) << 16) | (int(pt[0]) & 0xFFFF)
        for _ in range(2):
            bot.user32.SendMessageW(win.hwnd, 0x0200, 0, lp)
            bot.user32.SendMessageW(win.hwnd, 0x0201, 1, lp)
            bot.user32.SendMessageW(win.hwnd, 0x0202, 0, lp)
            time.sleep(0.12)
        time.sleep(1.0)
        return True
    return False


# ---------------- 位图场景判定 ----------------
# 用户提供的场景位图模板（assets/pics/*.bmp）。
# 每个模板 = 一个场景的锚点图。用 find_icon（特征投票+灰度相关）找。
# BOX 限定每张位图可能出现的区域（提高准确度+效率）：
_SCENE_BITMAPS: dict[str, list[tuple[str, tuple | None]]] = {
    # 「开启功勋红包」窗口标题文字 → GONGXUN 主证据（标题在窗口左上角）
    "GONGXUN": [("开启功勋红包页面", (0, 30, 300, 90)),
                ("开启勋章红包", (0, 30, 300, 90))],
    # 「正在开启」状态下的红包动画特征 → OPENING（动画在画面中央）
    "OPENING": [("正在开启功勋红包", (350, 230, 650, 420))],
    # 公会商城里的绿宝石坠饰图标 → GUILD_SHOP（图标在商城列表第一行）
    "GUILD_SHOP": [("公会商城内", (180, 130, 480, 260))],
}


def scene_by_bitmap(im) -> tuple[str, tuple | None]:
    """用位图锚点判断当前场景。返回 (场景名, 锚点位置) 或 (None, None)。

    位图锚点比 OCR 稳定，作为 GONGXUN/OPENING/GUILD_SHOP 的主判定证据。
    每张位图只在它可能出现的区域(BOX)内查找。
    """
    for scene, entries in _SCENE_BITMAPS.items():
        for name, box in entries:
            pt = find_icon(im, name, tol=45, min_ratio=0.6, box=box, min_corr=0.5)
            if pt:
                return scene, pt
    return None, None


def find_pic(win, name: str, sim: float = 0.9):
    """在绑定窗口内找位图模板，返回 (x, y) 或 None。"""
    try:
        op_backend.bind_background(win.hwnd)
        op = op_backend.get_op()
        r = op.FindPic(0, 0, win.w, win.h, pic_path(name), "202020", sim, 0)
        if r and "," in str(r):
            parts = str(r).split(",")
            x, y = int(float(parts[0])), int(float(parts[1]))
            if x >= 0 and y >= 0:
                return (x, y)
    except Exception:
        pass
    return None


def click_pic(win, name: str, sim: float = 0.9) -> bool:
    pt = find_pic(win, name, sim)
    if pt:
        op_backend.click_background(win.hwnd, pt[0], pt[1])
        return True
    return False


def _lines(im, box=None):
    words = sorted(bot.ocr_words(im, box), key=lambda w: (w[2], w[1]))
    lines, cur, last = [], [], None
    for w in words:
        if last is None or abs(w[2] - last) <= 16:
            cur.append(w); last = w[2]
        else:
            cur.sort(key=lambda w: w[1])
            lines.append(cur); cur = [w]; last = w[2]
    if cur:
        cur.sort(key=lambda w: w[1])
        lines.append(cur)
    return lines


def find_text_center(im, target: str, box=None):
    """在 OCR 文本行里找 target（如「背包」「道具」），返回其中心 (x, y) 或 None。box 限定搜索区域。"""
    target = bot._norm_ocr(target)
    for line in _lines(im, box):
        norm = bot._norm_ocr("".join(w[0] for w in line))
        idx = norm.find(target)
        if idx < 0:
            continue
        seg = line[idx: idx + len(target)]
        if seg:
            x0 = min(w[1] for w in seg)
            x1 = max(w[1] + w[3] for w in seg)
            y0 = min(w[2] for w in seg)
            y1 = max(w[2] + w[4] for w in seg)
            return ((x0 + x1) // 2, (y0 + y1) // 2)
    return None


# ---------------- 页面锚点（OCR 文字） ----------------
def page_anchors(im) -> str:
    """返回当前页面标识：OVERLAY / GONGXUN / BACKPACK / GUILD_SHOP / GUILD / TOWN / GAMEHALL / UNKNOWN"""
    t = bot._norm_ocr(bot.ocr_text(im))
    if ("继续操作" in t) or ("点击游戏画面" in t):
        return "OVERLAY"
    if bot.screen_kind(im)[0] == "GONGXUN":
        return "GONGXUN"
    if ("公会等级" in t) or ("公会公告" in t) or ("公会事件" in t):
        return "GUILD"
    if "公会商店" in t or "公会商城" in t:
        return "GUILD_SHOP"
    if "道具" in t and "背包" in t:
        return "BACKPACK"
    if "个人资料" in t or "背包整理" in t:
        return "BACKPACK"
    # 游戏大厅：有 快速组队/开始游戏（优先）
    if "开始游戏" in t or "快速组队" in t:
        return "GAMEHALL"
    # 小镇：多个建筑名 + 退出
    if any(k in t for k in ("训练场", "购物中心", "拍卖场", "师徒圣殿", "结婚礼堂", "名人堂", "远征码头", "铁匠铺")):
        return "TOWN"
    # 公会界面：公会公告/事件/捐献/维持费 等
    if any(k in t for k in ("公会公告", "公会事件", "捐献", "维持费", "公会周亩", "公会使命")):
        return "GUILD"
    if "公会俱乐部" in t:
        return "GUILD"
    return "UNKNOWN"
