# USB 副屏 v2 — 常驻接收、双端一键启动与稳定性改造

> 已实测 Windows 副屏从下方移动到左侧再移回，均自动重连。下方为早期测试记录。
> 验收停下的直接原因：第一次 `/start` 时 Windows 已在锁屏界面，DDAGrab 不出帧（详见文末）。
> v1 的 60fps 性能成绩仍见 [../docs/60fps-test-record.md](../docs/60fps-test-record.md)；v2 没有改 `view.c` 的 Venus 硬解/显示路径。

![平板端 USB 副屏启动器：已连接电脑端](../docs/v2-tablet-launcher.png)

## 它解决什么

v1 的 `usb-live.py` / `live.py` 是开发时一次性脚本：先 SSH 起接收端，等 4 秒，再无重连地跑一帧流。v2 把“谁启动谁、怎么重连、状态看哪里、坏了怎么回滚”补成一套控制层：

- **连数据线时，任意一端点一下即可**：  
  电脑点「USB 副屏」→ 控制 agent 经 WSL/SSH 唤醒平板常驻接收服务 → 启动 H.264 流；  
  平板点桌面「USB 副屏」→ 经 USB 网直连 Windows agent → 同样启动。不需要另一端确认。
- **平板端有启动器**：XFCE 桌面与应用程序菜单里的「USB 副屏」，GTK 3 小窗，打开即自动请求开启，显示状态，并可点关闭。
- **平板接收常驻**：systemd 用户服务 `usb-display-receiver.service` 一直 `waiting`，可反复接受连接；不是一次性脚本。
- **断开能重连**：编码器 stall / 退出后自动重试（最长 60 秒窗口 / 90 次，指数退避），接收端继续 accept。
- **显示布局** Windows 已启用 1280×800@60 的 MTT 副屏时沿用当前位置。移动后重新匹配输出并重连，退出保留新位置。只有临时启用副屏或调整分辨率时才保存并还原原始快照。
- **采集与延迟** 按 MTT 设备名匹配 DXGI 输出，仅使用默认适配器上的扩展副屏。NVENC 关闭前瞻和输出排队，TCP 立即发送，接收端关闭垂直同步以追上积压帧，可能出现撕裂。
- **不误伤功耗/显示**：投屏期间 `timeBeginPeriod(1)` 与 `SetThreadExecutionState(ES_DISPLAY_REQUIRED|ES_SYSTEM_REQUIRED|ES_CONTINUOUS)`，结束后清除。
- **日志/状态可读**：`v2/logs/*.log` 轮转日志；`v2/runtime/engine_state.json`、平板 `/run/user/10000/usb-display/receiver.state`。

## 文件

| 文件 | 作用 |
|---|---|
| [usb_display_agent.py](usb_display_agent.py) | Windows 控制服务（`0.0.0.0:8000`，只允许 `127.0.0.1` / `172.16.42.1`）；`GET /status`、`POST /start` / `stop` / `toggle`；经 WSL Ubuntu-24.04 的 builder SSH 唤醒平板接收器，再以 python 子进程启动 engine。 |
| [usb_display_engine.py](usb_display_engine.py) | 单次流引擎：快照 → 临时布局 VDD → `ffmpeg ddagrab` + `h264_nvenc` → TCP `172.16.42.1:18944`；进度看门狗、重连、layout 漂移检查、finally 恢复。 |
| [usb_display_ctl.py](usb_display_ctl.py) | Windows Tk 控制窗「USB 副屏」：打开自动 `/start`；状态轮询；可以点关闭。通过 Mutex 防多开；用户态无控制台运行用 pythonw。 |
| [usb_display_receiver.py](usb_display_receiver.py) | 平板常驻接收器（systemd --user）。只接受 `172.16.42.2`；accept 循环，存/恢复 xfwm4 compositor，起 `~/venus60/view 1`，把 socket 写入它的 stdin；12 秒无首数据 / 5 秒断流超时；写 state。 |
| [usb_display_launcher.py](usb_display_launcher.py) | 平板 GTK 3 启动器（PyGObject 3.58.1 / GTK 3.24 可用；平板 **没有 Tkinter**）。打开自动 /start，显示主状态、停止按钮。传 `--no-autostart` 可只显示状态不触发。 |
| [win32_display.py](win32_display.py) | ctypes 的显示辅助：枚举显示/DXGI output；临时安排 VDD 到主屏右边；query/snapshot/restore；pending 快照恢复。 |
| [linux/usb-display-receiver.service](linux/usb-display-receiver.service) | 已部署到平板 `~/.config/systemd/user/` 的单元模板。 |
| [linux/usb-display.desktop](linux/usb-display.desktop) | 已部署到平板桌面和 `~/.local/share/applications/` 的启动器模板。 |

