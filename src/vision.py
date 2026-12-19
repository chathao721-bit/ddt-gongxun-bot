# -*- coding: utf-8 -*-
"""位图找图（OP FindPic）封装 + 页面锚点判定。

每个页面用「OCR 文字锚点」判断；按钮/图标用「位图模板」找图点击。
模板放在 assets/pics/*.bmp，用 OP FindPic 在绑定窗口内搜索。
"""
from __future__ import annotations

import ddt_gongxun_redpacket_bot as bot
import op_backend

PIC_DIR = bot.PROJECT_ROOT / "assets" / "pics"


def pic_path(name: str) -> str:
    return str(PIC_DIR / f"{name}.bmp")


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


def _lines(im):
    words = sorted(bot.ocr_words(im), key=lambda w: (w[2], w[1]))
    lines, cur, last = [], [], None
    for w in words:
        if last is None or abs(w[2] - last) <= 16:
            cur.append(w); last = w[2]
        else:
            lines.append(cur); cur = [w]; last = w[2]
    if cur:
        lines.append(cur)
    return lines


def find_text_center(im, target: str):
    """在 OCR 文本行里找 target（如「背包」「道具」），返回其中心 (x, y) 或 None。"""
    target = bot._norm_ocr(target)
    for line in _lines(im):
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
    if "公会商店" in t:
        return "GUILD_SHOP"
    if "道具" in t and "背包" in t:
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
