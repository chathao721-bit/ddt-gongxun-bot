#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""5级功勋红包自动脚本 —— 带前端界面 + 日志输出台（Tkinter）

运行:
    python ddt_gongxun_redpacket_gui.py

界面:
  · 顶部设置：窗口标题包含 / 购买数量(默认99) / 最多轮数(0=不限)
  · 按钮：开始、停止、截图自检(dry-run)、清空日志、保存日志
  · 状态栏：状态 / 窗口 / 轮次
  · 日志输出台：滚动显示实时日志，带时间戳
后台用 ddt_gongxun_redpacket_bot.py 的抓屏/点击/模板识别函数，在独立线程里跑，不卡界面。
"""
from __future__ import annotations

import contextlib
import io
import queue
import threading
import time
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog

from PIL import ImageTk

import ddt_gongxun_redpacket_bot as bot
import ddt_gongxun_state_machine as fsm

HERE = Path(__file__).resolve().parent


class QueueWriter(io.TextIOBase):
    """把 bot 里的 print(...) 变成日志队列条目。"""
    def __init__(self, q: queue.Queue):
        self.q = q
        self.buf = ""

    def write(self, s: str) -> int:
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.q.put(("LOG", line.rstrip()))
        return len(s)

    def flush(self):
        if self.buf.strip():
            self.q.put(("LOG", self.buf.strip())); self.buf = ""


class GongxunBotGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.done_rounds = 0
        self.bound_hwnd: int | None = None
        self.targets: list[dict] = []
        self.log_path = bot.OUT_DIR / "bot_log.txt"
        bot.OUT_DIR.mkdir(parents=True, exist_ok=True)
        self.tpls = bot.load_keep_templates()

        root.title("弹弹堂 · 5级功勋红包自动脚本")
        root.geometry("1020x900")
        root.minsize(920, 720)
        try:
            root.tk.call("tk", "scaling", 1.25)
        except Exception:
            pass

        self._build_ui()
        self.root.after(100, self._poll)
        self.root.after(2000, self._preview_tick)
        self._log("欢迎使用 5级功勋红包自动脚本。先「刷新窗口列表」→选 1000x600 子窗口→「绑定所选窗口」→「开始」。"
                  "后台会自动保持游戏窗口激活（不抢前台焦点）。", "INFO")
        self._refresh_targets(silent=True)

    # ---------------- UI ----------------
    def _build_ui(self):
        head = tk.Frame(self.root, bg="#1e3a5f")
        head.pack(fill="x")
        tk.Label(head, text="🎁  弹弹堂 · 5级功勋红包 自动脚本",
                 bg="#1e3a5f", fg="white", font=("Microsoft YaHei", 18, "bold"),
                 pady=10).pack(side="left", padx=16)
        tk.Label(head, text="只留：强化石4级 + 极·黑白家电 / 极·畅通利器 / 极·医用工具箱 / 极·司马砸缸 / 极·牛顿水果篮",
                 bg="#1e3a5f", fg="#c9d8e8", font=("Microsoft YaHei", 9)).pack(side="right", padx=12)

        # ---- 窗口绑定区（列出浏览器子窗口，让用户选真正的游戏画面） ----
        wf = tk.LabelFrame(self.root, text=" 窗口绑定（列出浏览器子窗口：优先选 1000x600 的游戏画面） ",
                           padx=10, pady=6, font=("Microsoft YaHei", 10, "bold"))
        wf.pack(fill="x", padx=12, pady=(8, 4))
        wrow = tk.Frame(wf); wrow.pack(fill="x")
        self.window_choice = tk.StringVar()
        self.window_combo = ttk.Combobox(wrow, textvariable=self.window_choice, state="readonly", width=76)
        self.window_combo.pack(side="left", padx=(0, 8))
        self.window_combo.bind("<<ComboboxSelected>>", self._on_combo_select)
        tk.Button(wrow, text="刷新窗口列表", command=self._refresh_targets, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        tk.Button(wrow, text="绑定所选窗口", command=self._bind_selected, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        self.bound_var = tk.StringVar(value="已绑定: 未绑定（刷新列表 → 选 1000x600 子窗口 → 绑定，后台自动保持激活）")
        tk.Label(wf, textvariable=self.bound_var, font=("Microsoft YaHei", 9), anchor="w").pack(fill="x", pady=(4, 0))

        # ---- 实时画面 ----
        prow = tk.Frame(wf); prow.pack(fill="x", pady=(6, 0))
        self.preview_img_tk = None
        self.preview_label = tk.Label(prow, bg="#0d0d0d", fg="#888", text="实时画面：\n（选中/绑定后显示）",
                                      justify="left", anchor="nw", font=("Microsoft YaHei", 9))
        self.preview_label.pack(side="left")
        self.preview_info = tk.StringVar(value="")
        tk.Label(prow, textvariable=self.preview_info, fg="#c9d8e8", font=("Microsoft YaHei", 9),
                 justify="left", anchor="nw", wraplength=260).pack(side="left", padx=(10, 0), fill="y")

        # ---- 设置区 ----
        setf = tk.LabelFrame(self.root, text=" 设置 ", padx=10, pady=8, font=("Microsoft YaHei", 10, "bold"))
        setf.pack(fill="x", padx=12, pady=(10, 4))
        row = tk.Frame(setf); row.pack(fill="x")

        tk.Label(row, text="购买数量:", font=("Microsoft YaHei", 9)).grid(row=0, column=0, sticky="w")
        self.buy_var = tk.StringVar(value="99")
        tk.Spinbox(row, from_=1, to=9999, textvariable=self.buy_var, width=6).grid(row=0, column=1, padx=(4, 16))

        tk.Label(row, text="最多轮数 (0=不限):", font=("Microsoft YaHei", 9)).grid(row=0, column=2, sticky="w")
        self.rounds_var = tk.StringVar(value="0")
        tk.Spinbox(row, from_=0, to=99999, textvariable=self.rounds_var, width=6).grid(row=0, column=3, padx=(4, 16))

        self.assume_var = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="跳过OCR，直接按数量=0处理(--assume-empty)",
                       variable=self.assume_var, font=("Microsoft YaHei", 9)).grid(row=0, column=4, sticky="w")

        row2 = tk.Frame(setf); row2.pack(fill="x", pady=(4, 0))
        self.sell_unknown_var = tk.BooleanVar(value=True)
        tk.Checkbutton(row2, text="自动出售垃圾（未确认可留的按垃圾卖）",
                       variable=self.sell_unknown_var, font=("Microsoft YaHei", 9)).pack(side="left", padx=(0, 10))
        self.collect_ji_var = tk.BooleanVar(value=True)
        tk.Checkbutton(row2, text="收取极武器",
                       variable=self.collect_ji_var, font=("Microsoft YaHei", 9)).pack(side="left", padx=(0, 10))
        self.collect_qianghua_var = tk.BooleanVar(value=True)
        tk.Checkbutton(row2, text="收取强化石",
                       variable=self.collect_qianghua_var, font=("Microsoft YaHei", 9)).pack(side="left")

        # ---- 控制按钮 ----
        ctrl = tk.Frame(self.root); ctrl.pack(fill="x", padx=12, pady=4)
        self.start_btn = tk.Button(ctrl, text="▶ 开始", command=self._start,
                                   bg="#1f7a4d", fg="white", font=("Microsoft YaHei", 11, "bold"), width=12)
        self.start_btn.pack(side="left")
        self.stop_btn = tk.Button(ctrl, text="■ 停止", command=self._stop, state="disabled",
                                  bg="#9b2c2c", fg="white", font=("Microsoft YaHei", 11, "bold"), width=12)
        self.stop_btn.pack(side="left", padx=8)
        tk.Button(ctrl, text="🔍 截图自检 (dry-run)", command=self._dry_run,
                  font=("Microsoft YaHei", 10)).pack(side="left", padx=8)
        tk.Button(ctrl, text="清空日志", command=self._clear_log, font=("Microsoft YaHei", 10)).pack(side="left", padx=8)
        tk.Button(ctrl, text="保存日志", command=self._save_log, font=("Microsoft YaHei", 10)).pack(side="left", padx=8)

        # ---- 状态栏 ----
        st = tk.LabelFrame(self.root, text=" 状态 ", padx=8, pady=4, font=("Microsoft YaHei", 9))
        st.pack(fill="x", padx=12, pady=4)
        self.state_var = tk.StringVar(value="状态: 待机")
        self.win_var = tk.StringVar(value="窗口: 未检测")
        self.round_var = tk.StringVar(value="轮次: 0")
        tk.Label(st, textvariable=self.state_var, font=("Microsoft YaHei", 10, "bold"), width=24, anchor="w").pack(side="left")
        tk.Label(st, textvariable=self.win_var, font=("Microsoft YaHei", 9), width=40, anchor="w").pack(side="left")
        tk.Label(st, textvariable=self.round_var, font=("Microsoft YaHei", 9), width=16, anchor="w").pack(side="left")

        # ---- 日志输出台 ----
        lf = tk.LabelFrame(self.root, text=" 日志输出台 ", padx=4, pady=4, font=("Microsoft YaHei", 10, "bold"))
        lf.pack(fill="both", expand=True, padx=12, pady=(4, 10))
        self.log_text = scrolledtext.ScrolledText(lf, state="disabled", wrap="word",
                                                  bg="#101418", fg="#d8e0e8",
                                                  font=("Consolas", 10), height=22)
        self.log_text.pack(fill="both", expand=True)
        for tag, col in [("INFO", "#d8e0e8"), ("OK", "#8be28b"), ("WARN", "#ffd479"), ("ERROR", "#ff7777")]:
            self.log_text.tag_configure(tag, foreground=col)

    # ---------------- 日志 ----------------
    def _log(self, text: str, level: str = "INFO"):
        """主线程里调用：写日志台 + 追加到 bot_log.txt（便于事后查异常）。"""
        stamp = time.strftime("%H:%M:%S")
        if not text.endswith("\n"):
            text += "\n"
        line = f"[{stamp}] {text}"
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line, level)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass

    def _poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "LOG":
                    lvl = "ERROR" if ("ERROR" in val or "Traceback" in val) else ("OK" if "KEEP" in val else "INFO")
                    self._log(val, lvl)
                elif kind == "STATE":
                    self.state_var.set("状态: " + val)
                elif kind == "WIN":
                    self.win_var.set("窗口: " + val)
                elif kind == "DONE":
                    self.start_btn.configure(state="normal"); self.stop_btn.configure(state="disabled")
                    self.state_var.set("状态: 已停止")
                    self._log("=== 运行结束 ===", "OK")
                elif kind == "ROUND":
                    self.round_var.set("轮次: " + str(val))
                elif kind == "FSMSTATE":
                    self.state_var.set("状态: 运行中 · " + str(val))
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _clear_log(self):
        self.log_text.configure(state="normal"); self.log_text.delete("1.0", "end"); self.log_text.configure(state="disabled")

    def _save_log(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text", "*.txt")],
                                          initialfile="gongxun_bot_log.txt")
        if p:
            Path(p).write_text(self.log_text.get("1.0", "end"), encoding="utf-8")
            self._log(f"日志已保存: {p}", "OK")

    # ---------------- 窗口绑定 / 唤醒 ----------------
    def _refresh_targets(self, silent: bool = False):
        """把每个弹弹堂窗口的子窗口列出来（Flash/IE 渲染层优先），供用户选真正的游戏画面。"""
        self.targets = bot.enum_bind_targets()
        vals = []
        for t in self.targets:
            kind = "子窗口" if t["kind"] == "CHILD" else "顶层"
            cls = t["cls"]
            vals.append(f'{t["top_title"][:24]} | {kind} {cls} | hwnd={t["hwnd"]} | {t["w"]}x{t["h"]}')
        self.window_combo["values"] = vals
        if vals:
            self.window_combo.current(0)
            self._update_preview(self.targets[0]["hwnd"])
            if not silent:
                self._log(f"找到 {len(vals)} 个候选画面（子窗口优先），请选 1000x600 的那条", "OK")
            if not any(t["kind"] == "CHILD" for t in self.targets):
                self._log("⚠ 只找到「糖果游戏浏览器」壳窗口，没有游戏子窗口：请先进入游戏并打开「开启功勋红包」页面，再刷新列表。", "WARN")
        else:
            self.window_choice.set("")
            if not silent:
                self._log("没找到弹弹堂窗口，请确认游戏已打开", "WARN")

    def _bind_selected(self):
        i = self.window_combo.current()
        if i < 0 or i >= len(self.targets):
            self._log("请先「刷新窗口列表」并在下拉框选中一个窗口", "WARN"); return
        t = self.targets[i]
        self.bound_hwnd = t["hwnd"]
        kind = "子窗口" if t["kind"] == "CHILD" else "顶层"
        self.bound_var.set(f'已绑定: {t["top_title"][:24]} | {kind} {t["cls"]} hwnd={t["hwnd"]} | {t["w"]}x{t["h"]}')
        self._log(f'已绑定: 顶层={t["top_title"]} | {kind} {t["cls"]} hwnd={t["hwnd"]} {t["w"]}x{t["h"]}', "OK")
        self._update_preview(self.bound_hwnd)

    # ---------------- 实时画面预览 ----------------
    def _on_combo_select(self, _event=None):
        i = self.window_combo.current()
        if 0 <= i < len(self.targets):
            self._update_preview(self.targets[i]["hwnd"])

    def _update_preview(self, hwnd: int | None = None):
        """抓取所选/已绑定窗口的画面，圈出识别结果后缩小显示（PrintWindow 按句柄取图）。"""
        if hwnd is None:
            hwnd = self.bound_hwnd
        if not hwnd:
            self.preview_label.configure(image="", text="实时画面：\n（选中/绑定后显示）")
            self.preview_info.set("")
            return
        try:
            win = bot.win_info_of(hwnd)
            im = bot.grab(win)
            im, keep_n, unk_n = bot.annotate_detected(im, win, self.tpls)
            im.thumbnail((560, 320))
            self.preview_img_tk = ImageTk.PhotoImage(im)
            self.preview_label.configure(image=self.preview_img_tk, text="")
            self.preview_info.set(f"hwnd={hwnd}  大小={win.w}x{win.h}\n绿框可留 {keep_n} · 红框未识别 {unk_n}")
        except Exception as e:
            self.preview_label.configure(image="", text="取不到画面\n" + str(e)[:80])
            self.preview_info.set(f"hwnd={hwnd}  取图失败")

    def _preview_tick(self):
        if self.bound_hwnd:
            self._update_preview(self.bound_hwnd)
        self.root.after(3000, self._preview_tick)

    # ---------------- 动作 ----------------
    def _list_windows(self):
        self._log("—— 当前窗口列表 ——")
        for w in bot.enum_windows():
            if "弹弹堂" in w.title:
                self._log(f"  hwnd={w.hwnd}  {w.title}  ({w.left},{w.top},{w.right},{w.bottom}) {w.w}x{w.h}")
        self._refresh_targets()

    def _dry_run(self):
        try:
            if not self.bound_hwnd:
                self._log("截图前先绑定窗口：刷新窗口列表→选窗口→绑定所选窗口", "WARN")
                return
            win = bot.win_info_of(self.bound_hwnd)
            shot = bot.grab(win)
            shot.save(bot.OUT_DIR / "bot_dryrun.png")
            bot.annotate(shot, win).save(bot.OUT_DIR / "bot_dryrun_annotated.png")
            rec, keep_n, unk_n = bot.annotate_detected(shot, win, self.tpls)
            rec.save(bot.OUT_DIR / "bot_dryrun_recognized.png")
            self._log(f"截图自检: {win.title or ('hwnd='+str(win.hwnd))} {win.w}x{win.h} -> bot_dryrun_annotated.png / bot_dryrun_recognized.png", "OK")
            kind, score = bot.screen_kind(shot)
            occ, full = bot.grid_stats(win, shot)
            self._log(f"  画面检测: {kind} (popup_score={round(score,3)}) | 奖励格 {occ}/{bot.GRID_COLS*bot.GRID_ROWS} 已满={full}", "OK")
            n = bot.read_count_hint(shot)
            self._log(f"  read_count_hint={n}; keep模板={len(self.tpls)}个; 绿框可留={keep_n} 红框未识别={unk_n}")
            for r, c, b in bot.cell_boxes(win):
                cell = shot.crop(b)
                if not bot.cell_is_empty(cell):
                    self._log(f"  cell({r},{c}) -> {bot.match_keep(cell, self.tpls)}")
        except BaseException as e:
            self._log("截图自检失败: " + repr(e), "ERROR")

    def _start(self):
        if self.worker and self.worker.is_alive():
            return
        if not self.bound_hwnd:
            messagebox.showerror("未绑定窗口", "请先：刷新窗口列表 → 选中 1000x600 子窗口 → 绑定所选窗口")
            return
        try:
            buy = int(self.buy_var.get()); rounds = int(self.rounds_var.get())
        except ValueError:
            messagebox.showerror("参数错误", "购买数量 / 最多轮数 必须是数字")
            return
        if buy < 1:
            messagebox.showerror("参数错误", "购买数量必须 >= 1")
            return
        self.stop_event.clear(); self.done_rounds = 0
        self.start_btn.configure(state="disabled"); self.stop_btn.configure(state="normal")
        self.state_var.set("状态: 运行中")
        self.worker = threading.Thread(target=self._worker,
                                       args=(buy, rounds, bool(self.assume_var.get()),
                                             bool(self.sell_unknown_var.get()), self.bound_hwnd,
                                             bool(self.collect_ji_var.get()),
                                             bool(self.collect_qianghua_var.get())), daemon=True)
        self.worker.start()

    def _stop(self):
        self.stop_event.set()
        self.state_var.set("状态: 停止中… (当前步骤结束后停)")
        self._log("已发送停止请求…", "WARN")

    def _worker(self, buy: int, rounds: int, assume_once: bool = False,
                sell_unknown: bool = True, bound_hwnd=None,
                collect_ji: bool = True, collect_qianghua: bool = True):
        writer = QueueWriter(self.q)
        try:
            with contextlib.redirect_stdout(writer):
                if not bound_hwnd:
                    print("未绑定窗口，退出"); return
                self.q.put(("WIN", f"已绑定 hwnd={bound_hwnd}"))
                print(f"状态机启动: hwnd={bound_hwnd}  buy_count={buy}  max_rounds={rounds}  sell_unknown={sell_unknown} collect_ji={collect_ji} collect_qianghua={collect_qianghua}")
                sm = fsm.GongxunStateMachine(
                    bound_hwnd, buy_count=buy, max_rounds=rounds,
                    stop_event=self.stop_event,
                    log=lambda msg: self.q.put(("LOG", msg)),
                    assume_empty_first=assume_once,
                    sell_unknown=sell_unknown,
                    collect_ji=collect_ji,
                    collect_qianghua=collect_qianghua,
                )
                while not sm.terminal:
                    sm.step()
                    self.q.put(("ROUND", sm.rounds_done))
                    self.q.put(("FSMSTATE", f"{sm.state.value}({fsm.STATE_ZH.get(sm.state, sm.state.value)})"))
                print(f"状态机结束: {sm.state.value} 轮次={sm.rounds_done}")
                if sm.state == fsm.State.ABORT_UNKNOWN:
                    print("!! 保守中止：奖励格有未识别物品，没有点「全部出售」。请修正模板后再试。")
        except BaseException:
            self.q.put(("LOG", traceback.format_exc()))
        finally:
            self.q.put(("DONE", None))


def main():
    root = tk.Tk()
    app = GongxunBotGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
