# 弹弹堂 1级功勋红包 自动脚本

纯 Python + Win32 API：PrintWindow 后台抓屏、SendMessage 后台点击、Windows OCR 识别。
支持多开（每个实例 = 一个绑定的 Flash 子窗口 + 一条循环控制线程）。

## 目录结构

```
D:\project\ddt\
├─ src\
│   ├─ ddt_gongxun_loop.py          # 主控制器（循环：抓屏 → 判断场景 → 做对应操作）
│   ├─ ddt_gongxun_redpacket_bot.py # 底层：窗口/抓屏/点击/OCR/特征识别
│   ├─ ddt_gongxun_redpacket_gui.py # 多开 GUI（tkinter）
│   ├─ ddt_gongxun_state_machine.py # 旧状态机（已被 loop 控制器替代，保留备查）
│   ├─ nav.py                       # 场景导航（回合→公会→商城等）
│   ├─ vision.py                    # 页面锚点判定 + 位图/特征找图
│   ├─ op_backend.py                # OP 插件(op-plugins) 后台绑定封装
│   ├─ ocr_text.ps1 / ocr_words.ps1 # Windows OCR（PowerShell WinRT）
│   └─ calibrate_quickbuy.py        # 快速购买窗口坐标校准工具
├─ assets\
│   ├─ gongxun_templates\keep_*.png # 要保留的物品模板（强化石4级 + 极武器）
│   ├─ pics\                        # 位图模板（公会商城 / 1级功勋红包 / 数量0）
│   └─ gongxun_popup_ref.png        # 「开启功勋红包」弹窗参考图
├─ docs\                            # 文档/参考截图
├─ output\                          # 运行产物：日志、截图（.gitignore，不上传）
├─ 启动功勋红包.bat                  # 双击启动 GUI
├─ requirements.txt
└─ README.md / GONGXUN_BOT_README.md
```

## 快速开始

1. 登录游戏，进入游戏画面（窗口里会有 1000×600 的 `MacromediaFlashPlayerActiveX` 子窗口）
2. 双击 `启动功勋红包.bat` 打开 GUI
3. GUI：`刷新窗口列表` → 选中 `MacromediaFlashPlayerActiveX 1000x600` → `添加为实例` → `全部开始`
   （也可以点 `✛ 十字获取窗口`，把十字点到游戏画面上取窗口句柄）
4. 看日志台的 `[loop] 场景 -> ...` 流转

## 主流程（src/ddt_gongxun_loop.py — LoopRunner）

每一轮：**抓屏 → `vision.page_anchors` 判断场景 → 做该场景的操作**（纯循环，异常只记日志不退出）

| 场景 | 操作 |
|---|---|
| OVERLAY（点击游戏画面 继续操作） | OP 后台点窗口中心去遮罩 |
| GONGXUN（开启功勋红包页） | ① 1级数量=0 且 现有功勋<1000 → DONE 结束；② 数量=0 → 关窗去公会商城买；③ 格子有物品 → 识别可留物→逐个点击收取→全部出售；④ 格子空 → 勾「连续开启」→ 等开启按钮可点 → 选 1级 → 点开启 → 等开启结束 |
| BACKPACK（个人资料/道具） | 先点「道具」页签 → find_icon('一级功勋红包') → 点 → 菜单「打开」；没有 → 看面板功勋 <1000 → DONE，否则回小镇去买 |
| GUILD_SHOP（公会商城） | 点 LV1 → 点购买 → 确认支付 → 确定 → 回小镇 |
| GUILD（公会界面） | 点「公会商城」图标 |
| TOWN（小镇） | need_buy ? 点「公会俱乐部」 : 点「背包」 |
| GAMEHALL（游戏大厅） | 点「返回」回小镇 |
| UNKNOWN | nav.go_home() 回小镇 |

结束条件：**1级功勋红包数量 = 0 且 现有功勋 < 1000 → DONE**。

## 识别要点

- 页面判定：`vision.page_anchors()`（OCR 文字锚点）+ `bot.screen_kind()`（弹窗结构相似度 + OCR 兜底）
- 可留物识别：`bot.match_keep()` —— 特征图（颜色特征点）+ 灰度形状相关，≥阈值且领先第二名才认
- 位图找图：`vision.find_icon()` —— 特征点几何投票（找公会商城图标、1级功勋红包图标）
- 数量=0：`bot.level1_count_is_zero()` —— 金色小数字 OCR 读不出，用掩码模板 IoU 判定
- 现有功勋：`bot.read_merit()`（开启功勋红包窗口）/ `bot.read_merit_panel()`（个人资料面板）

## 运行环境

- Windows 10+
- Python 3.12；`pip install -r requirements.txt`（pillow、numpy、op-plugins）
- Windows 自带 OCR（PowerShell 5.1 WinRT，无需额外安装）

## 注意

- 全程后台操作：PrintWindow 抓屏、SendMessage/PostMessage 点击，不抢前台焦点
- 只为「1级功勋红包」设计，不会去点别的等级
- `output\` 里的日志/截图含账号信息，已在 .gitignore 中不上传
