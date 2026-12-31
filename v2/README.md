# USB 副屏 v2 — 常驻接收、双端一键启动与稳定性改造

## 2026-12-28 部署增量

适用于已有 Nura XFCE、USB NCM、Venus 解码环境及 Windows MTT 驱动的 AGS-W09。下方早期记录中的独立启动器仍可用于排错。

- **Windows**　保持 v2 中的 Python 模块在同一目录，使用支持 ddagrab、gfxcapture 和 NVENC 的 FFmpeg。代理使用 psutil。运行 usb_display_ctl.py，点击连接才启用虚拟屏。Ctrl+Alt+F9 可以切换。采集停滞时按 MTT 的 HMONITOR 回退到 WGC，在虚拟屏右下角刷新一个像素以维持静态画面的帧流。触控默认关闭。
- **平板**　把 v2 目录部署到 ~/venus60/v2，按下方编译命令生成 ~/venus60/view_sync，再启动 linux/usb-display-receiver.service 用户服务。默认关闭垂直同步。控制中心使用 GTK 3、PyGObject、Cairo、PangoCairo、xdotool、xprop 和 Onboard。路径按 /home/user、UID 10000、DISPLAY=:0 配置。
- **桌面**　将 ags-control.desktop、ags-usb.desktop 作为可执行桌面入口。XFCE 自动启动命令为 `python3 /home/user/venus60/v2/tablet_control.py background`，只运行一个实例。将 ags-ctl 安装到 ~/.local/bin 并赋予执行权限，首次把 ags-shortcuts.json 复制到 ~/.config。运行 `~/.local/bin/ags-ctl doctor` 可检查触摸、旋转、USB、接收服务和电池。tablet_skin.py 会改变桌面和浏览器偏好，使用前查看源码及备份位置。
- **监看**　控制中心 → 电脑监看，或运行 `~/.local/bin/ags-ctl monitor`。每两秒通过 USB 读取一次电脑指标。点顶部切换 1 或 5 分钟，左上角返回并停止请求。曲线只显示已有样本。内存占用达到 90% 时提示偏高。
- **本机配置**　如需 PhoneBox，在 Windows 的 runtime/host-actions.json 中将 phonebox 映射到本机 .lnk 或 .exe 的绝对路径。请勿提交个人路径。代理仅接受本机和指定 USB 地址，建议用防火墙限制到 USB 网卡。不要向公网开放控制接口。
- **按需安装**　ags-clock.py 与 ags-clock.service 用于异常时钟恢复。49-ags-wifi.rules 授予 user 切换 Wi-Fi 权限。ags-notify.conf 是用户级 xfce4-notifyd.service 的 drop-in，配套 xfce4-notifyd.desktop 用于 XFCE 自启。安装前检查服务路径及授权范围。
- **验收限制**　probe_latency.py 是开发测试工具，要求已有 1280×800 横屏虚拟显示，独占编码器，move 模式会临时改变布局。软件测量不含实际面板响应。独占游戏切换、实体闪烁及长期充电稳定性仍待验证。详见[交接记录](../docs/交接-20261228.md)。

## 早期测试和基础安装

> 已实测 Windows 副屏从下方移动到左侧再移回，均自动重连。下方为早期测试记录。
> 验收停下的直接原因：第一次 `/start` 时 Windows 已在锁屏界面，DDAGrab 不出帧（详见文末）。
> v1 的 60fps 性能成绩仍见 [../docs/60fps-test-record.md](../docs/60fps-test-record.md)；当前查看器源码见 `view_fast.c`。

![平板端 USB 副屏启动器：已连接电脑端](../docs/v2-tablet-launcher.png)

## 它解决什么

v1 的 `usb-live.py` / `live.py` 是开发时一次性脚本：先 SSH 起接收端，等 4 秒，再无重连地跑一帧流。v2 把“谁启动谁、怎么重连、状态看哪里、坏了怎么回滚”补成一套控制层：

- **连数据线时，任意一端点一下即可**：  
  电脑点「USB 副屏」→ 控制 agent 经 WSL/SSH 唤醒平板常驻接收服务 → 启动 H.264 流；  
  平板点桌面「USB 副屏」→ 经 USB 网直连 Windows agent → 同样启动。不需要另一端确认。
