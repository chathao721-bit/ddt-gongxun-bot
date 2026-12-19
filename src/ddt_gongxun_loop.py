# -*- coding: utf-8 -*-
"""循环式控制器：每轮「抓屏 → 判断场景 → 做对应操作」。

替代状态机（状态机状态多、异常易退出）。核心就一个 while 循环：
看当前是什么场景（page_anchors），就做该场景该做的事；做一步立刻回到循环重新判断。
"""
from __future__ import annotations

import time
import traceback

import ddt_gongxun_redpacket_bot as bot
import vision
import nav

MERIT_STOP_BELOW = 1000  # 现有功勋 < 1000 且 1级数量=0 → 任务结束

# 「个人资料→道具」页 的格子区（只在格子区里找 1级功勋红包，别处不找 → 更准更快）
PACKET_BOX = (538, 143, 868, 348)


class LoopRunner:
    def __init__(self, hwnd: int, *, max_rounds: int = 0, stop_event=None,
                 log=None, sell_unknown: bool = True, collect_ji: bool = True,
                 collect_qianghua: bool = True, assume_empty_first: bool = False):
        self.hwnd = hwnd
        self.max_rounds = max_rounds
        self.stop_event = stop_event
        self._logfn = log or print
        self.sell_unknown = sell_unknown
        self.collect_ji = collect_ji
        self.collect_qianghua = collect_qianghua
        self.tpls = bot.load_keep_templates()
        self.win = None
        self.rounds_done = 0
        self.result = None          # None=运行中 / "DONE" / "STOPPED"
        self.last_scene = None
        self.need_buy = False       # 需要去公会商城买 1级功勋红包
        self.buy_state = "BUY_WAIT" # BUY_WAIT=要买 / BUY_DONE=已买 / BUY_FAIL
        self.buy_tries = 0
        self.bp_tries = 0
        self.unknown_streak = 0    # 连续 UNKNOWN 次数（场景判断误差的试错计数）

    def _log(self, s: str) -> None:
        self._logfn(s)

    # ------------------------------------------------------------------
    def run(self) -> str:
        self._log("[loop] 循环控制器启动")
        while True:
            if self.stop_event is not None and self.stop_event.is_set():
                self._log("[loop] 收到停止请求")
                return "STOPPED"
            if self.result:
                return self.result
            try:
                self.tick()
            except Exception:
                self._log("[loop] tick 异常:\n" + traceback.format_exc())
                time.sleep(1.0)
            if self.max_rounds and self.rounds_done >= self.max_rounds:
                self._log(f"[loop] 已完成 {self.rounds_done} 轮 -> 结束")
                return "DONE"

    # ------------------------------------------------------------------
    def tick(self) -> None:
        """做一步：抓屏 → 判断场景 → 分派。

        场景判断有试错机制：连续 UNKNOWN 时按次数升级自救动作
        （重试→激活→Esc/返回→关面板/窗口），绝不卡死。
        """
        self.win = bot.background_prepare(self.hwnd)
        shot = bot.grab(self.win)
        scene = vision.page_anchors(shot)
        if scene != self.last_scene:
            self._log(f"[loop] 场景 -> {scene}")
            self.last_scene = scene
            if scene != "UNKNOWN":
                self.unknown_streak = 0

        # ---- UNKNOWN：场景识别失败，给试错机会，逐级自救 ----
        if scene in ("UNKNOWN", None):
            self.unknown_streak += 1
            n = self.unknown_streak
            self._log(f"[loop] 场景 UNKNOWN 第 {n} 次，自救动作 {n}")
            if n == 1:
                time.sleep(1.0)                    # 可能画面正在切换，等一下再判
            elif n == 2:
                bot.activate_game(self.hwnd)       # 激活窗口去掉「点击继续」
                time.sleep(0.8)
            elif n == 3:
                self._click_close_buttons(shot)    # 点「返回/退出/X」类关闭按钮
                time.sleep(0.8)
            elif n == 4:
                self._click_close_buttons(shot, force_xy=(915, 42))    # 个人资料面板 X
                time.sleep(0.8)
            elif n == 5:
                self._click_close_buttons(shot, force_xy=(920, 55))    # 功勋红包窗 X
                time.sleep(0.8)
            elif n == 6:
                self._click_close_buttons(shot, force_xy=(838, 40))    # 公会商城 X
                time.sleep(0.8)
            else:
                # 7+: 按 Esc + 疯狂点所有已知关闭位，直到场景恢复
                op = None
                try:
                    import op_backend
                    op = op_backend.get_op()
                    op.KeyPress(27)
                except Exception:
                    pass
                self._click_close_buttons(shot, force_xy=(915, 42))
                if n >= 12:
                    self._log("[loop] UNKNOWN 超过 12 次，重置计数继续试")
                    self.unknown_streak = 0
            time.sleep(0.8)
            return

        # ---- 正常场景分派 ----
        if scene == "GONGXUN":
            self._tick_gongxun(shot)
            return
        if scene == "BACKPACK":
            self._tick_backpack(shot)
            return
        if scene == "GUILD_SHOP":
            self._tick_guild_shop(shot)
            return
        if scene == "GUILD":
            if vision.click_icon(self.win, "公会商城"):
                time.sleep(1.0)
                return
            nav.go_home(self.win)
            return
        if scene == "TOWN":
            if self.need_buy:
                # 位图找「公会俱乐部」建筑，OCR 读不出时兜底
                c = vision.find_icon(shot, "guild_club", 45, 0.6) or \
                    vision.find_text_center(shot, "公会俱乐部", nav.TOWN_BOX)
                if c:
                    bot.click_abs(self.win, c[0], c[1] + 40, 0.3)
                    time.sleep(1.2)
                    return
            self._open_backpack(shot)
            return
        if scene == "GAMEHALL":
            # 位图找「返回」按钮，OCR 兜底
            c = vision.find_icon(shot, "nav_back", 45, 0.6, nav.NAV_BOX) or \
                vision.find_text_center(shot, "返回", nav.NAV_BOX)
            if c:
                bot.click_abs(self.win, c[0], c[1] - 12, 0.3)
                time.sleep(1.0)
                return
            nav.go_home(self.win)
            return
        # 其它：回小镇
        nav.go_home(self.win)

    def _click_close_buttons(self, shot, force_xy=None) -> None:
        """点可能的关闭按钮：位图/OCR 找「返回/退出」，或指定固定坐标。"""
        clicked = False
        if force_xy is None:
            for name in ("nav_back", "退出"):
                c = (vision.find_icon(shot, name, 45, 0.6, nav.NAV_BOX)
                     or vision.find_text_center(shot, name, nav.NAV_BOX))
                if c:
                    bot.click_abs(self.win, c[0], c[1] - 12, 0.3)
                    clicked = True
                    break
        if not clicked:
            xy = force_xy or (915, 42)
            bot.click_abs(self.win, xy[0], xy[1], 0.3)

    # ------------------------------------------------------------------
    def _open_backpack(self, shot) -> None:
        # 位图优先（两个模板都试：不同界面背景下的背包按钮），OCR 兜底，最后固定坐标
        c = (vision.find_icon(shot, "nav_backpack", 45, 0.6, nav.NAV_BOX)
             or vision.find_icon(shot, "nav_backpack2", 45, 0.6, nav.NAV_BOX)
             or vision.find_text_center(shot, "背包", nav.NAV_BOX)
             or (643, 590))   # OCR 偶尔读不出「背包」→ 用实测固定位置兜底
        bot.click_abs(self.win, c[0], c[1] - 24, 0.3)
        time.sleep(1.0)
        self.bp_tries = 0

    def _tick_backpack(self, shot) -> None:
        """个人资料面板：先切到「道具」页签 → 找 1级功勋红包 图标 → 打开；没有 → 回小镇去买。"""
        # 进 BACKPACK 第一拍先点「道具」页签（装备页会误匹配到别的图标）
        if self.bp_tries == 0:
            nav.send_click(self.win, 885, 347)
            time.sleep(0.8)
            self.bp_tries = 1
            return
        pt = vision.find_icon(shot, "一级功勋红包", 45, 0.6, PACKET_BOX, min_corr=0.55)
        if pt:
            nav.send_click(self.win, pt[0], pt[1])
            time.sleep(0.8)
            nav.send_click(self.win, pt[0] + 39, pt[1] + 13)   # 菜单「打开」
            time.sleep(1.2)
            shot2 = bot.grab(self.win)
            if vision.page_anchors(shot2) == "GONGXUN":
                self.bp_tries = 0
                return
            # 点了没进「开启功勋红包」= 误匹配（包里其实没有红包）
        self.bp_tries += 1
        if self.bp_tries <= 3:
            nav.send_click(self.win, 885, 347)
            time.sleep(0.8)
            return
        # 道具页也没有红包 → 看功勋：<1000 → 任务结束；否则去公会商城买
        self.bp_tries = 0
        m = bot.read_merit_panel(shot)
        if m is not None and m < MERIT_STOP_BELOW:
            self._log(f"[loop] 背包无红包 且 功勋={m} < {MERIT_STOP_BELOW} -> 任务结束")
            self.result = "DONE"
            return
        self.need_buy = True
        self.buy_state = "BUY_WAIT"
        self.buy_tries = 0
        self._close_backpack()

    def _close_backpack(self) -> None:
        """点个人资料面板右上角 X 关闭面板。"""
        bot.click_abs(self.win, 915, 42, 0.3)
        time.sleep(0.8)

    def _tick_guild_shop(self, shot) -> None:
        """公会商城：用 buy 标记避免重复购买/死循环。

        - buy 标记状态：BUY_WAIT（要买，还没买）→ BUY_DONE（已买，去开红包）→ BUY_FAIL（买不成，结束）
        - 已买过就不再买：关掉商城 → 打开背包 → 道具 → 打开红包（一条龙），而不是直接跑开启流程
        - 买 3 次没成功 → 放弃（DONE）
        """
        if self.buy_state == "BUY_WAIT":
            ok = self._buy_in_guild_shop(shot)
            if ok:
                self.buy_state = "BUY_DONE"
                self._log("[loop] 购买成功 -> 关商城 → 打开背包找红包")
                self._close_guild_shop()
                time.sleep(0.8)
                # 直接打开背包（此时在公会界面/小镇，底部导航有「背包」）
                im = bot.grab(self.win)
                c = (vision.find_icon(im, "nav_backpack", 45, 0.6, nav.NAV_BOX)
                     or vision.find_text_center(im, "背包", nav.NAV_BOX)
                     or (643, 566))
                bot.click_abs(self.win, c[0], c[1] - 24, 0.3)
                time.sleep(1.0)
                return
            self.buy_tries += 1
            self._log(f"[loop] 购买第 {self.buy_tries} 次未确认成功")
            if self.buy_tries >= 3:
                self._log("[loop] 连续 3 次购买未成功 -> 放弃，结束任务")
                self.result = "DONE"
                return
            time.sleep(0.6)
            return
        if self.buy_state == "BUY_DONE":
            # 已买过但还在商城（可能上一拍没关掉）：关掉商城，打开背包
            self._close_guild_shop()
            time.sleep(0.8)
            im = bot.grab(self.win)
            c = (vision.find_icon(im, "nav_backpack", 45, 0.6, nav.NAV_BOX)
                 or vision.find_text_center(im, "背包", nav.NAV_BOX)
                 or (643, 566))
            bot.click_abs(self.win, c[0], c[1] - 24, 0.3)
            time.sleep(1.0)
            return
        # 没有购买任务却进了商城：可能是误入，直接关掉回小镇
        self._close_guild_shop()

    def _close_guild_shop(self) -> None:
        """点公会商城窗口右上角 X 关闭。"""
        bot.click_abs(self.win, 838, 40, 0.3)
        time.sleep(1.0)

    def _buy_in_guild_shop(self, shot) -> bool:
        win = self.win
        c = vision.find_text_center(shot, "1级功勋红包", box=(200, 140, 700, 300))
        if not c:
            bot.click_abs(win, 194, 145, 0.3)   # 点 LV1 页签
            time.sleep(0.8)
            shot = bot.grab(win)
        bot.click_abs(win, 550, 210, 0.3)        # 1级功勋红包行的「购买」
        time.sleep(1.0)
        shot = bot.grab(win)
        t = bot._norm_ocr(bot.ocr_text(shot))
        if "支付" in t:
            # 位图找「確定」按钮，OCR 兜底，最后固定坐标
            c2 = (vision.find_icon(shot, "btn_confirm", 45, 0.6, (380, 260, 640, 400))
                  or vision.find_text_center(shot, "確定", box=(380, 260, 640, 400))
                  or vision.find_text_center(shot, "确定", box=(380, 260, 640, 400))
                  or (432, 335))
            bot.click_abs(win, c2[0], c2[1], 0.3)
            time.sleep(1.0)
            return True
        return False

    # ------------------------------------------------------------------
    def _tick_gongxun(self, shot) -> None:
        """开启功勋红包页：数量0→结束/购买；有物品→收/卖；空→开启。"""
        win = self.win
        zero = bot.level1_count_is_zero(shot, win)
        merit = bot.read_merit(shot)
        if zero:
            if merit is not None and merit < MERIT_STOP_BELOW:
                self._log(f"[loop] 1级红包数量=0 且 现有功勋={merit} < {MERIT_STOP_BELOW} -> 任务结束")
                self.result = "DONE"
                return
            # 数量 0 但功勋还够 → 去公会商城买
            self.need_buy = True
            self.buy_state = "BUY_WAIT"
            self.buy_tries = 0
            self._close_gongxun_window()
            return
        # 弹出了「快速购买」窗：这是正常购买流程的一部分，**绝不主动关闭**——
        # 走完购买流程（购买→確認支付→確定）后窗口自然关闭。
        if bot.quickbuy_page(shot):
            self._log("[loop] 快速购买窗 -> 走购买流程（不关窗）")
            self._buy_from_quickbuy(shot)
            return
        occ, _full = bot.grid_stats(win, shot)
        if occ > 0:
            self._handle_items(shot)
            return
        self._do_open()

    def _buy_from_quickbuy(self, shot) -> None:
        """快速购买窗内买 1 个 1级功勋红包：点购买→確認支付→確定→窗自然关闭。"""
        win = self.win
        bot.click_abs(win, 500, 415, 0.3)   # 购买按钮
        time.sleep(1.0)
        shot2 = bot.grab(win)
        t = bot._norm_ocr(bot.ocr_text(shot2))
        if "支付" in t:
            c2 = (vision.find_icon(shot2, "btn_confirm", 45, 0.6, (380, 260, 640, 400))
                  or vision.find_text_center(shot2, "確定", box=(380, 260, 640, 400))
                  or vision.find_text_center(shot2, "确定", box=(380, 260, 640, 400))
                  or (432, 335))
            bot.click_abs(win, c2[0], c2[1], 0.3)
            time.sleep(1.0)

    def _close_gongxun_window(self) -> None:
        """点开启功勋红包窗口右上角 X 关掉。"""
        bot.click_abs(self.win, 920, 55, 0.3)
        time.sleep(0.8)

    def _do_open(self) -> None:
        """等开启按钮可点 → 选1级 → 点开启 → 等开启结束。

        连续开启只在「未购买、未开启」时判断/勾选（进到这里的画面应当是
        空格子+可点击的开启按钮）。
        快速购买窗是正常购买流程的一部分：**绝不主动关闭**，直接走完购买流程，
        窗口购买成功后自然关闭。
        """
        win = self.win
        shot = bot.grab(win)
        if bot.quickbuy_page(shot):
            self._log("[loop] 快速购买窗 -> 走购买流程（不关窗）")
            self._buy_from_quickbuy(shot)
            return
        # 此时是「未购买未开启」状态，才读/勾连续开启
        if not bot.continuous_checked(win, shot):
            self._log("[loop] 连续开启未勾 -> 点勾")
            bot.click(win, bot.PT_CONTINUOUS_CHECK, 0.25)
            time.sleep(0.3)
            shot = bot.grab(win)
        for _ in range(30):
            if bot.opening_button_state(shot, win) == "IDLE":
                break
            time.sleep(0.35)
            shot = bot.grab(win)
        pt = bot._sc(win, bot.PT_LV1_TAB)
        ok = False
        for _ in range(3):
            bot.click_abs(win, pt[0], pt[1], 0.3)
            time.sleep(0.5)
            shot = bot.grab(win)
            if bot.quickbuy_page(shot):
                self._log("[loop] 选级时弹出快速购买窗 -> 走购买流程")
                self._buy_from_quickbuy(shot)
                return
            if bot._selected_level_in_title(shot) == 1:
                ok = True
                break
        if not ok:
            self._log("[loop] 1级 tab 未确认选中 -> 跳过本次")
            return
        bot.click(win, bot.PT_OPEN, 0.25)
        self._wait_opening()

    def _wait_opening(self) -> None:
        t0 = time.time()
        idle = 0
        empty_since = None
        while time.time() - t0 < 90.0:
            time.sleep(0.35)
            try:
                cur = bot.grab(self.win)
            except Exception:
                continue
            btn = bot.opening_button_state(cur, self.win)
            occ, full = bot.grid_stats(self.win, cur)
            if occ == 0:
                if empty_since is None:
                    empty_since = time.time()
                elif time.time() - empty_since >= 4.0:
                    return
            else:
                empty_since = None
            idle = idle + 1 if btn == "IDLE" else 0
            if full or idle >= 3:
                return

    def _handle_items(self, shot) -> None:
        """奖励格有物品：识别可留物 → 逐个点击收取 → 全部出售。"""
        win = self.win
        pending = []
        for r, c, b in bot.cell_boxes(win):
            cell = shot.crop(b)
            if bot.cell_is_empty(cell):
                continue
            nm = bot.match_keep(cell, self.tpls)
            if nm:
                is_ji = nm.startswith("keep_ji_")
                is_q = nm == "keep_qianghuashi4"
                if (is_ji and not self.collect_ji) or (is_q and not self.collect_qianghua):
                    continue
                pending.append((r, c, b, nm))
        self._log(f"[loop] 可留 {len(pending)} 个: {[p[3] for p in pending]}")
        for r, c, b, nm in pending:
            cx, cy = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
            done = False
            for _ in range(3):
                bot.click_abs(win, cx, cy, 0.35)
                time.sleep(0.4)
                if bot.cell_is_empty(bot.grab(win).crop(b)):
                    done = True
                    break
            if not done:
                self._log(f"[loop] {nm} 点击3次仍未清空 -> 中止本轮避免误卖")
                return
        bot.click(win, bot.PT_SELL_ALL, 0.3)
        time.sleep(0.3)
        bot.press_enter(0.3, win.hwnd)
        time.sleep(0.8)
        shot2 = bot.grab(win)
        occ, _ = bot.grid_stats(win, shot2)
        self._log(f"[loop] 出售后剩余 {occ}")
        if occ == 0:
            self.rounds_done += 1
