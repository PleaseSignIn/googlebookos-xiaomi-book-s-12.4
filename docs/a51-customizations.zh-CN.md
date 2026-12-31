# Book S 12.4 自定义改动说明（KernelSU-Next / 存储扩容 / 游戏伪装）

本文档记录本 fork 相对 `CerteKim/googlebookos-xiaomi-book-s-12.4` 的增量修改，便于上游更新后按需 rebase。

基础环境：GooglebookOS 301.R2（`CL3B.260622.301.R2` / `17068098`）、Linux `6.18.60-a51-android1+`、CerteKim 仓库 `704d9e0` 之后的 `v2026.12.23` 基线。

## 改动总览

| 文件 | 作用 |
|---|---|
| `scripts/linux/Apply-A51KsuNext.py` | 将内核树 `drivers/kernelsu` 替换为指定 KernelSU-Next 版本（默认 `v3.4.2` / `33355`）并提交 |
| `scripts/linux/Build-A51KsuKernel.sh` | 一键完成：重置内核树 → 拉取 6.18.60 → 应用补丁 → 替换 KernelSU-Next → 编译内核和模块 |
| `scripts/linux/Build-A51Kernel.sh` | 仅改 KSU 配置：启用 `CONFIG_KSU`，不再强制禁用 |
| `scripts/linux/Patch-A51Initramfs.py` | 给 `A51/initramfs.cpio.gz` 注入首次启动 `/data` 扩容钩子（可选改写 `expected-version`） |
| `scripts/windows/Extract-A51Payload.py` | 从 8 GiB 整盘镜像 GPT 中提取 Windows 安装器所需 `super/metadata/misc/userdata` |
| `configs/a51-hoyo-device-faker.toml` | Device Faker GFX 的原神/崩铁机型与 GPU 伪装配置片段 |
| `configs/a51-hoyo-game-opt.conf` | `sq2-game-opt` 的 HoYo 游戏包名配置 |

## 1. KernelSU-Next v3.4.2

背景：

- `initramfs` 里自带的 `etc/sq2-ksu/{ksud,manager-verified.apk,expected-version}` 是 KernelSU-Next `v3.4.2`（`33355`）。
- 上游 baseline 内核补丁里的 `drivers/kernelsu` 是旧版本（`33129`），直接启用 `CONFIG_KSU` 会与管理器/`ksud` 版本不匹配，管理器提示“内核需要升级”，且 `ksu-framework-boot` 的版本校验失败，导致 `/data/adb/ksud` 和模块不会自动安装。
- CerteKim 脚本的 `references/` 路径按“仓库的同级目录”解析，因此参考仓库必须放在 `<workspace>/references/googlebookos_surface_pro_x`。

做法：

1. `Apply-A51KsuNext.py` 拉取 `KernelSU-Next/KernelSU-Next` 的 `v3.4.2` 标签；
2. 把 `kernel/` 复制到内核树 `drivers/kernelsu`，写入 `KSU_VERSION_FALLBACK=33355` / `KSU_VERSION_TAG_FALLBACK=v3.4.2`；
3. 提交为内核树的一个 commit，避免补丁脚本因工作区不干净中止；
4. `Build-A51Kernel.sh` 中启用 `CONFIG_KSU`。

### 构建

目录布局（与上游脚本约定一致）：

```text
<workspace>/
  googlebookos-xiaomi-book-s-12.4/     # 本仓库
  references/googlebookos_surface_pro_x/ # lhf1a/googlebookos_surface_pro_x（main 即可，脚本会校验补丁 SHA-256）
```

安装依赖可参考 `scripts/linux/Prepare-A51BuildEnv.sh`（只需执行一次）。构建脚本本身不使用 sudo：

```bash
bash scripts/linux/Build-A51KsuKernel.sh
```

可选环境变量：`WORK`（默认 `~/work/a51`）、`OUT`（默认 `<repo>/out/ksu`）、`JOBS`。如访问 GitHub 较慢，可在执行前自行导出 `http_proxy`/`https_proxy`。

输出：

```text
out/ksu/Image-ksu
out/ksu/config-a51-ksu
out/ksu/ksu-config.txt
out/ksu/Image-ksu.sha256
```

升级 KernelSU-Next 时：

```bash
python3 scripts/linux/Apply-A51KsuNext.py --tag vX.Y.Z --version-code <code>
```

并同步更新 initramfs 里的 `ksud`、`manager-verified.apk`、`expected-version`，或使用
`Patch-A51Initramfs.py --expected-ksu-version <code>`（仅用于版本对齐的临时手段，最佳做法是让所有组件版本一致）。

### 刷入与验证

在 Windows 下挂载 `A51ESP`（只改 `A51\Image`，保留原文件备份）：

```text
A51\Image  <- out/ksu/Image-ksu
A51\Image.bak <- 原 Image
```

重启进入 Android 后：

```text
adb shell getprop ro.build.version.incremental   # 17068098
adb shell id                                     # ADB Root 开启后应为 uid=0
adb shell ls /data/adb/modules                   # zygisksu / sq2-game-opt / device_faker
```

KernelSU-Next v3.4.2 普通构建默认 `allow_shell=false`，因此裸 `adb shell su` 可能提示找不到命令。这是正常行为：在管理器“设置”中打开 **ADB Root**，或给目标 App Profile 授权；不需要为 adb root 重编内核。管理器内的 root 功能和 Zygisk 模块不受影响。

## 2. Windows 安装后 `/data` 只有约 3 GiB

原因：

