# 大漠插件资源与结论

## 已找到的资源
- 大漠最后一个免费版：**dm.dll v3.1233**（闭源，免费功能可用）。
- 来源：`pydmdll`（PyPI，内部打包了 v3.1233 的 dm.dll）。
  - PyPI: https://pypi.org/project/pydmdll/
  - GitHub: https://github.com/Gaoyongxian666/pydmdll
- 已下载到本目录：`D:\project\ddt\dm.dll`（823,296 字节，UPX 壳，32 位）。

## 为什么本机用不了（实测）
1. **仅支持 32 位进程**：本机只有 64 位 Python（dsh 运行时 / Anaconda），无法直接加载 dm.dll。
2. **注册需要管理员权限**：
   - `regsvr32 /s dm.dll`（32位）虽然返回 0，但 `DllRegisterServer` 实际返回 `0x80020009`
     （它要写 HKLM，无管理员时抛异常，系统里没有注册上）。
   - 手工写入 `HKCU\Software\Classes`（含 Wow6432Node）的 ProgID/CLSID/InprocServer32 后，
     `New-Object -ComObject dm.dmsoft` 能创建对象，但一调用方法就报 `0x8002801D`
     （类型库未注册）；再用 `LoadTypeLibEx` 注册类型库后仍报同样错误。
   - 结论：没有管理员权限 + 32 位运行时，免注册调用这条路在本机走不通。

## 结论
不替换成大漠。当前脚本的 **PrintWindow（按句柄取画面）+ PostMessage（按句柄点键鼠）** 就是
大漠「后台绑定」同一套原理，且已能在 1000x600 的 Flash 子窗口上后台工作。

真正的“不能用”不是抓屏方式，而是**没登录游戏账号**：
- 没登录时只有外壳窗口（1390x1113，`Flash hwnd=外壳`，is_flash=False）→ 绑定错误 → 检测到
  “不在开启功勋红包页面” → 状态机 ERROR 保护（这是对的，避免乱点）。
- 登录进游戏后，会出现 `账号名: 弹弹堂·体验服·Flash - 糖果游戏浏览器` 窗口，里面有
  `MacromediaFlashPlayerActiveX` 子窗口（1000x600）→ 绑定它即可。

详见 `bot_log.txt` 的这次实际日志。
