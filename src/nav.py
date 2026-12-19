# -*- coding: utf-8 -*-
"""游戏内导航（OCR 文字锚点 + 位图找图）。

流程（按用户要求）：
  1. 判断当前页面；
  2. 背包 → 道具 → 找「一级功勋红包」→ 点开进入「开启功勋红包」界面；
  3. 背包里没有 → 去「公会俱乐部」→「公会商店」购买一次 1级功勋红包 → 再回 2。
"""
from __future__ import annotations

import time

import ddt_gongxun_redpacket_bot as bot
import op_backend
import vision


def _grab(win):
    return bot.grab(win)


def _click_text(win, im, target: str, dy: int = 0) -> bool:
    c = vision.find_text_center(im, target)
    if not c:
        return False
    op_backend.click_background(win.hwnd, c[0], c[1] + dy)
    time.sleep(0.9)
    return True


def _activate(win):
    im = _grab(win)
    if any(k in bot._norm_ocr(bot.ocr_text(im)) for k in ("继续操作", "点击游戏画面")):
        bot.click_center_op(win.hwnd)
        time.sleep(0.6)


def _goto_backpack(win) -> bool:
    """从大厅/商城回到背包并点道具。"""
    for _ in range(6):
        im = _grab(win)
        pg = vision.page_anchors(im)
        if pg == "BACKPACK":
            return _click_text(win, im, "道具", dy=8)
        if _click_text(win, im, "背包", dy=8):
            continue
        _click_text(win, im, "返回", dy=8)
        time.sleep(0.4)
    return False


def _goto_guild_shop(win) -> bool:
    """大厅 → 公会俱乐部 → 公会商店。"""
    for _ in range(8):
        im = _grab(win)
        pg = vision.page_anchors(im)
        if pg == "GUILD_SHOP":
            return True
        if pg in ("GUILD", "MAIN", "UNKNOWN"):
            # 先找「公会」文字，没有就打开「更多」菜单再找
            if _click_text(win, im, "公会俱乐部", dy=8) or _click_text(win, im, "公会", dy=8):
                continue
            _click_text(win, im, "更多", dy=8)
            continue
        _click_text(win, im, "返回", dy=8)
        time.sleep(0.4)
    return False


def nav_to_gongxun(win, buy: bool = True, max_steps: int = 30) -> bool:
    """自动导航到「开启功勋红包」页面。"""
    for _ in range(max_steps):
        _activate(win)
        try:
            im = _grab(win)
        except Exception:
            time.sleep(0.6)
            continue
        pg = vision.page_anchors(im)

        if pg == "OVERLAY":
            bot.click_center_op(win.hwnd)
            time.sleep(0.6)
            continue

        if pg == "GONGXUN":
            return True

        if pg == "BACKPACK":
            # 点道具，再找一级功勋红包
            _click_text(win, im, "道具", dy=8)
            continue

        # 在大厅/商城/公会等：先试背包路线
        if pg in ("MAIN", "GUILD", "GUILD_SHOP", "UNKNOWN"):
            # 1) 开背包 → 道具 → 找红包
            if _goto_backpack(win):
                continue
            # 2) 背包里没红包：去公会俱乐部→公会商店 购买一次
            if buy and _goto_guild_shop(win):
                bot.do_buy(win, 1)
                time.sleep(1.0)
                continue
            # 没找到入口：点返回/更多兜底
            _click_text(win, im, "返回", dy=8)
            _click_text(win, im, "更多", dy=8)
            continue
        time.sleep(0.6)
    return False