- 8 GiB 整盘镜像中的 `userdata.img` 只有 3003 MiB；
- Windows 安装器把它原样写入内部大分区，但没有扩展 ext4 文件系统；
- Android 首次启动不会自动 `resize2fs`，导致设置里显示 2.8 GiB。

修复：

- 用 `Patch-A51Initramfs.py` 给 `A51/initramfs.cpio.gz` 注入一次性后台钩子：等待 `sys.boot_completed=1`，以 root 调用 Android 自带的 `/system/bin/resize2fs /dev/block/by-name/userdata`，成功后写 `/media/esp/A51-RESIZE-DONE`。
- 也可以在已有系统上手动完成等价操作（ext4 在线扩容，不清数据）。

示例（把输入替换成实际路径）：

```bash
python3 scripts/linux/Patch-A51Initramfs.py \
  old/initramfs.cpio.gz A51/initramfs-patched.cpio.gz \
  --expected-ksu-version 33355
```

把 `initramfs-patched.cpio.gz` 作为新的 `A51/initramfs.cpio.gz`，首次启动等待系统完成，查看 A51ESP 根目录的 `a51-resize.log` 与 `A51-RESIZE-DONE`，然后重启一次。之后 `df -h /data` 应显示整个分区容量。

说明：

- 原 initramfs 内本身带有 `grow-image-userdata` / `resize-userdata-partition`，但当前 Book S 的 `init` 没有调用，且需要 `SPX-IMAGE.txt`；本补丁是独立钩子，不依赖它们。
- 补丁可重复执行：检测到 `A51_RESIZE_START` 后不会重复插入。
- `A51-RESIZE-DONE` 存在时不会再次执行；重装系统会格式化 A51ESP，标记随之清空。

## 3. Windows 安装器 payload 提取

`scripts/windows/Extract-A51Payload.py` 从 8 GiB `.img` 的 GPT 中提取四个分区：

```cmd
python scripts\windows\Extract-A51Payload.py a51-googlebookos-usb-<version>.img payload
```

得到 `payload\super.img`、`metadata.img`、`misc.img`、`userdata.img`；再解压 ESP 增量包到 `payload\esp\` 并配合 `A51-DualBoot-Installer.ps1` 使用。不要把这些镜像直接写到现有分区；`super.img` 为 4096 MiB 布局，旧 3460 MiB 分区放不下。

## 4. 游戏伪装配置

`configs/a51-hoyo-device-faker.toml` 提供 Device Faker GFX v1.7.0 配置片段，追加到：

```text
/data/adb/device_faker/config/config.toml
```

包含四个包名：`com.miHoYo.Yuanshen`、`com.miHoYo.GenshinImpact`、`com.miHoYo.hkrpg`、`com.HoYoverse.hkrpgoversea`；伪装为 OnePlus 15（PLK110）+ Adreno (TM) 840 + GLES 版本，并设置 `force_denylist_unmount`、`companion_resetprop` 和启动状态属性。

修改后无需重启系统，强行停止并重新打开目标应用即可（Device Faker 热加载）。配置里的设备指纹来自公开模板仓库，仅用于兼容性测试；使用机型/GPU 伪装可能违反游戏用户协议并有账号风险，建议先用小号验证。

`configs/a51-hoyo-game-opt.conf` 把 HoYo 包名加入 `sq2-game-opt` 的 `extra_apps`，热加载后重新启动游戏生效。

## 5. 环境隐藏现状与边界

已生效（由 initramfs 的 KSU seed 自动释放）：

- `susfs_guard_lkm.ko` 加载，隐藏 `/data/adb`、模块 maps、`/proc/modules` 与 `/sys/module` 中的部分条目；
- `/proc` `hidepid`、SELinux 修改隐藏、AVC 日志伪装；
- KernelSU 设置中的“默认卸载模块”“隐藏 SELinux 修改”“AVC 日志伪装”等。

仍会暴露的点：

- 管理器包名 `com.rifsxd.ksunext` 仍在包列表中，需要 HMA-OSS / FuseHide 这类工具按目标应用隐藏；
- 非 `device_faker` 配置的应用仍读取真实 Build/机型属性；
- 硬件 KeyAttestation、Bootloader 解锁状态不会因 `custom_props` 改变；需要 OhMyKeymint / Play Integrity 配置及有效 keybox，且不保证 Strong Integrity；
- 当前内核是 KernelSU-Next v3.4.2 原版驱动，未合入内核态 SUSFS；`ksud` 报 `SUSFS operation not supported` 属预期，LKM 层 guard 已提供基础隐藏。

## 6. 上游更新后的维护建议

- 新增文件全部独立：`Apply-A51KsuNext.py`、`Build-A51KsuKernel.sh`、`Patch-A51Initramfs.py`、`Extract-A51Payload.py`、`configs/a51-*`，上游更新时通常无需改动。
- 只有 `scripts/linux/Build-A51Kernel.sh` 有一处 2 行左右的冲突点（KSU 配置），rebase 时保留“启用 KSU”即可。
- 每次上游升级后重新执行 `Build-A51KsuKernel.sh`，确认：
  - `Image-ksu` 中包含 `KernelSU-Next` 版本号；
  - `config-a51-ksu` 中 `CONFIG_KSU=y`；
  - 若上游更新了 initramfs 中的 `expected-version`，同步更新 `Apply-A51KsuNext.py` 的 `--version-code` 或使用匹配版本。
- 不要把 `out/`、`payload`、整盘镜像、固件、`config.toml` 实机日志或任何个人网络/设备信息提交到仓库。
