
# 荣耀畅玩平板2 (AGS-W09) → Nura Linux 便携副屏

**2026-12-31 · r5 进展**　[最新交接 Prompt](docs/交接Prompt-20261231-r5.md) · [实机验收](docs/实机验收-20261231-r4.md) · [副屏技术记录](docs/交接-20261231-r4.md) · [早期部署说明](v2/README.md)

| 模式 | 入口与用途 | 已验证范围 |
|---|---|---|
| USB 副屏 | 按需连接 Windows 扩展屏，支持触控、边缘手势和内嵌键盘 | 1280×800 约 60 FPS，手动断开移除虚拟屏，意外拔插恢复 |
| 电脑监看 | 平板控制中心 → 电脑监看 | 用户确认数据正常，独立桌面入口待做 |
| 全屏键盘 | 断开副屏后，保持电脑代理运行，点击平板桌面“全屏键盘” | 无需虚拟屏，实测数字、退格、Ctrl+A、数字页及模拟中继断线退出 |

副屏键盘仅向副屏前台窗口输入。**独立全屏键盘会控制电脑当前前台窗口**，请先确认目标，使用后点右上角退出。它支持 F1–F12、媒体控制、组合键提示和快捷操作。独立模式的中文输入和全部快捷键尚未逐项验证。

独立键盘需同步更新 Windows 的 [代理](v2/usb_display_agent.py)，在两端 v2 目录部署 [键盘程序](v2/pc_keyboard.py)，并将[桌面入口](v2/pc-keyboard.desktop)放到平板桌面并设置可执行。现有自动发布脚本尚未包含新增键盘文件。请只在受信任的 USB 链路上使用，限制控制服务的网络访问。

现在可在平板控制中心打开全屏电脑监看，或按需连接 USB 副屏。Windows 采集停滞时会尝试切换到 Windows Graphics Capture。以下原有阶段记录保留作对照。

![平板全屏电脑监看](docs/ags-monitor.png)

![Nura XFCE 桌面，1280×800 横屏](docs/nura-xfce-1280x800.png)

把一台闲置的荣耀畅玩平板2（AGS-W09，9.6 英寸 1280×800，骁龙425，3GB RAM / 32GB eMMC，原厂 Android 7.0 + EMUI 5.1.3）改造成了一台运行 **Nura Linux** 的小电脑，并通过 **USB-C 数据线** 作为 Windows 的 **1280×800@60fps 扩展显示器**。

> 这是截至 2026-12-27 的成果归档，不是可一键复现的安装包。详细对比数据见 [60fps 测试记录](docs/60fps-test-record.md)。
>
> **2026-12-27 更新：** v1 的 60fps 链路上已新增 v2 控制层与双端启动器（平板 GTK 窗口、Windows 控制窗、平板常驻接收、自动重连与布局管理），并补上方向切换重连、单指触控回传和 `view_fast` 低延迟变体。代码与部署位置见 [v2/README.md](v2/README.md)，验证进度和未完成项以该文为准。v1 的 60fps 测量不受影响。

> **2026-12-27 晚更新：** 已部署 `cyttsp5` 触控冷启动修复：重试预算 10→30 并加 10 ms 等待，同步修入 initramfs，另有开机 watchdog 兜底。详见 [docs/touch-cyttsp5-stability.md](docs/touch-cyttsp5-stability.md)。补丁后 2 次启动已确认，多轮连续冷启动 soak 未完成。
>
> **2026-12-28 规划（尚未实施）：** 交互、统一控制中心、性能、开机顺序、深色主题与电池管理的 [体验优化路线图](docs/optimization-roadmap.md)。本轮只记录方案、验收与优先级，未改设备设置。

## 当前能做什么

- **独立启动 Linux 桌面**：Nura edge（原 postmarketOS），内核 `7.1.3-msm89x7`，XFCE + X11 + LightDM 自动登录，1280×800 横屏。
- **触控可用**：四角校准通过，登录后自动应用旋转与触摸坐标矩阵；冷启动 probe 失败已加 `cyttsp5` 重试补丁和 watchdog（[修复记录](docs/touch-cyttsp5-stability.md)）。
- **USB 有线副屏**：Windows 增加 1280×800@60Hz 扩展显示器；RTX 4060 用 NVENC 编码，平板用高通 Venus 硬解 + GPU 零拷贝显示（v1 实测）。v2 加上了双端一键启动与常驻控制层，并支持方向切换、单指触摸回传和低延迟播放；进度见 [v2/README.md](v2/README.md)。
- **电源键已适配**：短按熄屏/亮屏；长按约 1 秒打开 XFCE 电源菜单。
- **USB-C 改装可用**：原 Micro-USB 尾插改成 Type-C 转接尾插，当前插头朝向下的数据传输、USB NCM 网络和副屏输出均已验证。
- **底层备份完整**：原厂 61 个分区 + 2 份 GPT 共 63 项，6,080,249,856 字节，SHA-256 全部匹配。

## 关键实测数据

