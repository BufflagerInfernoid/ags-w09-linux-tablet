# cyttsp5 冷启动触控补丁

完整的现象、原因、部署与验证边界见 [../docs/touch-cyttsp5-stability.md](../docs/touch-cyttsp5-stability.md)。

| 文件 | 用途 |
|---|---|
| `cyttsp5-startup-retry-delay.patch` | 应用于 Linux 7.1.3-r1 `drivers/input/touchscreen/cyttsp5.c` 的源码补丁。 |
| `cyttsp5-patched.ko.zst` | 修补后的内核模块，SHA-256 `55c63f75…b5c86e`。 |
| `initramfs-patched.zst` | 仅适用于本机当前内核的备用 initramfs；写入前先备份原文件并核对 SHA-256。 |
| `cyttsp5-autorecover.sh` / `.service` | 开机 20 秒仍无触控设备时自动重启的 watchdog（最多连续 3 次）。 |

只针对 AGS-W09 的 Nura edge 内核 `7.1.3-msm89x7`。已确认补丁模块被加载和 2 次冷启动；多轮连续 soak 尚未完成。