## 启动链路

```text
Windows 桌面「USB 副屏」 / USB-Display.cmd
  → usb_display_ctl.py ── HTTP 127.0.0.1:8000 → usb_display_agent.py
平板桌面「USB 副屏」
  → usb_display_launcher.py ── HTTP 172.16.42.2:8000 → usb_display_agent.py
         │
         ├─ _ensure_remote(): wsl.exe -d Ubuntu-24.04 -u builder --exec ssh user@172.16.42.1 ...
         │     systemctl --user stop usb-display-receiver.service
         │     rm -f /run/user/10000/usb-display/receiver.state
         │     systemctl --user start ...
         │     等 receiver.state 出现且 state == waiting
         └─ Popen(usb_display_engine.py) → 快照 → VDD 右移 → ddagrab → NVENC
                  → TCP 172.16.42.1:18944 → 平板 usb_display_receiver.py → ~/venus60/view 1 → Venus 硬解
```

**为什么 `_ensure_remote` 改成 stop→rm→start**：`systemctl --user restart` 对 Type=simple 返回时新进程还没监听，旧的 `receiver.state` 可能仍是 `waiting`；旧循环立刻通过，engine 跑到了接收端前面。实测到 17:55:28 新接收器才 listening，而 engine 17:55:26 已启动。现在先 stop，删旧 state，再 start，等新进程写出的 waiting。

## 开发机上的部署位置（本次操作实际完成）

**Windows**（均为 F 盘；用户要求成果不要放 C 盘）：

- 源文件：`F:\AI_Agent_WorkZone\电子杂项\tablet-h264-test\v2\`
- 桌面快捷方式：`D:\桌面\USB 副屏.lnk` → `pythonw.exe` + `v2\usb_display_ctl.py`
- 登录自启：`%APPDATA%\...\Startup\USB Display Agent.lnk` → `pythonw.exe` + `v2\usb_display_agent.py`（已创建，**重启登录验证尚未做**）
- 原有 `F:\AI_Agent_WorkZone\电子杂项\tablet-h264-test\USB-Display.cmd` 已改为用 pythonw 启动 `v2\usb_display_ctl.py`；v1 文件完好保存在 `backup-v1-20261227\`。
- 本机 Windows agent 曾以 pythonw 运行并监听 8000；之后为加载补丁重启过一次，当前 `idle`。

**平板**（Nura Linux，用户 `user`）：

- `/home/user/venus60/v2/usb_display_receiver.py`、`usb_display_launcher.py` 已上传并做 `py_compile`；`view` 和原 FFmpeg 库仍在 `~/venus60/`。
- `/home/user/.config/systemd/user/usb-display-receiver.service` 已 enable --now（`active`，state=`waiting`）。重启用 `systemctl --user restart usb-display-receiver.service`。
- 桌面 `/home/user/Desktop/usb-display.desktop` 和 `~/.local/share/applications/usb-display.desktop` 已安装并 chmod +x；截图里能看到桌面图标「USB 副屏」。
- 平板无 Tkinter，所以启动器用系统已有 PyGObject(GTK3)。`--no-autostart` 窗口已实测渲染：显示「已连接电脑端」和「开启副屏」按钮（见本页截图）。

## 代码与协议要点

- `GET /status` 必返：`{ok, service:"ags-w09-usb-display", version:2, agent_pid, state, message, since, engine_pid, engine_state?}`。状态合并 engine 的 `reconnecting`。
- 状态机：`idle → starting → running → (reconnecting) → stopping → idle`；失败为 `error`；`/toggle` 在 running/starting/reconnecting 时等价 stop，其他时等价 start。
- 安全边界：agent 绑 `0.0.0.0:8000`（网卡可能晚出现），按来源只允许 `127.0.0.1` 和 `172.16.42.1`；POST body 上限 4 KiB；token 未做（USB 本地点对点）。防火墙沿用了原有规则。
- 输出参数（沿用 v1 性能路径）：1280×800、60fps CFR、`h264_nvenc` p1 + ull + baseline + bf0、GOP 60、目标 5M / maxrate 7M / bufsize 1M；TCP keepalive，没有新加密层。
- 接收器新协议与 v1 一样是裸 H.264 over TCP 18944；`view` 读 stdin 的 64 KiB 阻塞策略未改，v2 的稳健性全在外层重启、超时和清理。

## 验证状态（务必分清）

### 已经验证

- v2 八个非日志文件已写；Windows 侧编译通过。平板上传后 sha256 比对一致、`py_compile` rc=0。
- 平板 `usb-display-receiver.service` 一直 `active`，`receiver.state`=`{"state":"waiting"}`。
- 从平板 Python 直接请求 `http://172.16.42.2:8000/status` 成功：返回 `v2`、`state: idle` → 平板控制通道通。
- `win32_display`: 单元测试 snapshot→arrange_vdd_to_right→restore 的 before/after 一致；`/stop` 后 layout 精确恢复、`pending_restore.json` 清空。临时把 VDD 设为主屏是早期被否决的实验，**没有**保留，当前安排逻辑明确不设主屏。
- 平板 GTK 窗口 `--no-autostart` 实测显示；截图为 `docs/v2-tablet-launcher.png`。
- 第一次 `/start` 全链路：agent 走到 running→engine→reconnecting；`/stop` 正常回到 idle。**但这次窗口一直零帧。**