- **平板端有启动器**：XFCE 桌面与应用程序菜单里的「USB 副屏」，GTK 3 小窗，打开即自动请求开启，显示状态，并可点关闭。
- **平板接收常驻**：systemd 用户服务 `usb-display-receiver.service` 一直 `waiting`，可反复接受连接；不是一次性脚本。
- **断开能重连**：编码器 stall / 退出后自动重试（连续失败超过 14 秒或尝试超过 24 次时停止，另计进程退出等待），接收端继续 accept。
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

接收服务依次检查 ~/venus60/view_sync、view_fast 和 view。快版开启 AV_CODEC_FLAG_LOW_DELAY。将 view_fast.c 放到平板 ~/venus60，在原有隔离构建环境中运行以下命令。

    gcc -O2 -Inative -Iheaders/usr/include view_fast.c -o view_sync -Lnative/libavcodec -Lnative/libavutil -lavcodec -lavutil -l:libSDL2-2.0.so.0 -l:libEGL.so.1 -l:libGLESv2.so.2

实机 60 秒测试共采样 467 次。通过 USB SSH 读取 X11 测试图案的帧号，启动 6 秒后各 6 秒窗口中位数为 62–63 毫秒。此值不包含液晶响应时间。

**2026-12-30 触控监视与桥接延迟修复（全屏实机验证通过）**：原 `usb_touch.py` 以 `XQueryPointer` 每 12 ms 轮询，占平板单核 9–13%，并让 `view_sync` 提交降到 57.9 fps（10 分钟跳 1493 帧）。

- 平板侧：非 Raw XI2 事件（`XI_Motion`/`XI_ButtonPress`）在副屏全屏 `view_sync`（SDL 全屏窗口）下会被该窗口截获，根窗口选择收不到；因此改为 `XISelectEvents` 选择 `XIAllMasterDevices` 的 **Raw 事件**（`XI_RawButtonPress/Release/Motion`，类型 15/16/17），`XIQueryVersion` 请求 **2.4**（注意：请求 2.0 在实机按下期间会丢 RawMotion），`XSync` 后按事件唤醒并调 `XQueryPointer` 读转换后坐标。连续 RawMotion 合并取最新位置，按下/抬起立即输出，连续移动不插重复坐标；输出格式、`streaming()` 退出条件、`ags-panel` 与右上角面板区域屏蔽不变。
- Windows 桥接侧：`timeBeginPeriod(1)`（原空管道 `wait(5ms)` 实测睡 ~15.6 ms）+ 空管道等待缩到 2 ms；副屏显示几何缓存 0.25 s 并在 `inject` 复用（原每事件两次 `screens()` 各约 0.78 ms）；`streaming()` 改为每秒读一次 `receiver.state`，不再每 0.4 s 扫 `/proc`。
- 实机结果：全屏下按下/移动/抬起全部按序到达；监视器空闲稳态 CPU 约 0.6%；125 Hz 连续画圆触摸 15 s 时提交 **59.99 fps、0 跳帧**；触点→Bridge `inject` 端到端延迟中位 **3.96 ms**（min 1.83、p95 7.69 ms）；副屏 `/stop` 后远端监视器 0.8 s 内以 rc=0 自行退出。生效需重启 Windows 控制窗后重新勾选「平板触控」。详见 [诊断记录](../docs/诊断-20261230.md)。

## 2026-12-30 晚间更新：真手指 RawTouch、编码泵动/延迟、Firefox 切换

