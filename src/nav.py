# -*- coding: utf-8 -*-
"""游戏内导航（OCR 文字锚点 + 位图找图）。

流程（按用户要求）：
  1. 判断当前页面；
  2. 背包 → 道具 → 找「一级功勋红包」→ 点开进入「开启功勋红包」界面；
  3. 背包里没有 → 去「公会俱乐部」→「公会商店」购买一次 1级功勋红包 → 再回 2。
"""
from __future__ import annotations

import ctypes
import time

import ddt_gongxun_redpacket_bot as bot
import op_backend
import vision


def send_click(win, x, y, double: bool = False) -> None:
    """后台点击（SendMessageW 同步消息，不用前台鼠标）。

    实测：个人资料面板的「道具」页签、道具栏红包图标、右键菜单「打开」都用
    SendMessage 同步点击有效（PostMessage / OP windows 模式对这些无效）。
    """
    lp = (int(y) << 16) | (int(x) & 0xFFFF)
    for i in range(2 if double else 1):
        bot.user32.SendMessageW(win.hwnd, 0x0200, 0, lp)
        bot.user32.SendMessageW(win.hwnd, 0x0201, 1, lp)
        bot.user32.SendMessageW(win.hwnd, 0x0202, 0, lp)
        if double:
            time.sleep(0.12)
    time.sleep(0.3)


def real_click(win, x, y, double: bool = False) -> None:
    """真实鼠标点击（SetCursorPos + mouse_event）。

    实测：个人资料面板右侧「道具」页签只认真实鼠标，OP windows 模式消息点击无效。
    """
    top = bot.user32.GetAncestor(win.hwnd, 2) or win.hwnd
    try:
        bot.user32.SetForegroundWindow(top)
    except Exception:
        pass
    time.sleep(0.15)
    ctypes.windll.user32.SetCursorPos(int(win.left) + int(x), int(win.top) + int(y))
    time.sleep(0.08)
    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
    if double:
        time.sleep(0.05)
        ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
        ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.3)


def _grab(win):
    return bot.grab(win)


# 识别区域：底部导航条 / 小镇建筑区，避免全图 OCR
NAV_BOX = (0, 500, 1000, 600)
TOWN_BOX = (0, 0, 1000, 420)


def _click_text(win, im, target: str, dy: int = -24, box=NAV_BOX) -> bool:
    """按 OCR 文字点目标。默认 dy=-24：底部导航按钮的图标在文字上方约 24~52px 之间。"""
    c = vision.find_text_center(im, target, box)
    if not c:
        return False
    op_backend.click_background(win.hwnd, c[0], c[1] + dy)
    time.sleep(0.9)
    return True


def _activate(win):
    im = _grab(win)
    if any(k in bot._norm_ocr(bot.ocr_text(im)) for k in ("继续操作", "点击游戏画面")):
        bot.activate_game(win.hwnd)
        time.sleep(0.6)


def go_home(win, max_steps: int = 8) -> bool:
    """识别当前场景，不在小镇(TOWN)就点「返回/退出」回到小镇主页面。"""
    for _ in range(max_steps):
        _activate(win)
        try:
            im = _grab(win)
        except Exception:
            time.sleep(0.6)
            continue
        pg = vision.page_anchors(im)
        if pg == "TOWN":
            return True
        if pg == "OVERLAY":
            bot.activate_game(win.hwnd)
            time.sleep(0.6)
            continue
        # 位图找「返回/退出」按钮优先，OCR 兜底
        clicked = False
        for name in ("nav_back", "退出"):
            c = (vision.find_icon(im, name, 45, 0.6, nav.NAV_BOX)
                 or vision.find_text_center(im, name, nav.NAV_BOX))
            if c:
                op_backend.click_background(win.hwnd, c[0], c[1] - 12)
                clicked = True
                time.sleep(1.0)
                break
        if not clicked:
            time.sleep(0.6)
    return vision.page_anchors(_grab(win)) == "TOWN"


def _goto_backpack(win) -> bool:
    """点底部「背包」→ 打开个人资料面板（返回 True 表示面板已开）。"""
    for _ in range(6):
        im = _grab(win)
        pg = vision.page_anchors(im)
        if pg == "BACKPACK":
            return True
        # 位图优先，OCR 兜底
        c = (vision.find_icon(im, "nav_backpack", 45, 0.6, nav.NAV_BOX)
             or vision.find_icon(im, "nav_backpack2", 45, 0.6, nav.NAV_BOX)
             or vision.find_text_center(im, "背包", nav.NAV_BOX))
        if c:
            op_backend.click_background(win.hwnd, c[0], c[1] - 24)
            time.sleep(1.0)
            return True
        _click_text(win, im, "返回", dy=-24) or _click_text(win, im, "退出", dy=-24)
        time.sleep(0.4)
    return False


def _goto_guild_shop(win) -> bool:
    """小镇 → 公会俱乐部 → 公会商店。"""
    for _ in range(8):
        im = _grab(win)
        pg = vision.page_anchors(im)
        if pg == "GUILD_SHOP":
            return True
        if pg == "TOWN":
            # 位图找「公会俱乐部」建筑，OCR 兜底
            c = (vision.find_icon(im, "guild_club", 45, 0.6)
                 or vision.find_text_center(im, "公会俱乐部", TOWN_BOX))
            if c:
                op_backend.click_background(win.hwnd, c[0], c[1] + 40)   # 建筑在文字下方
                time.sleep(1.2)
                continue
        if pg == "GUILD":
            # 公会页「公会商城」入口图标在右下按钮区
            if vision.click_icon_box(win, "公会商城", (540, 400, 1000, 600)):
                time.sleep(1.0)
                continue
            _click_text(win, im, "公会商城", dy=8)
            continue
        if pg == "GUILD_SHOP":
            buy_guild_shop_lv1(win)
            time.sleep(1.0)
            continue
        _click_text(win, im, "返回", dy=-24) or _click_text(win, im, "退出", dy=-24)
        time.sleep(0.4)
    return False


