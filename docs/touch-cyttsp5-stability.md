# cyttsp5 冷启动触控失败的修复记录

**日期**：2026-12-27  
**设备**：荣耀畅玩平板 2 AGS-W09，Nura edge，内核 `7.1.3-msm89x7`  
**状态**：已部署，确认补丁模块被加载；补丁后 2 次冷启动通过，多轮连续冷启动 soak 未完成。

## 现象

冷启动后偶发触控完全失灵：`/proc/bus/input/devices` 中没有 `cyttsp5`，`xinput list` 也没有触控设备（xrandr 仍为 1280×800 right）。dmesg 的失败序列：

```text
cyttsp5 1-0024: Unsupported HID version
cyttsp5 1-0024: Error on getting HID descriptor r=-19
cyttsp5 1-0024: Error on launch app still in bootloader
cyttsp5 1-0024: Error on getting sysinfo r=-22
cyttsp5 1-0024: Fail initial startup r=-22
cyttsp5 1-0024: probe with driver cyttsp5 failed with error -22
```

失败后 `rmmod`/`modprobe` 或 sysfs 重新绑定也不行：会报 `request_irq(0)`、IRQ type mismatch 等并继续 probe 失败。当时只有重启能恢复。

## 原因分析

内核 `drivers/input/touchscreen/cyttsp5.c` 的 `cyttsp5_startup()` 里，`retry` 初值为 `CY_CORE_STARTUP_RETRY_COUNT`（10），每次失败立刻 `goto reset`，循环之间没有任何等待。`get_sysinfo_regs()` 在 `max_num_of_tch_per_refresh_cycle == 0` 时返回 `-EINVAL`；芯片从 bootloader 转到 application 模式后，这个值会短暂为 0。

对历史开机日志的统计支持这是初始化时序竞争，而不是硬件损坏：39 次成功、4 次失败；失败的 4 次都经历 8 次 sysinfo -22，而成功的启动里 sysinfo -22 出现 0–7 次（最多的成功是在第 8 次 sysinfo 后过的）。重试次数用尽刚好卡在边界上。

## 改动

1. **驱动重试补丁**（[`touch/cyttsp5-startup-retry-delay.patch`](../touch/cyttsp5-startup-retry-delay.patch)）
   - `CY_CORE_STARTUP_RETRY_COUNT`：10 → 30。
   - 在 `reset:` 后、`cyttsp5_deassert_int()` 前加 `msleep(10)`，给控制器 application 模式留出就绪时间。
   - 对 `msm89x7-mainline/linux` 的 `v7.1.3-r1` 源码构建；使用 pmaports 的 `linux-postmarketos-qcom-msm89x7` aarch64 配置，`ARCH=arm64 LLVM=1`。
   - 产物：`cyttsp5-patched.ko.zst`（6,294 B）。

2. **同时替换 initramfs 内的旧模块（关键）**
   - 起初只替换了 `/lib/modules/7.1.3-msm89x7/kernel/drivers/input/touchscreen/cyttsp5.ko.zst`，但冷启动后的 `srcversion` 仍是原版 `3A7E1C05E3A827AEB05795C`。原因是当前 initramfs 内也带了一份旧 `cyttsp5.ko.zst`（`usr/lib/modules/...`，共 430 项），启动早期它覆盖了盘上的补丁。
   - 解包 `/boot/initramfs` → 只替换这个模块 → 用 `cpio -o -H newc | zstd -19` 重打包。修补后的 initramfs 与原版解包对比，唯一的差异是 `cyttsp5.ko.zst`。
   - 仓库中的 [`touch/initramfs-patched.zst`](../touch/initramfs-patched.zst) 是本次实际写入平板的文件。**只适用于这台设备的当前内核**；保留原 initramfs，写入前校验 SHA-256。

