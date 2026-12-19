# -*- coding: utf-8 -*-
"""弹弹堂 1级功勋红包 自动脚本 —— 多开 GUI。

每个「实例」= 一个绑定的游戏窗口 + 一条独立的状态机线程，互不影响，可同时开多个号。
日志台共享，每条日志带 [实例N] 前缀。
"""
from __future__ import annotations

import contextlib
import io
import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog

from PIL import ImageTk

import ddt_gongxun_redpacket_bot as bot
import ddt_gongxun_state_machine as fsm


@dataclass
class Instance:
    idx: int
    hwnd: int = 0
    title: str = ""
    stop_event: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    state: str = "待机"


class QueueWriter(io.TextIOBase):
    def __init__(self, q, prefix=""):
        self.q = q
        self.prefix = prefix

    def write(self, s):
        if s and s.strip():
            for line in s.splitlines():
                self.q.put(("LOG", self.prefix + line))
        return len(s)

    def flush(self):
        pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.targets: list[dict] = []
        self.instances: list[Instance] = []
        self._next_idx = 1
        self.log_path = bot.OUT_DIR / "bot_log.txt"
        bot.OUT_DIR.mkdir(parents=True, exist_ok=True)
        self.tpls = bot.load_keep_templates()

        root.title("弹弹堂 · 1级功勋红包 多开脚本")
        root.geometry("1100x860")
        root.minsize(960, 680)
        try:
            root.tk.call("tk", "scaling", 1.2)
        except Exception:
            pass

        self._build_ui()
        self.root.after(100, self._poll)
        self.root.after(2500, self._preview_tick)
        self.root.after(5000, self._auto_bind_tick)
        self._log("多开脚本启动。点「全部开始」即自动绑定所有游戏画面并运行；新开的号也会自动加入。")
        self._refresh_targets(silent=True)

    # ---------------- UI ----------------
    def _build_ui(self):
        head = tk.Frame(self.root, bg="#1e3a5f")
        head.pack(fill="x")
        tk.Label(head, text="🎁  弹弹堂 · 1级功勋红包 多开脚本", bg="#1e3a5f", fg="white",
                 font=("Microsoft YaHei", 18, "bold"), pady=10).pack(side="left", padx=16)
        tk.Label(head, text="每实例=独立窗口+独立线程；只开/买 1级功勋红包", bg="#1e3a5f",
                 fg="#c9d8e8", font=("Microsoft YaHei", 9)).pack(side="right", padx=12)

        # 设置区
        setf = tk.LabelFrame(self.root, text=" 全局设置（所有实例共用） ", padx=10, pady=8,
                             font=("Microsoft YaHei", 10, "bold"))
        setf.pack(fill="x", padx=12, pady=(8, 4))
        r1 = tk.Frame(setf); r1.pack(fill="x")
        tk.Label(r1, text="购买数量:", font=("Microsoft YaHei", 9)).pack(side="left")
        self.buy_var = tk.StringVar(value="99")
        tk.Spinbox(r1, from_=1, to=9999, textvariable=self.buy_var, width=6).pack(side="left", padx=(4, 14))
        tk.Label(r1, text="每实例最多轮数(0=不限):", font=("Microsoft YaHei", 9)).pack(side="left")
        self.rounds_var = tk.StringVar(value="0")
        tk.Spinbox(r1, from_=0, to=99999, textvariable=self.rounds_var, width=6).pack(side="left", padx=(4, 14))
        self.assume_var = tk.BooleanVar(value=False)
        tk.Checkbutton(r1, text="跳过数量OCR(--assume-empty)", variable=self.assume_var,
                       font=("Microsoft YaHei", 9)).pack(side="left", padx=(0, 14))
        self.sell_unknown_var = tk.BooleanVar(value=True)
        tk.Checkbutton(r1, text="自动出售垃圾", variable=self.sell_unknown_var,
                       font=("Microsoft YaHei", 9)).pack(side="left", padx=(0, 14))
        self.collect_ji_var = tk.BooleanVar(value=True)
        tk.Checkbutton(r1, text="收取极武器", variable=self.collect_ji_var,
                       font=("Microsoft YaHei", 9)).pack(side="left", padx=(0, 14))
        self.collect_qianghua_var = tk.BooleanVar(value=True)
        tk.Checkbutton(r1, text="收取强化石", variable=self.collect_qianghua_var,
                       font=("Microsoft YaHei", 9)).pack(side="left")

        # 中区：候选窗口 + 实例列表
        mid = tk.Frame(self.root); mid.pack(fill="both", expand=True, padx=12, pady=4)
        left = tk.LabelFrame(mid, text=" 候选窗口（Flash 子窗口 1000x600） ", padx=6, pady=6,
                             font=("Microsoft YaHei", 10, "bold"))
        left.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.target_list = tk.Listbox(left, font=("Microsoft YaHei", 9), height=14, exportselection=False)
        self.target_list.pack(fill="both", expand=True)
        lbtns = tk.Frame(left); lbtns.pack(fill="x", pady=(4, 0))
        tk.Button(lbtns, text="刷新窗口列表", command=self._refresh_targets, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        tk.Button(lbtns, text="添加为实例", command=self._add_instance, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)

        right = tk.LabelFrame(mid, text=" 运行实例 ", padx=6, pady=6,
                              font=("Microsoft YaHei", 10, "bold"))
        right.pack(side="right", fill="both", expand=True, padx=(6, 0))
        self.inst_list = tk.Listbox(right, font=("Microsoft YaHei", 9), height=14, exportselection=False)
        self.inst_list.pack(fill="both", expand=True)
        rbtns = tk.Frame(right); rbtns.pack(fill="x", pady=(4, 0))
        tk.Button(rbtns, text="▶ 全部开始", command=self._start_all, bg="#1f7a4d", fg="white",
                  font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        tk.Button(rbtns, text="■ 全部停止", command=self._stop_all, bg="#9b2c2c", fg="white",
                  font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        tk.Button(rbtns, text="删除选中", command=self._remove_selected, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        tk.Button(rbtns, text="截图自检(选中)", command=self._dry_run_selected, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)
        tk.Button(rbtns, text="✛ 十字获取窗口", command=self._start_crosshair, font=("Microsoft YaHei", 9)).pack(side="left", padx=3)

        # 选中实例的实时画面
        prev = tk.LabelFrame(right, text=" 选中实例实时画面 ", padx=4, pady=4,
                             font=("Microsoft YaHei", 9, "bold"))
        prev.pack(fill="both", expand=True, pady=(6, 0))
        self.preview_img_tk = None
        self.preview_label = tk.Label(prev, bg="#0d0d0d", fg="#888", text="（选中右侧实例后显示画面）",
                                      font=("Microsoft YaHei", 9), anchor="nw")
        self.preview_label.pack(fill="both", expand=True)
        self.preview_info = tk.StringVar(value="")
        tk.Label(prev, textvariable=self.preview_info, fg="#c9d8e8", font=("Microsoft YaHei", 9),
                 anchor="w").pack(fill="x")

        # 日志台
        lf = tk.LabelFrame(self.root, text=" 日志输出台 ", padx=4, pady=4, font=("Microsoft YaHei", 10, "bold"))
        lf.pack(fill="both", expand=False, padx=12, pady=(4, 10))
        self.log_text = scrolledtext.ScrolledText(lf, state="disabled", wrap="word", bg="#101418", fg="#d8e0e8",
                                                  font=("Consolas", 10), height=16)
        self.log_text.pack(fill="both", expand=True)
        for tag, col in [("INFO", "#d8e0e8"), ("OK", "#8be28b"), ("WARN", "#ffd479"), ("ERROR", "#ff7777")]:
            self.log_text.tag_configure(tag, foreground=col)

    # ---------------- 日志 ----------------
    def _log(self, text: str, level: str = "INFO"):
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
                    self._log(val)
                elif kind == "ROUND":
                    pass
                elif kind == "DONE":
                    pass
                elif kind == "INST_STATE":
                    idx, state = val
                    for it in self.instances:
                        if it.idx == idx:
                            it.state = state
                            break
                    self._render_instances()
        except queue.Empty:
            pass
        self.root.after(120, self._poll)

    # ---------------- 窗口候选 ----------------
    def _refresh_targets(self, silent=False):
        self.targets = bot.enum_bind_targets()
        self.target_list.delete(0, "end")
        for t in self.targets:
            kind = "子窗口" if t["kind"] == "CHILD" else "顶层"
            self.target_list.insert("end", f'{t["top_title"][:22]} | {kind} {t["cls"]} | hwnd={t["hwnd"]} | {t["w"]}x{t["h"]}')
        if not silent:
            self._log(f"找到 {len(self.targets)} 个候选画面（子窗口优先）", "OK")

    # ---------------- 实例 ----------------
    def _add_instance(self):
        sel = self.target_list.curselection()
        if not sel:
            messagebox.showinfo("提示", "先在左侧候选窗口里选中一条")
            return
        t = self.targets[sel[0]]
        it = Instance(idx=self._next_idx, hwnd=t["hwnd"], title=t["top_title"])
        self._next_idx += 1
        self.instances.append(it)
        self._render_instances()
        self._log(f"已添加实例#{it.idx}: {t['top_title'][:30]} | hwnd={t['hwnd']} {t['w']}x{t['h']}", "OK")

    def _remove_selected(self):
        sel = self.inst_list.curselection()
        if not sel:
            return
        it = self.instances[sel[0]]
        if it.thread and it.thread.is_alive():
            it.stop_event.set()
        self.instances.remove(it)
        self._render_instances()
        self._log(f"已删除实例#{it.idx}", "WARN")

    def _selected_instance(self):
        sel = self.inst_list.curselection()
        if sel and 0 <= sel[0] < len(self.instances):
            return self.instances[sel[0]]
        return None

    def _render_instances(self):
        self.inst_list.delete(0, "end")
        for it in self.instances:
            running = it.thread is not None and it.thread.is_alive()
            st = "运行中" if running else it.state
            self.inst_list.insert("end", f"实例#{it.idx}: hwnd={it.hwnd} | {it.title[:16]} | {st}")

    def _start_all(self):
        try:
            buy = int(self.buy_var.get()); rounds = int(self.rounds_var.get())
        except ValueError:
            messagebox.showerror("参数错误", "购买数量 / 最多轮数 必须是数字")
            return
        self._auto_bind()
        if not self.instances:
            messagebox.showinfo("提示", "没有找到可绑定的游戏画面（请确认游戏已登录）")
            return
        for it in self.instances:
            if it.thread and it.thread.is_alive():
                continue
            it.stop_event.clear()
            it.state = "启动中"
            self._log(f"实例#{it.idx} 启动: hwnd={it.hwnd} buy={buy} rounds={rounds}")
            it.thread = threading.Thread(
                target=self._worker, args=(it, buy, rounds), daemon=True)
            it.thread.start()
        self._render_instances()

    def _auto_bind(self) -> None:
        """自动绑定：全局找 MacromediaFlashPlayerActiveX 游戏画面，
        已运行的实例不动；新出现的游戏画面自动加为实例。"""
        self.targets = bot.enum_bind_targets()
        self.target_list.delete(0, "end")
        known = {it.hwnd for it in self.instances}
        for t in self.targets:
            if t["kind"] != "CHILD" or t["cls"] != "MacromediaFlashPlayerActiveX":
                continue
            kind = "子窗口" if t["kind"] == "CHILD" else "顶层"
            self.target_list.insert("end", f'{t["top_title"][:22]} | {kind} {t["cls"]} | hwnd={t["hwnd"]} | {t["w"]}x{t["h"]}')
            if t["hwnd"] in known:
                continue
            it = Instance(idx=self._next_idx, hwnd=t["hwnd"], title=t["top_title"])
            self._next_idx += 1
            self.instances.append(it)
            self._log(f"自动绑定 实例#{it.idx}: {t['top_title'][:30]} | hwnd={t['hwnd']} {t['w']}x{t['h']}", "OK")
        # 剔除已关闭的游戏窗口（不在最新列表里的非运行实例）
        alive_hwnds = {t["hwnd"] for t in self.targets}
        removed = [it for it in self.instances
                   if it.hwnd not in alive_hwnds and not (it.thread and it.thread.is_alive())]
        for it in removed:
            self.instances.remove(it)
            self._log(f"窗口已关闭，移除 实例#{it.idx} hwnd={it.hwnd}", "WARN")
        if not self.instances:
            self._log("未发现游戏画面（MacromediaFlashPlayerActiveX）", "WARN")

    def _stop_all(self):
        for it in self.instances:
            if it.thread and it.thread.is_alive():
                it.stop_event.set()
                it.state = "停止中"
        self._render_instances()
        self._log("已发送全部停止请求（当前步骤结束后停）", "WARN")

    def _worker(self, it: Instance, buy: int, rounds: int):
        prefix = f"[实例#{it.idx}] "
        writer = QueueWriter(self.q, prefix)
        try:
            with contextlib.redirect_stdout(writer):
                import ddt_gongxun_loop as loop
                runner = loop.LoopRunner(
                    it.hwnd, buy_count=buy, max_rounds=rounds,
                    stop_event=it.stop_event,
                    log=lambda msg: self.q.put(("LOG", prefix + msg)),
                    sell_unknown=bool(self.sell_unknown_var.get()),
                    collect_ji=bool(self.collect_ji_var.get()),
                    collect_qianghua=bool(self.collect_qianghua_var.get()),
                    assume_empty_first=bool(self.assume_var.get()),
                )
                result = runner.run()
                self.q.put(("INST_STATE", (it.idx, f"结束:{result}")))
                print(f"[loop] 结束: {result} 轮次={runner.rounds_done}")
        except BaseException:
            self.q.put(("LOG", prefix + traceback.format_exc()))
        finally:
            it.state = "已结束"
            self.q.put(("INST_STATE", (it.idx, it.state)))

    def _dry_run_selected(self):
        it = self._selected_instance()
        if not it:
            self._log("先在右侧选中一个实例", "WARN")
            return
        try:
            win = bot.win_info_of(it.hwnd)
            shot = bot.grab(win)
            shot.save(bot.OUT_DIR / f"bot_dryrun_{it.idx}.png")
            bot.annotate(shot, win).save(bot.OUT_DIR / f"bot_dryrun_annotated_{it.idx}.png")
            rec, keep_n, unk_n = bot.annotate_detected(shot, win, self.tpls)
            rec.save(bot.OUT_DIR / f"bot_dryrun_recognized_{it.idx}.png")
            kind, score = bot.screen_kind(shot)
            occ, full = bot.grid_stats(win, shot)
            lv1 = bot.read_level1_count(shot, win)
            self._log(f"实例#{it.idx} 自检: {kind}({round(score,2)}) 1级数量={lv1} 格 {occ}/{bot.GRID_COLS*bot.GRID_ROWS} 已满={full} 绿框={keep_n} 红框={unk_n}", "OK")
        except BaseException as e:
            self._log(f"实例#{it.idx} 自检失败: {repr(e)}", "ERROR")

    # ---------------- 实时画面 / 十字取窗 ----------------
    def _update_preview(self):
        it = self._selected_instance()
        if not it:
            self.preview_label.configure(image="", text="（选中右侧实例后显示画面）")
            self.preview_info.set("")
            return
        try:
            win = bot.win_info_of(it.hwnd)
            im = bot.grab(win)
            im, keep_n, unk_n = bot.annotate_detected(im, win, self.tpls)
            im.thumbnail((420, 240))
            self.preview_img_tk = ImageTk.PhotoImage(im)
            self.preview_label.configure(image=self.preview_img_tk, text="")
            self.preview_info.set(f"实例#{it.idx} hwnd={it.hwnd} {win.w}x{win.h}  绿框={keep_n} 红框={unk_n}")
        except Exception as e:
            self.preview_label.configure(image="", text="取不到画面\n" + str(e)[:80])
            self.preview_info.set(f"hwnd={it.hwnd} 取图失败")

    def _preview_tick(self):
        self._update_preview()
        self.root.after(2500, self._preview_tick)

    def _auto_bind_tick(self):
        """每 10 秒自动绑定一次：新游戏画面自动加实例，关掉的游戏窗口自动移除。"""
        try:
            self._auto_bind()
        except Exception:
            pass
        self.root.after(10000, self._auto_bind_tick)

    def _start_crosshair(self):
        self._log("十字取窗：把鼠标移到游戏画面上，点一下左键获取窗口句柄（Esc 取消）。", "OK")
        ov = tk.Toplevel(self.root)
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        ov.attributes("-alpha", 0.01)   # 几乎透明，但能捕获点击
        ov.geometry(f"{self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}+0+0")
        ov.configure(cursor="tcross", bg="black")
        ov.lift()
        ov.focus_force()

        def on_click(e):
            x, y = e.x_root, e.y_root
            ov.destroy()
            self.root.after(180, lambda: self._crosshair_pick(x, y))
        ov.bind("<Button-1>", on_click)
        ov.bind("<Escape>", lambda e: ov.destroy())

    def _crosshair_pick(self, x, y):
        try:
            hwnd, top = bot.window_at_point(x, y)
            win = bot.win_info_of(hwnd)
            cls = bot._class_name(hwnd)
            title = bot.win_info_of(top).title if top else ""
            it = Instance(idx=self._next_idx, hwnd=hwnd, title=title or cls)
            self._next_idx += 1
            self.instances.append(it)
            self._render_instances()
            self._log(f"十字取窗: hwnd={hwnd} 类={cls} {win.w}x{win.h} 顶层={title[:30]} 已添加为实例#{it.idx}", "OK")
        except BaseException as e:
            self._log("十字取窗失败: " + repr(e), "ERROR")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
