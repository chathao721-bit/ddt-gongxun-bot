# -*- coding: utf-8 -*-
"""OP 插件接入封装（https://github.com/WallBreaker2/op，MIT 开源）。

pip install op-plugins 后可用。主要用它做「后台绑定 + 后台键盘/粘贴」，
解决 Flash 文本输入框不认普通 PostMessage 的问题。抓屏仍用原生 PrintWindow。
"""
from __future__ import annotations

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