- **`usb_touch.py`**：仅选 `15/16/17` 收不到纯触摸屏 `cyttsp5` 的触点，必须同时选 **`XI_RawTouchBegin/Update/End`（18/19/20）**；切勿把非 Raw 的 `21/22/23` 放进根窗口掩码（会 `BadValue` 导致 SOURCE 秒退）。`detail` 必须在 `XFreeEventData` 前读取。`Bridge` 异常写入 `runtime/touch.log` 并等待松开重触；存在 `/run/user/10000/ags-local-app`（本地应用在前台）时本次笔画不注入 Windows。
- **编码与低延迟显示**：`usb_display_engine.py` 使用单遍 `h264_nvenc -preset p2 -tune ull -profile:v high -bf 0 -rc vbr -cq 20 -g 60 -maxrate rate*2M -bufsize rate*375k`（消除小 VBV 量化泵动导致的投屏闪；**不要用 `multipass fullres`**，实时缓冲可达 1.24s）。`view_fast.c` 用管道 `FIONREAD` 积压 EMA>48000 作跳帧安全阀并每 0.5s 定时心跳；`usb_display_receiver.py` 用 16KB `recv` 平滑入管；保持 `vsync=0`（比 `vsync=1` 快约 40–60ms）。
- **本地应用与副屏切换**：`ags-browser.py` 打开 Firefox 时临时去掉 `view_sync` 的 `FULLSCREEN`（推流与解码照常，viewer 不重启）并创建 `ags-local-app` 标记；点击 `view_sync` 窗口/任务栏按钮或桌面（或关闭 Firefox）后，`tablet_control.py` 自动恢复副屏全屏。详见 `docs/诊断-20261230.md` §8。

## 2026-12-31 全屏鼠标（四边触摸滑条）

- **入口**：Windows 控制窗新增「全屏鼠标」勾选（`POST /edge-mode/on|off`）；平板控制中心 →「电脑操作」→「全屏鼠标」。平板侧双击左竖条也可退出。切换标记为平板 `/run/user/10000/ags-edge-mode`，不中断推流；停止副屏自动关闭全屏鼠标。
- **显示**：`view_fast.c` 在开启时用 `glViewport(64,40,1152,720)` 把视频缩小居中（保持 16:10），四边（上下 40px、左右 64px）用 `glScissor` 仅绘制 4 个碳纤维编织小矩形（避免全屏着色器在 Adreno 308 上掉帧；实测开启后 59.83 fps、跳帧 0.25%）。`tablet_control.py` 同时隐藏/恢复 XFCE 面板，不留 Linux 桌面。
- **手势（`usb_touch.py` SOURCE + Bridge）**：边缘手势自动生效，与「平板触控」勾选独立；中间区域指针仍由「平板触控」控制（内屏坐标按比例映射回 1280×800 VDD）。
  - 右竖条上下滑 → 鼠标滚轮（`0x0800`）；下滑条左右滑 → 水平滚轮（`0x1000`）。
  - 左竖条上滑 >60px → Win+Tab；下滑 >60px → Win+D；双击左竖条退出全屏鼠标。
  - 上滑条左右滑 → 音量（VK_VOLUME_UP/DOWN）或视频进度（左右方向键）；**双击上滑条**切换两种模式（`EDGE_TARGET` 文件 `volume`/`video`）。
- **关键坑**：SOURCE stdout 返回 bytes，Bridge 解析 `parts` 前必须 `line.decode(...)`；RawTouch 抬起是 `et==24`；SOURCE 批量事件须逐事件驱动，否则快速滑动的移动和抬起在同一批会被合并丢失。

### 2026-12-31 稳定性修正（Bridge 收归常驻代理）

- **Bridge 归属 `usb_display_agent.py`**：GUI 不再持有 Bridge，只发 `POST /touch/on|off` 与 `POST /edge-mode/on|off` 命令并从 `/status`（`touch_mode`/`edge_mode`/`touch_status`）同步勾选状态。这样关控制窗、从平板端开启全屏鼠标都能正常注入手势，且全局只有 1 个 Bridge/SOURCE。触控默认关闭（`/start` 重置 `touch_requested=False`）；停止副屏自动关闭两者并恢复 XFCE 面板。
- **控制窗停止后不再自动关闭**：去掉 `stop_after` 自动 `root.destroy()`；`stopping` 时主按钮禁用并提示稍候。`_ensure_remote()` 接受 `waiting` 或 `holding` 状态。
- **右滑/下滚滚轮**：Windows 滚轮发给光标所在窗口，注入前若光标不在 VDD 内则 `SetCursorPos` 到 VDD 中心（实测从主屏移到 `(1270,2000)`）；增量按 40px 累积成 1 格 `WHEEL_DELTA=120`（跨 0.25s 清空累积），避免小碎块和反向抖动。
- 已移除易误触的「双击左竖条退出」（实测用户点击左边缘两次被误判退出）；退出走 PC 勾选、平板控制中心或悬浮球。
