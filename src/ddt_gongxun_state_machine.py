#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""5级功勋红包自动脚本 —— 显式有限状态机（FSM）。

每个状态只做一件事，转移写日志；每个循环都先「检测画面」再决定下一步：

    INIT → SCREEN ──不是功勋红包页面──→ ERROR
            │(是)
            ↓
       CHECK_GRID ──有物品──→ ANALYZE → CLICK_KEEP → SELL → SCREEN ...
            │(空格子)                │(没识别到任何 keep / 全垃圾)
            ↓                        └→ SELL（出售垃圾）
          OPEN → WAIT_OPENING ─有物品→ ANALYZE
                     │(空格子=没红包)
                     └→ BUY → SCREEN

三个检测点（对应使用要求）：
  1. SCREEN      检测是否在「开启功勋红包」页面（popup 结构相似度 + 5级橙色 tab）
  2. WAIT_OPENING检测「是否正在开启」（画面变化）与「是否已满」（30格全占）
  3. CLICK_KEEP  逐个收取 keep 物品并复核格子已清空；SELL 才出售剩余垃圾

安全：
  - sell_unknown=False 时，只要奖励格里还有未识别物品就 ABORT_UNKNOWN，绝不点「全部出售」。
  - sell_unknown=True（默认）时：先把识别出的 keep 收完并复核，剩下的按垃圾出售。
