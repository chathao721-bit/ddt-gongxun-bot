# -*- coding: utf-8 -*-
"""游戏内导航：判断当前页面，自动走到「开启功勋红包」界面。

流程（按用户要求）：
  1. 判断当前在什么页面（大厅 / 背包 / 商城 / 功勋红包 / 遮罩）；
  2. 打开 背包 → 道具 → 找「一级功勋红包」→ 点开进入「开启功勋红包」界面；
  3. 找不到红包就去 商城 购买一次 1级功勋红包，再回 2。

所有点击都用 OCR 按文字定位 + OP 后台点击，避免写死坐标。
"""
from __future__ import annotations

import time

import ddt_gongxun_redpacket_bot as bot
import op_backend


# 页面关键字
_GX = ("开启功勋红包", "功勋红包")
_OVERLAY = ("继续操作", "点击游戏画面")
_BACKPACK = ("道具", "背包")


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
    """在 OCR 文本行里找 target（如「背包」「道具」），返回其中心 (x, y) 或 None。

    Windows OCR 逐字拆分，所以按字符索引回推该段文字的词位置。
    """
    target = bot._norm_ocr(target)
    for line in _lines(im):
        raw = "".join(w[0] for w in line)
        norm = bot._norm_ocr(raw)
        idx = norm.find(target)
        if idx < 0:
            continue
        ws = line
        seg = ws[idx: idx + len(target)]
        if seg:
            x0 = min(w[1] for w in seg)
            x1 = max(w[1] + w[3] for w in seg)
            y0 = min(w[2] for w in seg)
            y1 = max(w[2] + w[4] for w in seg)
            return ((x0 + x1) // 2, (y0 + y1) // 2)
    return None


def click_text(win, im, target: str, dy: int = 0) -> bool:
    c = find_text_center(im, target)
    if not c:
        return False
    op_backend.click_background(win.hwnd, c[0], c[1] + dy)
    time.sleep(1.0)
    return True


def page_kind(im) -> str:
    t = bot._norm_ocr(bot.ocr_text(im))
    if any(k in t for k in _OVERLAY):
        return "OVERLAY"
    if bot.screen_kind(im)[0] == "GONGXUN":
        return "GONGXUN"
    if any(k in t for k in _BACKPACK) and "道具" in t:
        return "BACKPACK"
    if "商城" in t or "快速购买" in t:
        return "SHOP"
    return "MAIN"


def activate(win) -> None:
    try:
        im = bot.grab(win)
        if any(k in bot._norm_ocr(bot.ocr_text(im)) for k in _OVERLAY):
            bot.click_center_op(win.hwnd)
            time.sleep(0.6)
    except Exception:
        pass


def nav_to_gongxun(win, max_steps: int = 14) -> bool:
    """自动导航到「开启功勋红包」页面。成功返回 True。"""
    for _ in range(max_steps):
        try:
            im = bot.grab(win)
        except Exception:
            im = None
        if im is None:
            time.sleep(0.8)
            continue
        pg = page_kind(im)
        if pg == "OVERLAY":
            bot.click_center_op(win.hwnd)
            time.sleep(0.8)
            continue
        if pg == "GONGXUN":
            return True
        if pg in ("MAIN", "SHOP"):
            # 打开背包
            if click_text(win, im, "背包", dy=8):
                continue
            # 没找到「背包」文字就点「商城」兜底
            click_text(win, im, "商城", dy=8)
            continue
        if pg == "BACKPACK":
            # 1) 先点「道具」标签
            if click_text(win, im, "道具", dy=8):
                continue
            # 2) 找「一级功勋红包」或「功勋红包」并点开
            c = find_text_center(im, "一级功勋红包") or find_text_center(im, "功勋红包") or find_text_center(im, "功勋")
            if c:
                op_backend.click_background(win.hwnd, c[0], c[1] + 8)
                time.sleep(1.0)
                continue
            # 3) 背包里没有红包 → 回大厅去商城购买一次
            click_text(win, im, "返回", dy=8) or click_text(win, im, "关闭", dy=8)
            time.sleep(0.5)
            continue
        time.sleep(0.6)
    return False