def go_home(win, max_steps: int = 8) -> bool:
    """识别当前场景，不在小镇(TOWN)就点返回/退出/Esc 回到小镇主页面。"""
    for _ in range(max_steps):
        _activate(win)
        try:
            im = _grab(win)
        except Exception:
            time.sleep(0.6)
            continue
        pg = vision.page_anchors(im)
        if pg == "TOWN":
            return True
        if pg == "OVERLAY":
            bot.activate_game(win.hwnd)
            time.sleep(0.6)
            continue
        # 在游戏大厅/其他界面：点右下角「返回/退出」图标（文字上方 52px），再试 Esc
        clicked = False
        for key in ("返回", "退出"):
            c = vision.find_text_center(im, key)
            if c:
                op_backend.click_background(win.hwnd, c[0], c[1] - 52)
                clicked = True
                time.sleep(1.0)
                break
        if not clicked:
            op_backend.get_op().KeyPress(27)   # Esc
            time.sleep(1.0)
    return vision.page_anchors(_grab(win)) == "TOWN"


def buy_guild_shop_lv1(win) -> None:
    """在公会商城里买 1 个 1级功勋红包：
    1) 点 LV1 页签；2) 找「购买」按钮点；3) 有确认就点确认。
    目前 LV 页签/购买按钮 OCR 读不全，先用文字定位 + 兜底坐标。
    """
    im = _grab(win)
    _click_text(win, im, "LV1", dy=0) or _click_text(win, im, "1", dy=0)
    time.sleep(0.6)
    im = _grab(win)
    c = vision.find_text_center(im, "购买") or vision.find_text_center(im, "购")
    if c:
        op_backend.click_background(win.hwnd, c[0], c[1])
        time.sleep(1.0)
    im = _grab(win)
    for key in ("确认", "确定", "是"):
        c = vision.find_text_center(im, key)
        if c:
            op_backend.click_background(win.hwnd, c[0], c[1])
            time.sleep(0.8)
            break


def buy_guild_shop_lv1(win) -> None:
    """公会商城买 1 个 1级功勋红包（1级功勋红包在 **LV1 页签**里）：

    1) 点 LV1 页签；
    2) OCR 找「1级功勋红包」的「1」确定该行；
    3) 点该行右侧的购买按钮；
    4) 弹出「确认支付」→ 点「确定」完成购买。
    """
    im = _grab(win)
    # 1) 点 LV1 页签（1级功勋红包在 LV1 页签里）
    click_abs2(win, 194, 145)
    time.sleep(0.8)
    im = _grab(win)
    # 2) OCR 找「1级功勋红包」的「1」确定该行
    c = vision.find_text_center(im, "1级功勋红包", box=(200, 140, 700, 300)) \
        or vision.find_text_center(im, "1", box=(240, 140, 420, 300))
    row_y = c[1] if c else 220
    print("  1级功勋红包行 y =", row_y)
    # 2) 点该行右侧购买按钮（行高约 45，按钮在行右侧 x≈540）
    click_abs2(win, 540, row_y + 12)
    time.sleep(1.0)
    # 3) 确认支付 → 点「确定」
    im = _grab(win)
    t = bot._norm_ocr(bot.ocr_text(im))
    if ("确认支付" in t) or ("確認支付" in t):
        for key in ("确定", "確定"):
            cc = vision.find_text_center(im, key, box=(380, 260, 640, 400))
            if cc:
                click_abs2(win, cc[0], cc[1])
                time.sleep(0.8)
                return
        # 找不到文字就点弹窗左键（实测 430,342 为确定）
        click_abs2(win, 430, 342)
        time.sleep(0.8)


def click_abs2(win, x, y) -> None:
    op_backend.click_background(win.hwnd, x, y)


def nav_to_gongxun(win, buy: bool = True, max_steps: int = 30) -> bool:
    """自动导航到「开启功勋红包」页面。"""
    # 先确保回到小镇主页面
    go_home(win)
    for _ in range(max_steps):
        _activate(win)
        try:
            im = _grab(win)
        except Exception:
            time.sleep(0.6)
            continue
        pg = vision.page_anchors(im)

        if pg == "OVERLAY":
            bot.activate_game(win.hwnd)
            time.sleep(0.6)
            continue

        if pg == "GONGXUN":
            return True

        if pg == "BACKPACK":
            # 1) 道具网格里位图找「1级功勋红包」图标（不用坐标，动态找）
            pt = vision.find_icon(im, "一级功勋红包", 45, 0.6, (538, 143, 868, 348), min_corr=0.55)
            if pt is None:
                # 还在「装备」页：后台 SendMessage 点右侧「道具」页签 (885,347)
                send_click(win, 885, 347)
                time.sleep(0.8)
                continue
            # 2) 后台 SendMessage 点红包图标 → 弹菜单 → 点「打开」（图标右下 +39,+13）
            send_click(win, pt[0], pt[1])
            time.sleep(0.8)
            send_click(win, pt[0] + 39, pt[1] + 13)
            time.sleep(1.2)
            continue

        # 小镇/游戏大厅/公会等
        # 1) 开背包 → 道具 → 找红包
        if _goto_backpack(win):
            continue
        # 2) 没红包：公会俱乐部 → 公会商城 → 买 1 个 1级功勋红包（_goto_guild_shop 内已处理购买）
        if buy and _goto_guild_shop(win):
            time.sleep(1.0)
            continue
        _click_text(win, im, "返回", dy=-24) or _click_text(win, im, "退出", dy=-24)
        time.sleep(0.6)
    return False
