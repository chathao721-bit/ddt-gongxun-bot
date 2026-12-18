# 后台运行测试记录（2026-12-19）

环境：flash_hwnd=1838360（MacromediaFlashPlayerActiveX，1000×600）

1. `bot.grab(win)`（PrintWindow）拿到 1000×600 的游戏画面 ✅
2. 画面停在「开启功勋红包」，但有「点击游戏画面 继续操作」遮罩：
   用 `click_abs(win,500,300)`（PostMessage，不置前）点一下 → 遮罩消失 ✅
   （截图：bg_test_now.png → bg_test_after_centerclick.png）
3. `continuous_checked(win, screenshot)` = True（连续开启勾选状态识别正确）✅
4. 跑一轮 `do_one_round`：
   - 5级红包 166 → 136（「连续开启」自动开了 30 个）✅
   - 识别到 `强化石4级` 在 cell(3,1)，已 PostMessage 点击 ✅
   - 奖励记录里看到 `恭喜[ddl001] 开启功勋红包获得 [极·司马砸缸]`，但模板**没识别到它**（没有出现在 KEEP 中）❌
   - 随后点「全部出售」、Enter。
5. 测试后继续点「开启」时，界面变成了「个人资料」，不是「开启功勋红包」——流程/窗口状态还没对齐，需继续排查。

结论：后台抓屏 + 后台点击 + 连续开启 + 强化石4级识别 已通；**极·司马砸缸 的模板识别仍miss**。
