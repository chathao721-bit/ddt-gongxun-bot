#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""快速购买窗口坐标校准工具。

用法：
  python src/calibrate_quickbuy.py            # 自动找 Flash 子窗口
  python src/calibrate_quickbuy.py --hwnd 123456

流程：
  1. 抓 Flash 画面，确认在「开启功勋红包」页面；
  2. 点「现有功勋」打开「快速购买」窗口；
  3. 对整幅画面做亮色组件分析，标出候选按钮/输入框，存 output/quickbuy_calib.png
     并打印各候选的坐标中心，用于校准 PT_QUICK_LEVEL5 / PT_QUICK_COUNT / PT_QUICK_BUY。
"""
from __future__ import annotations

import argparse
import time

import numpy as np
from PIL import Image, ImageDraw

import ddt_gongxun_redpacket_bot as bot


def _bright_components(im: Image.Image, thresh: int = 240):
    """找出亮色连通块（按钮/输入框），返回按面积排序的 [(cx,cy,w,h,area)]。"""
    a = np.asarray(im.convert("L"), dtype=np.int32)
    m = a > thresh
    H, W = m.shape
    seen = np.zeros(m.shape, dtype=bool)
    comps = []
    for y in range(0, H, 2):
        for x in range(0, W, 2):
            if not m[y, x] or seen[y, x]:
                continue
            stack = [(y, x)]; seen[y, x] = True
            xs = [x]; ys = [y]
            while stack:
                cy, cx = stack.pop()
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True; stack.append((ny, nx)); xs.append(nx); ys.append(ny)
            if len(xs) > 60:
                comps.append(((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2,
                              max(xs) - min(xs), max(ys) - min(ys), len(xs)))
    comps.sort(key=lambda c: -c[4])
    return comps


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hwnd", type=int, default=0)
    args = ap.parse_args()

    if not args.hwnd:
        ts = bot.enum_bind_targets()
        flash = [t for t in ts if t["kind"] == "CHILD" and "Flash" in t["cls"]]
        if not flash:
            print("没找到 Flash 子窗口，请先登录游戏并打开「开启功勋红包」页面")
            return 1
        args.hwnd = flash[0]["hwnd"]

    win = bot.win_info_of(args.hwnd)
    print("flash:", args.hwnd, win.w, win.h)
    im = bot.grab(win)
    kind, score = bot.screen_kind(im)
    print("screen_kind:", kind, "score:", round(score, 3), "popup_loc:", bot._popup_loc)
    if kind != "GONGXUN":
        print("当前不在「开启功勋红包」页面，无法打开快速购买。请先把该弹窗打开再跑。")
        im.save(bot.OUT_DIR / "quickbuy_calib_notpopup.png")
        return 2

    # 点「现有功勋」打开快速购买
    print("点击 现有功勋 打开快速购买...")
    bot.click(win, bot.PT_MERIT, 0.5)
    time.sleep(1.0)
    im2 = bot.grab(win)
    im2.save(bot.OUT_DIR / "quickbuy_dialog.png")

    comps = _bright_components(im2)
    print("亮色组件（按钮/输入框候选）:")
    for cx, cy, w, h, area in comps[:25]:
        print(f"  center=({cx},{cy})  size={w}x{h}  area={area}")

    d = ImageDraw.Draw(im2)
    for i, (cx, cy, w, h, area) in enumerate(comps[:25]):
        d.rectangle((cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2), outline=(255, 0, 0), width=2)
        d.text((cx + 2, cy - 2), str(i), fill=(255, 0, 0))
    bot.OUT_DIR.mkdir(parents=True, exist_ok=True)
    im2.save(bot.OUT_DIR / "quickbuy_calib.png")
    print("saved output/quickbuy_calib.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
