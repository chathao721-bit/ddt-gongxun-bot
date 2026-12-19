# -*- coding: utf-8 -*-
"""OP 插件接入封装（https://github.com/WallBreaker2/op，MIT 开源）。

pip install op-plugins 后可用。主要用它做「后台绑定 + 后台键鼠」，
解决 CEF/Flash 画面不认普通 PostMessage 的问题。抓屏仍用原生 PrintWindow。
"""
from __future__ import annotations

import time

_op = None


def get_op():
    """懒加载 OP 实例（进程内复用）。"""
    global _op
    if _op is None:
        from pyop import libop
        _op = libop()
        try:
            _op.SetShowErrorMsg(0)   # 出错不弹窗
        except Exception:
            pass
    return _op


def bind_background(hwnd: int) -> int:
    """后台绑定：显示=gdi，鼠标/键盘=windows（后台消息），模式 0。"""
    op = get_op()
    try:
        op.UnBindWindow()
    except Exception:
        pass
    return op.BindWindow(hwnd, "gdi", "windows", "windows", 0)


def activate_window(hwnd: int) -> int:
    """激活窗口到前台（OP SetWindowState flag=1，等价大漠 SetWindowState）。

    与点击遮罩不同：这是真正的窗口激活，不依赖模拟点击。
    """
    op = get_op()
    return op.SetWindowState(hwnd, 1)


def restore_window(hwnd: int) -> int:
    """恢复最小化的窗口（不激活）。"""
    op = get_op()
    return op.SetWindowState(hwnd, 2)


def click_background(hwnd: int, x: int, y: int) -> int:
    """OP 后台点击（绑定窗口客户区坐标），用于去掉「点击继续」遮罩等。"""
    bind_background(hwnd)
    op = get_op()
    op.MoveTo(int(x), int(y))
    time.sleep(0.05)
    op.LeftClick()
    return 0


def unbind() -> None:
    try:
        get_op().UnBindWindow()
    except Exception:
        pass


def send_paste_background(hwnd: int, text: str) -> int:
    """把文本写入剪贴板，后台向窗口发送粘贴。"""
    op = get_op()
    op.SetClipboard(text)
    return op.SendPaste(hwnd)


def send_string_background(hwnd: int, text: str) -> tuple:
    """OP 后台发送文本（SendString + SendStringIme 都试）。"""
    op = get_op()
    r1 = op.SendString(hwnd, text)
    r2 = op.SendStringIme(hwnd, text)
    return r1, r2