| 项目 | 结果 |
|---|---|
| 目标 / 输出 | 1280×800 @ 60 Hz；真实 Windows 扩展桌面流 **59.85 fps** |
| 真实 Windows 扩展桌面，60 秒 | **3591/3591** 帧，59.85 fps；平均码率 4.93 Mbps |
| 平板负载（真实桌面流） | 整机 CPU 均值 **10%**；CPU / GPU 峰值温度 48 / 47°C |
| 合成测试流（Venus DRM PRIME） | 3600/3600 帧，60.118 秒；CPU 均值 13.06% / 峰值 30.5%；CPU 核、CPU 集群、GPU、电池峰值 44 / 46 / 49 / 29°C |
| 优化轨迹 | FFplay 10.9 fps → FFplay OpenGL ES 29.6 fps @30 → 关闭 XFCE 合成 37.1 fps @60 → 自写 Venus 零拷贝管线约 60 fps |

**测量口径**：以上 fps 为 Windows 采集/发送端与平板显示程序的提交帧统计，属于软件计数；没有独立测过 LCD 面板的实际刷新次数，也没有测端到端延迟。

## 技术路线

### 1. 原厂 Android 阶段（已归档）

换 Linux 前，在原厂 Android 7.0 上还完成过：

- `spacedesk` USB 扩展屏可用；
- PhoneBox 平板端 0.11.2 / 电脑端 0.11.3：把系统 WebView 从 64 升级到 119.0.6045.194 后，中文面板实机运行成功；
- 面板有 CPU / GPU / 内存 / 网络监控；除原有 DS 用量页外，新增 MiniMax Code 积分自动刷新（约 3 分钟）、DeepSeek 余额 + 最近未归档会话；网易云音乐播放进度通过 BetterNCM 1.3.4 + InfLink-rs 3.4.0 读取；
- 桌面「平板切换」快捷方式修好了路径，能把电脑端 PhoneBox 移到副屏全屏并设置 135% 字体。

这些随「彻底换 Linux」的决定不再作为主线，只留作阶段记录。

### 2. 刷机与备份（不可逆步骤）

- 通过 **EDL 9008 / Firehose** 备份原厂 **61 个 GPT 分区 + 2 份 GPT**，共 **63 个文件 / 6,080,249,856 字节（5.66 GiB）**；SHA-256 全量比对通过；
- 写入 20 个工程 bootloader 分区；对照 aboot 源码定位解锁检查后，将 `config` 分区的**最后 1 字节**从 `0x00` 改为 `0x01`；
- 定制并刷入 `lk2nd`（msm8952 / agassi）；将 **Nura rootfs `qcom-msm89x7.img`（2,393,899,008 字节）** 写入 userdata，并把 lk2nd 持久化在 boot 分区前 512 KiB；
- 原厂系统已不再使用。**写工程 bootloader 和原厂 bootloader 替换是不可逆的**；本仓库只是总结，不是可照抄的刷机教程。

### 3. Nura Linux 基础适配

- **系统**：Nura edge，内核 `7.1.3-msm89x7`，aarch64；XFCE4 + X11 + LightDM 自动登录。
- **屏幕**：DSI 面板原生 800×1280 竖屏，`xrandr --rotate right` 转成 1280×800。
- **触控**：`cyttsp5` 使用 `Coordinate Transformation Matrix = 0 1 0 -1 0 1 0 0 1`，四角准确。
- **持久化**：旋转、输入矩阵、重启 `xfdesktop`（解决旋转后壁纸只画 800 宽）写入登录后自动启动，重启后仍生效。
- **已安装**：Firefox 162、xinput、xdotool；USB NCM + SSH 可用；Wi-Fi 已连接。
- **触控冷启动修复**：`cyttsp5` 重试预算 10→30、reset 前加 10 ms 等待，并同步写入 initramfs（[记录](docs/touch-cyttsp5-stability.md)）；无 RTC，系统时间会回退。

### 4. 硬件改动

- **Micro-USB → Type-C**：手工拆焊原尾插，换成 Type-C 转接尾插。原 ID 焊盘脱落，不影响设备模式（外设模式不需要 ID）。当前插头方向下数据、USB NCM 和副屏已验证；**充电和翻面方向尚未验证**。
- **电源键**：短按亮屏/熄屏；长按约 1 秒弹 XFCE 电源菜单，实测正常。
- **屏幕**：摔落后出现过黑屏和周期性闪烁，后来恢复显示；亮屏瞬间仍有轻微闪烁，暂未处理。本对话没有记录更换屏幕总成。
- 骁龙 425/GPU 超频、4GB RAM + 64~128GB eMMC 升级目前只是调研，**没有实施**。

### 5. 60fps USB 有线副屏（核心成果）

> 下面是 v1 的性能链路与成绩。v2 控制层/启动器见 [v2/README.md](v2/README.md)，没有改 `view.c` 的 Venus 硬解显示路径。