"""
from __future__ import annotations

import argparse
import threading
import time
import traceback
from dataclasses import dataclass
from enum import Enum
from typing import Callable

import ddt_gongxun_redpacket_bot as bot


class State(str, Enum):
    INIT = "INIT"
    SCREEN = "SCREEN"
    CHECK_GRID = "CHECK_GRID"
    OPEN = "OPEN"
    WAIT_OPENING = "WAIT_OPENING"
    ANALYZE = "ANALYZE"
    CLICK_KEEP = "CLICK_KEEP"
    SELL = "SELL"
    BUY = "BUY"
    DONE = "DONE"
    STOPPED = "STOPPED"
    ABORT_UNKNOWN = "ABORT_UNKNOWN"
    ERROR = "ERROR"


STATE_ZH = {
    State.INIT: "初始化",
    State.SCREEN: "检测是否在开启功勋红包页面",
    State.CHECK_GRID: "检查奖励格(是否已满/有物品)",
    State.OPEN: "点击开启",
    State.WAIT_OPENING: "等待开启(是否正在开启/是否已满)",
    State.ANALYZE: "识别可留物与垃圾",
    State.CLICK_KEEP: "收取要留的物品",
    State.SELL: "出售垃圾物品",
    State.BUY: "自动购买",
    State.DONE: "完成",
    State.STOPPED: "已停止",
    State.ABORT_UNKNOWN: "有未识别物品→中止",
    State.ERROR: "错误",
}

TERMINAL = {State.DONE, State.STOPPED, State.ABORT_UNKNOWN, State.ERROR}

# 现有功勋 低于该值 → 本轮开启完就停止任务
MERIT_STOP_BELOW = 1000


@dataclass
class Transition:
    seq: int
    from_state: State
    to_state: State
    reason: str


class GongxunStateMachine:
    def __init__(self, hwnd: int, *, buy_count: int = 99, max_rounds: int = 0,
                 stop_event: threading.Event | None = None,
                 log: Callable[[str], None] | None = None,
                 sell_unknown: bool = False,
                 assume_empty_first: bool = False,
                 collect_ji: bool = True,
                 collect_qianghua: bool = True,
                 tpls=None):
        self.hwnd = hwnd
        self.buy_count = buy_count
        self.max_rounds = max_rounds
        self.stop_event = stop_event
        self._log = log or print
        self.sell_unknown = sell_unknown
        self.assume_empty_first = assume_empty_first
        self.collect_ji = collect_ji
        self.collect_qianghua = collect_qianghua
        self.tpls = tpls
        self.win = None
        self.state: State = State.INIT
        self.rounds_done = 0
        self.buy_attempts = 0
        self.sell_retry = 0
        self.pending: list = []       # [(r,c,bbox,name)]
        self.unknown_cells: list = []  # [(r,c)]
        self.shot = None
        self.count = None
        self.history: list[Transition] = []
        self._seq = 0
        self.last_error = ""

    # ------------------------------------------------------------------ #
    def _emit(self, msg: str):
        self._log(msg)

    def _goto(self, ns: State, reason: str = ""):
        old = self.state
        self.state = ns
        self._seq += 1
        self.history.append(Transition(self._seq, old, ns, reason))
        self._emit(f"[FSM] STATE {old.value} -> {ns.value} ({STATE_ZH.get(ns, ns.value)}) | {reason}")

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    # ------------------------------------------------------------------ #
    def step(self) -> State:
        if self.terminal:
            return self.state
        if self.stop_event is not None and self.stop_event.is_set() and self.state is not State.INIT:
            self._goto(State.STOPPED, "收到停止请求")
            return self.state
        try:
            getattr(self, f"_s_{self.state.value}")()
        except Exception:
            self.last_error = traceback.format_exc()
            self._goto(State.ERROR, self.last_error.splitlines()[-1] if self.last_error else "exception")
            self._emit(self.last_error)
        return self.state

    def run(self, max_steps: int = 100000) -> State:
        n = 0
        while not self.terminal and n < max_steps:
            self.step(); n += 1
        if not self.terminal:
            self._goto(State.ERROR, f"状态机步数超限 {max_steps}（当前 {self.state.value}）")
        self._emit(f"[FSM] 结束: {self.state.value} 轮次={self.rounds_done}")
        return self.state

    # --------------------------- handlers ---------------------------- #
    def _s_INIT(self):
        self.win = bot.background_prepare(self.hwnd)
        if self.tpls is None:
            self.tpls = bot.load_keep_templates()
        self._emit(f"[FSM] 绑定窗口 hwnd={self.hwnd} 尺寸={self.win.w}x{self.win.h} 模板数={len(self.tpls)}")
        self._goto(State.SCREEN, "初始化完成")

    def _s_SCREEN(self):
        """检测 1：是否在「开启功勋红包」页面。先激活游戏画面（后台恢复+点遮罩），
        检测不到就等待重试（给时间进入功勋红包页），最多 30 秒，避免直接退出。"""
        for attempt in range(30):
            self.win = bot.background_prepare(self.hwnd)
            try:
                self.shot = bot.grab(self.win)
            except Exception:
                time.sleep(1.0)
                continue
            # CEF 画面的「点击游戏画面 继续操作」是文字提示，专门用 OP 后台点击去掉
            if bot.has_overlay_text(self.shot):
                self._emit("[FSM] 检测到「点击游戏画面 继续操作」，用 OP 后台点击激活")
                try:
                    bot.click_center_op(self.hwnd)
                    time.sleep(0.6)
                    self.shot = bot.grab(self.win)
                except Exception:
                    pass
            kind, score = bot.screen_kind(self.shot)
            if attempt == 0 or kind == "GONGXUN":
                self._emit(f"[FSM] 检测画面: kind={kind} popup_score={round(score,3)}")
            if kind == "GONGXUN":
                self._goto(State.CHECK_GRID, "在功勋红包页面")
                return
            # 不在功勋红包页：自动导航（背包→道具→找一级功勋红包；没有则商城买）
            try:
                import nav
                self._emit("[FSM] 尝试自动导航到「开启功勋红包」页面…")
                if nav.nav_to_gongxun(self.win):
                    self.shot = bot.grab(self.win)
                    if bot.screen_kind(self.shot)[0] == "GONGXUN":
                        self._goto(State.CHECK_GRID, "导航成功，在功勋红包页面")
                        return
            except Exception as e:
                self._emit(f"[FSM] 自动导航出错: {repr(e)}")
            time.sleep(1.0)
        self._emit("[FSM] 30秒内未检测到「开启功勋红包」页面，停止")
        self._goto(State.ERROR, "不在「开启功勋红包」页面(等待30s后仍不在)")

    def _merit_stop_check(self) -> bool:
        """任务结束条件：要开启的 1级红包数量 == 0 且 现有功勋 < 1000 → DONE。"""
        try:
            merit = bot.read_merit(self.shot)
        except Exception:
            merit = None
        try:
            zero = bot.level1_count_is_zero(self.shot, self.win)
        except Exception:
            zero = None
        if merit is not None and merit < MERIT_STOP_BELOW and zero:
            self._emit(f"[FSM] 1级红包数量=0 且 现有功勋={merit} < {MERIT_STOP_BELOW} -> 任务结束")
            self._goto(State.DONE, f"红包=0 且 现功勋 {merit} < {MERIT_STOP_BELOW}")
            return True
        return False

    def _s_CHECK_GRID(self):
        if self.max_rounds and self.rounds_done >= self.max_rounds:
            self._goto(State.DONE, f"已完成 {self.rounds_done} 轮")
            return
        self.win = bot.background_prepare(self.hwnd)   # 识别画面前先后台唤醒+去遮罩
        self.shot = bot.grab(self.win)
        # 进去就是「快速购买」弹窗的话，直接走购买，不要再去选 tab/点开启
        if bot.quickbuy_page(self.shot):
            self._emit("[FSM] 当前在快速购买页面，直接进入购买流程")
            self._goto(State.BUY, "已在快速购买页")
            return
        occ, full = bot.grid_stats(self.win, self.shot)
        btn = bot.opening_button_state(self.shot, self.win)
        lv1 = bot.read_level1_count(self.shot, self.win)
        zero = bot.level1_count_is_zero(self.shot, self.win)
        self.count = bot.read_count_hint(self.shot)
        if self.assume_empty_first:
            self.count = 0
            self.assume_empty_first = False
        self._emit(f"[FSM] 1级红包数量={lv1} 数量0={zero} 奖励格占用 {occ}/{bot.GRID_COLS*bot.GRID_ROWS} 已满={full} 开启按钮={btn}")
        if zero is True:
            merit = bot.read_merit(self.shot)
            if merit is not None and merit < MERIT_STOP_BELOW:
                self._emit(f"[FSM] 1级红包数量=0 且 现有功勋={merit} < {MERIT_STOP_BELOW} -> 任务结束")
                self._goto(State.DONE, f"红包=0 且 现功勋 {merit} < {MERIT_STOP_BELOW}")
            else:
                self._goto(State.BUY, "1级红包数量为 0 -> 购买")
        elif lv1 is not None and lv1 <= 0:
            self._goto(State.BUY, "1级红包数量为 0 -> 购买")
        elif btn == "OPENING":
            self._goto(State.WAIT_OPENING, "开启按钮还是灰色=正在开启，等待结束再识别")
        elif occ > 0:
            self._goto(State.ANALYZE, "奖励格有物品 -> 识别收取/出售")
        else:
            self._goto(State.OPEN, "奖励格为空 -> 开启")

    def _s_OPEN(self):
        self.win = bot.background_prepare(self.hwnd)
        self.shot = bot.grab(self.win)
        if bot.quickbuy_page(self.shot):
            self._emit("[FSM] 当前在快速购买页面，直接进入购买流程")
            self._goto(State.BUY, "已在快速购买页")
            return
        lv1 = bot.read_level1_count(self.shot, self.win)
        zero = bot.level1_count_is_zero(self.shot, self.win)
        if zero is True:
            merit = bot.read_merit(self.shot)
            if merit is not None and merit < MERIT_STOP_BELOW:
                self._emit(f"[FSM] 1级红包数量=0 且 现有功勋={merit} < {MERIT_STOP_BELOW} -> 任务结束")
                self._goto(State.DONE, f"红包=0 且 现功勋 {merit} < {MERIT_STOP_BELOW}")
                return
            self._emit("[FSM] 1级红包数量为 0，直接购买")
            self._goto(State.BUY, "1级红包为0")
            return
        if lv1 is not None and lv1 <= 0:
            self._emit("[FSM] 1级红包数量为 0，直接购买")
            self._goto(State.BUY, "1级红包为0")
            return
        if not bot.continuous_checked(self.win, self.shot):
            self._emit("[FSM] 连续开启没有勾 -> 点勾")
            bot.click(self.win, bot.PT_CONTINUOUS_CHECK, 0.25)
        # 等「开启」按钮变成可点击（IDLE）再选级/校验，避免在游戏忙碌时反复 OCR 干等
        for _ in range(30):
            if bot.opening_button_state(self.shot, self.win) == "IDLE":
                break
            time.sleep(0.35)
            self.shot = bot.grab(self.win)
        self._emit("[FSM] 开启按钮已可点击，选择 1级功勋红包 tab")
        pt = bot._sc(self.win, bot.PT_LV1_TAB)
        ok = False
        for _ in range(3):
            bot.click_abs(self.win, pt[0], pt[1], 0.3)
            time.sleep(0.5)
            self.shot = bot.grab(self.win)
            # 点着点着可能已经进入/弹出快速购买界面，此时直接去买，不要卡在选级
            if bot.quickbuy_page(self.shot):
                self._emit("[FSM] 已进入快速购买界面，直接进入购买流程")
                self._goto(State.BUY, "快速购买页覆盖了功勋红包页")
                return
            if bot._selected_level_in_title(self.shot) == 1:
                ok = True
                break
        if not ok:
            # 最后再确认一次是不是被购买界面挡住了
            try:
                self.shot = bot.grab(self.win)
                if bot.quickbuy_page(self.shot):
                    self._emit("[FSM] 已进入快速购买界面（选级时被遮挡），转入购买")
                    self._goto(State.BUY, "快速购买页")
                    return
            except Exception:
                pass
            self._emit("[FSM] OCR 未确认选中 1级功勋红包，停止避免误开其他等级")
            self._goto(State.ERROR, "1级tab未确认选中")
            return
        self._emit("[FSM] 已选中 1级功勋红包，点击「开启」")
        bot.click(self.win, bot.PT_OPEN, 0.25)
        self._goto(State.WAIT_OPENING, "已点开启")

    def _s_WAIT_OPENING(self):
        """检测 2：用「开启」按钮颜色判断是否正在开启；开启结束后才识别。

        - 按钮灰色 = 正在开启（OPENING）
        - 按钮回到橙色 = 开启结束（IDLE）→ 再等两帧稳定后去识别
        - 格子持续为空 4s = 没红包 → 自动购买
        """
        t0 = time.time()
        empty_since = None
        idle_streak = 0
        self._emit("[FSM] 观察开启过程（开启按钮颜色=是否正在开启）...")
        while time.time() - t0 < 90.0:
            if self.stop_event is not None and self.stop_event.is_set():
                self._goto(State.STOPPED, "收到停止请求"); return
            time.sleep(0.35)
            try:
                cur = bot.grab(self.win)
            except Exception:
                self.win = bot.background_prepare(self.hwnd)
                cur = bot.grab(self.win)
            btn = bot.opening_button_state(cur, self.win)
            occ, full = bot.grid_stats(self.win, cur)

            if occ == 0:
                if empty_since is None:
                    empty_since = time.time()
                elif time.time() - empty_since >= 4.0:
                    self._emit("[FSM] 开启后格子持续为空 -> 判定没有1级红包，去自动购买")
                    self.shot = cur
                    self._goto(State.BUY, "格子持续为空 4s -> 购买")
                    return
            else:
                empty_since = None

            if btn == "IDLE":
                idle_streak += 1
            else:
                idle_streak = 0

            # 满格 或 按钮连续三拍都是 IDLE（开启已结束）→ 稳定后识别
            if full or idle_streak >= 3:
                self.shot = self._stable_shot()
                occ2, full2 = bot.grid_stats(self.win, self.shot)
                self._emit(f"[FSM] 开启结束: 占用 {occ2}/{bot.GRID_COLS*bot.GRID_ROWS} 已满={full2}")
                if occ2 > 0:
                    self._goto(State.ANALYZE, "开启结束，识别收取/出售")
                else:
                    self._goto(State.BUY, "开启后仍为空 -> 无红包，自动购买")
                return
        self._emit("[FSM] 开启观察超时 90s")
        self.shot = bot.grab(self.win)
        self._goto(State.ERROR, "开启观察超时")

    def _stable_shot(self):
        """连续开完后，再抓两帧确认占用数稳定，避免最后几个格子还没刷出来就截了。"""
        prev = bot.grab(self.win)
        prev_occ = bot.grid_stats(self.win, prev)[0]
        for _ in range(12):
            time.sleep(0.3)
            cur = bot.grab(self.win)
            occ = bot.grid_stats(self.win, cur)[0]
            if occ == prev_occ and bot._shot_diff(prev, cur) < 0.8:
                return cur
            prev, prev_occ = cur, occ
        return prev

    def _s_ANALYZE(self):
        """识别：只领取图样确认的可留物（分数≥0.65 且领先≥0.10），其余全部按垃圾出售，不中断。"""
        self.win = bot.background_prepare(self.hwnd)
        self.shot = bot.grab(self.win)
        pending, junk = [], []
        for r, c, b in bot.cell_boxes(self.win):
            cell = self.shot.crop(b)
            if bot.cell_is_empty(cell):
                continue
            nm = bot.match_keep(cell, self.tpls)   # 只认确认的
            if nm:
                # 按 GUI 可选项过滤：极武器 / 强化石
                is_ji = nm.startswith("keep_ji_")
                is_qianghua = (nm == "keep_qianghuashi4")
                if (is_ji and not self.collect_ji) or (is_qianghua and not self.collect_qianghua):
                    junk.append((r, c))
                else:
                    pending.append((r, c, b, nm))
            else:
                junk.append((r, c))

        self.pending = pending
        self.unknown_cells = junk
        self._emit(f"[FSM] 识别: 确认可留 {len(pending)} 个, 垃圾 {len(junk)} {junk}")

        if pending:
            self.buy_attempts = 0
            self._emit(f"[FSM] 将收取: {[p[3] for p in pending]}")
            self._goto(State.CLICK_KEEP, f"待收 {len(pending)} 个")
        elif junk:
            self._emit("[FSM] 没有确认的可留物，剩余按垃圾出售")
            self._goto(State.SELL, "全是垃圾")
        else:
            self._goto(State.SCREEN, "奖励格为空")

    def _s_CLICK_KEEP(self):
        """检测 3：收取要留的物品，并复核该格已清空。"""
        if not self.pending:
            self._goto(State.SELL, "可留物已收完")
            return
        self.win = bot.background_prepare(self.hwnd)   # 去掉可能再次出现的「点击继续」遮罩
        r, c, b, nm = self.pending[0]
        cx, cy = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
        self._emit(f"[FSM] 收取 {nm} cell({r},{c})")
        for attempt in range(1, 4):
            bot.click_abs(self.win, cx, cy, 0.35)
            time.sleep(0.4)
            shot = bot.grab(self.win)
            if bot.cell_is_empty(shot.crop(b)):
                self.pending.pop(0)
                self._emit(f"[FSM] 已收取 {nm} (第{attempt}次点击生效)")
                break
        else:
            self._goto(State.ABORT_UNKNOWN, f"保留物 {nm} 点击 {attempt} 次后格子仍未清空，停止避免误卖")
            return
        if self.pending:
            self.state = State.CLICK_KEEP
        else:
            self._goto(State.SELL, "可留物全部收完")

    def _s_SELL(self):
        self.win = bot.background_prepare(self.hwnd)
        self._emit("[FSM] 点「全部出售」出售剩余垃圾物品")
        bot.click(self.win, bot.PT_SELL_ALL, 0.3)
        time.sleep(0.3)
        bot.press_enter(0.3, self.win.hwnd)
        time.sleep(0.8)
        # 卖出后复查：可能截图太快，后几个格子没截到 -> 还有物品就重新识别收取
        self.shot = bot.grab(self.win)
        occ, _full = bot.grid_stats(self.win, self.shot)
        if occ > 0:
            self.sell_retry += 1
            self._emit(f"[FSM] 卖出后复查仍有 {occ} 格有物品 -> 重新识别收取（第{self.sell_retry}次）")
            if self.sell_retry > 3:
                self._goto(State.ERROR, "卖出后反复出现未收取物品，停止避免误卖")
                return
            self._goto(State.ANALYZE, "复查发现未收取物品")
            return
        self.sell_retry = 0
        self.rounds_done += 1
        # 本轮开启完 → 读现有功勋：< 1000 就结束任务
        if self._merit_stop_check():
            return
        self._goto(State.SCREEN, f"第 {self.rounds_done} 轮完成")

    def _s_BUY(self):
        if self.buy_attempts >= 3:
            self._goto(State.ERROR, f"连续 {self.buy_attempts} 次自动购买仍未成功")
            return
        self.buy_attempts += 1
        self.win = bot.background_prepare(self.hwnd)
        self._emit(f"[FSM] 自动购买 5级红包 x{self.buy_count} (第{self.buy_attempts}次)")
        bot.do_buy(self.win, self.buy_count)
        self._goto(State.SCREEN, "已发起购买，回画面重新检测")

    # terminal noop
    def _s_DONE(self): pass
    def _s_STOPPED(self): pass
    def _s_ABORT_UNKNOWN(self): pass
    def _s_ERROR(self): pass


# ---------------------------------------------------------------------- #
def _main() -> int:
    ap = argparse.ArgumentParser(description="5级功勋红包 有限状态机 CLI")
    ap.add_argument("--hwnd", type=int, default=0, help="绑定的 Flash 子窗口 hwnd")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--buy-count", type=int, default=99)
    ap.add_argument("--sell-unknown", action="store_true", default=False, help="出售未识别垃圾(默认关=保守，绝不卖未识别物品)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list-targets", action="store_true")
    args = ap.parse_args()

    if args.list_targets:
        for t in bot.enum_game_targets():
            print(t)
        return 0

    if args.dry_run:
        if not args.hwnd:
            ts = bot.enum_game_targets(); args.hwnd = ts[0]["flash_hwnd"] if ts else 0
        w = bot.win_info_of(args.hwnd); im = bot.grab(w)
        bot.OUT_DIR.mkdir(parents=True, exist_ok=True)
        im.save(bot.OUT_DIR / "fsm_dryrun.png")
        kind, score = bot.screen_kind(im)
        occ, full = bot.grid_stats(w, im)
        print("saved fsm_dryrun.png", im.size)
        print("screen_kind:", kind, "popup_score:", round(score, 3))
        print("grid:", occ, "/", bot.GRID_COLS * bot.GRID_ROWS, "full:", full, "count:", bot.read_count_hint(im))
        tpls = bot.load_keep_templates()
        for r, c, b in bot.cell_boxes(w):
            cell = im.crop(b)
            print(r, c, "EMPTY" if bot.cell_is_empty(cell) else f"KEEP={bot.match_keep(cell,tpls)}")
        return 0

    if not args.hwnd:
        ts = bot.enum_game_targets()
        if not ts:
            print("no game target; use --list-targets"); return 1
        args.hwnd = ts[0]["flash_hwnd"]

    sm = GongxunStateMachine(args.hwnd, buy_count=args.buy_count, max_rounds=args.rounds,
                             stop_event=threading.Event(), sell_unknown=args.sell_unknown)
    sm.run()
    print("final:", sm.state.value, "rounds:", sm.rounds_done)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