### 还没通过（当前验收缺口）

- **Windows 锁屏时 DDAGrab 无帧**：当时前台是「Windows 默认锁屏界面」，任务栏不可见、LogonUI 存在；ImageGrab 是锁屏壁纸。另外手工跑 output 0/1 的 ddagrab 都 8 秒超时，ffmpeg debug 停在 `Opened dxgi output 1 with dimensions 1280x800`。所以不是 v2 reader/网络回归。**尚未在解锁后的 Windows 上验证 v2 真正出画面和 fps。**
- 平板点击窗口「开启副屏」（自动请求）、Windows 点击后从 idle 成功连接、连续 5 次开关并核对布局、拔插、断流重连、10 分钟连续跑与内存/CPU/温度。
- Windows Tk 控制窗外观/点击实测（脚本写了，但未打开验收）。
- 登录 Startup 快捷方式是否自动拉起 agent（只创建了 lnk，未到注销后验证）。
- 平板启动器在桌面上的双击行为（文件已 chmod +x，`metadata::trusted` 设置失败不影响 XFCE 可执行 .desktop，但尚未实点）。

## 回退

- 旧 v1：`backup-v1-20261227/` 存有 `usb-live.py`、`live.py`、`view.c`、`USB-Display.cmd`、`测试记录.md`，把旧 `USB-Display.cmd` 拷回即可回退到 v1 的启动方式。
- v2 停止：先 `POST http://127.0.0.1:8000/stop`，再结束 agent；不要直接杀 engine 而不给 finally 恢复的机会。万一中断留下 `runtime/pending_restore.json`，`python win32_display.py recover` 或重启 agent 会尝试恢复。
- 平板接收服务：`systemctl --user disable --now usb-display-receiver.service` 不影响 v1（但如果 v2 receiver 仍在监听 18944，v1 的接收端口打不开）。

*本文件记录的是 2026-12-27 18:45 的进行中状态，不是“v2 已完成验收”的结论。*

## 方向、触控和低延迟播放

在 Windows 显示设置中选择 MTT 副屏。横向为 1280×800，纵向为 800×1280，均为 60 Hz。更改显示方向会重新连接。DXGI 在此驱动上始终输出面板原生横向像素，用户可按平板摆放选择纵向或纵向翻转。

电脑控制窗勾选「平板触控」后，通过 USB SSH 读取当前 X11 指针并映射至 MTT 副屏。默认关闭。单指点击和拖动会移动电脑鼠标，不提供多点手势。断开或关闭窗口后需要重新开启。

接收服务优先使用 ~/venus60/view_fast，缺失时使用 view。快版开启 AV_CODEC_FLAG_LOW_DELAY。将 view_fast.c 放到平板 ~/venus60，在原有隔离构建环境中运行以下命令。

    gcc -O2 -Inative -Iheaders/usr/include view_fast.c -o view_fast -Lnative/libavcodec -Lnative/libavutil -lavcodec -lavutil -l:libSDL2-2.0.so.0 -l:libEGL.so.1 -l:libGLESv2.so.2

实机 60 秒测试共采样 467 次。通过 USB SSH 读取 X11 测试图案的帧号，启动 6 秒后各 6 秒窗口中位数为 62–63 毫秒。此值不包含液晶响应时间。