3. **开机 watchdog（兜底）**
   - [`touch/cyttsp5-autorecover.sh`](../touch/cyttsp5-autorecover.sh) → `/usr/local/sbin/cyttsp5-autorecover`；[`touch/cyttsp5-autorecover.service`](../touch/cyttsp5-autorecover.service) → `/etc/systemd/system/`，已 enable。
   - 开机 20 秒后若仍没有 `Name="cyttsp5"` 的输入设备，计数并延时 3 秒自动重启；连续失败 3 次后不再重启（避免无限循环）。启动成功会把计数清零。这是兜底，不是根因修复。

## 验证记录

- 修入 initramfs 后重启，boot id `0cbf34e0-d713-414e-b87c-146fd7ed6c3f`：`/sys/module/cyttsp5/srcversion` = `DF172E3F46D066642DA6272`（补丁版），`/proc/bus/input/devices` 有 `cyttsp5`，`xinput` 重新出现 `cyttsp5`，xrandr 1280×800 right，CTM = `0 1 0 -1 0 1 0 0 1`。
- 这次启动的 dmesg 在 `2.2305`–`2.4120` 间出现 11 次 `Error on ...`，随后 `2.427199 input: cyttsp5 as .../input3`。原版 `retry=10` 只够 11 次尝试，第 11 次失败就会返回错误；所以这次在原版上会失败，是补丁把第 12 次尝试救回来的。
- 下一次冷启动 boot id `82a1ea0a-bcce-4497-8f4b-7f24ed024cf6`：10 次 `Error on ...`（其中 7 次 sysinfo -22）后注册成功；watchdog 服务 exit 0，failures 计数 0。
- 新模块带 out-of-tree taint（`loading out-of-tree module taints kernel` / `module verification failed ... tainting kernel`），不影响加载。
- **未完成**：12 轮连续冷启动 soak 因故中止，没有形成完整统计；上文的 39 成功 / 4 失败是修复前的历史日志统计。不能把 2 次补丁后启动当作长期稳定性结论。

## 产物与哈希

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `touch/cyttsp5-startup-retry-delay.patch` | 912 | `ffbb706e99a46f86484b83ab22fee7509776199243cbea9a5e233f1f4fbe81d0` |
| `touch/cyttsp5-patched.ko.zst` | 6,294 | `55c63f75b2c6bb4247afb9c16a4a163e2c242df4530fa606cee4473907b5c86e` |
| `touch/initramfs-patched.zst` | 13,109,586 | `dfe1b4be33228b632074b9de9ae61293d7affae75eae1c772278e66ea4905a7d` |
| 原版 initramfs（未入库，设备与本机备份均保留） | 15,411,708 | `9205926e348df32556168ff4407afa21ddd222388d3a1055367fc8cf26ce7791` |
| 原版 `cyttsp5.ko.zst`（未入库） | 9,041 | `278572e918030b39e6b9d012ec9ca2a16330216c1cb5ecbbb0471721df114720` |

## 安装摘要

1. 备份 `/boot/initramfs` 和 `/lib/modules/7.1.3-msm89x7/kernel/drivers/input/touchscreen/cyttsp5.ko.zst`。
2. 将 `cyttsp5-patched.ko.zst` 安装到上述 `/lib/modules/...` 路径并 `depmod -a`。
3. 解包原 `/boot/initramfs`，把 `usr/lib/modules/7.1.3-msm89x7/kernel/drivers/input/touchscreen/cyttsp5.ko.zst` 换成 `cyttsp5-patched.ko.zst`，原路径重新打包后原子替换 `/boot/initramfs`（或直接用仓库里的 `initramfs-patched.zst`，先比对哈希）。
4. 安装并启用 watchdog 脚本/服务，重启后看 `/sys/module/cyttsp5/srcversion` 是否为 `DF172E3F46D066642DA6272`，`dmesg | grep -E 'cyttsp5|taint'` 与 `xinput list`。**不要热 rmmod/modprobe 测试：已失败的 IRQ 不会恢复，需要重启重新 probe。**