```text
Windows
  ├─ 2560×1600 主屏（保持主屏不动）
  └─ MTT Virtual Display Driver 1280×800@60，位于主屏右侧（扩展屏）
        → DXGI Desktop Duplication / ffmpeg ddagrab（output_idx=1）
        → h264_nvenc（RTX 4060，Baseline，无 B 帧，60fps，约 5 Mbps）
        → 裸 H.264 over TCP :18944 → USB NCM

平板（Nura Linux）
  → live.py 接收
  → qcom-venus / V4L2（/dev/video1）硬解
  → DRM PRIME NV12 双平面单对象 → DMA-BUF 零拷贝
  → EGL 外部纹理 → Adreno GPU → DSI 1280×800 横屏显示
```

- Windows 端 `usb-live.py` 是 DPI-aware 的：**不把虚拟屏设为主屏**；VDD 已启用时复用，未启用才临时启用；保存初始显示布局，异常/退出时回滚。
- 平板端用从 `jc-kynesim/rpi-ffmpeg` 隔离构建的 FFmpeg（commit `3d2e4f437aa9b4895de92d1175e3bd2a525d1df1`，位于 `~/venus60/native`），自写 `~/venus60/view.c`、`monitor.py`、`nc.py`。
- 测试时临时关闭 XFCE 合成器，测完恢复。禁止软件回退，保留 X11 横屏与垂直同步。
- v1 已验证的本机入口是 `usb-live.py`（备份在 `backup-v1-20261227`）；按 `Q` 退出并恢复布局。**目前尚是开发机脚本，未整理成通用发行版**。2026-12-27 起 `USB-Display.cmd` 已改指向 v2 的 `usb_display_ctl.py`；v2 端到端尚待解锁后的 Windows 上验收，回退 v1 可从备份恢复 `USB-Display.cmd`。

## 目前未完成 / 限制

- 插线自动感应（插线即起、拔线自动恢复）未做；v2 已实现“连数据线时任意一端点击启动器即可连上”（[v2/README.md](v2/README.md)），验证进度见该文。
- 单指触摸回传电脑已作为 v2 的「平板触控」选项实现（默认关闭，不支持多点／手势）。
- Linux 上的 PhoneBox / 监控面板未完成（旧 WebView 路线已经放弃）。
- 端到端延迟、整机功耗、真实面板刷新率未独立测量。
- `cyttsp5` 冷启动修复已确认补丁模块加载和 2 次启动，连续多轮 soak 未完成；亮屏轻闪；Type-C 充电与反插未验证。
- 工程 bootloader / unlock 机制与 c233 固件的限制仍有历史风险；请保留整机备份。

## 仓库内容

| 文件 | 内容 |
|---|---|
| `README.md` | 本总结 |
| [docs/60fps-test-record.md](docs/60fps-test-record.md) | 各阶段 FFplay/mpv/自写 Venus 管线的完整测试表格与硬件链路细节 |
| [docs/nura-xfce-1280x800.png](docs/nura-xfce-1280x800.png) | Nura 的 XFCE 横屏桌面截图 |
| [v2/README.md](v2/README.md) | v2 控制服务、平板常驻接收器/GTK 启动器、Windows 控制窗、systemd/.desktop 模板与验证状态 |
| [docs/v2-tablet-launcher.png](docs/v2-tablet-launcher.png) | 平板端「USB 副屏」启动器截图 |
| [docs/touch-cyttsp5-stability.md](docs/touch-cyttsp5-stability.md) | cyttsp5 冷启动触控修复：现象、补丁、initramfs 替换、watchdog 与验证边界 |
| [touch/](touch/) | 可复现补丁、修补后的 cyttsp5 模块、备用 initramfs 与 watchdog 脚本 |
| [docs/optimization-roadmap.md](docs/optimization-roadmap.md) | 尚未实施的体验优化路线图：7 项需求、统一控制层、性能、电池取证、额外想法与验收门槛 |
| [docs/交接-20261231-r3.md](docs/交接-20261231-r3.md) | 最新交接：第三轮延迟优化改动归属、真机测试结论、下一轮待办与部署回滚方法 |
| [docs/测试记录-20261231-回退版r2.md](docs/测试记录-20261231-回退版r2.md) | 回退版 r2 真机逐项测试结果、缺陷清单（根因判定）与新需求 |
| [docs/perf05_latency.md](docs/perf05_latency.md) | 鼠标/触控延迟根因定位：回退 dc0a9f4 并改用双线程最新帧渲染（静态中位延迟 265–274→133 ms） |

v1 部分主要是文字档案；v2 目录新增了可部署的源码与模板。原厂分区备份、rootfs 镜像、VDD 安装包、旧 Android APK 等仍在开发机上，**没有上传到这里**。

## 参考 / 上游

- [PhoneBox](https://github.com/ersinkoc/phonebox)
- [lk2nd](https://github.com/msm8916-mainline/lk2nd)
- [Virtual-Display-Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver)
- [jc-kynesim/rpi-ffmpeg](https://github.com/jc-kynesim/rpi-ffmpeg)
- [FFmpeg](https://ffmpeg.org)
- [postmarketOS](https://postmarketos.org)

本次整理依据 [2026-12-27 的 ChatGPT 分享对话](https://chatgpt.com/s/cx_6b30da88a8008191a719efea40ba3810) 及开发机上的交接文档、实测日志。
