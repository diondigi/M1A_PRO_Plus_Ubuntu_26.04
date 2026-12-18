# 阿迈奇 M1A PRO+ 主氛围灯控制

**Ubuntu 26.04 LTS 首发版 · amd64 · AMD Ryzen AI Max+ 395**

想关闭机身上循环变色的主灯，先运行一次 `off`，看灯是否真的熄灭。重启后仍保持熄灭就可以结束。只有重启后又亮起，才需要启用开机服务。

本工具仅面向上述型号的实体主机。请先核对机身标签和处理器。其他型号即使使用相同的处理器，也可能把同一地址用于其他功能。[同款主机的实测反馈](https://github.com/PhilAnderson1/acemagic-m1a-pro-rgb/issues/1)显示，关掉主灯后，性能旋钮仍可能按档位显示红、绿或蓝色。这个程序不会改动档位、风扇、功耗或 BIOS。

## 在 Ubuntu 上关灯

将 `m1a_rgb.py` 保存到主机。用文件管理器打开它所在的文件夹，在空白处右键选择“在终端中打开”。若通过 SSH 管理主机，先切换到脚本所在目录。脚本只用 Python 3 标准库和系统工具，无需下载 Windows 压缩包、安装 Wine 或执行 pip。

首次操作前请保存正在进行的工作并退出其他灯控程序。想先查看当前值，可以运行下面这条命令。它可能加载内核模块，不写入 EC。

```bash
sudo /usr/bin/python3 -I ./m1a_rgb.py status
```

直接关灯也会执行相同的读取检查。首次请按提示输入 `M1A PRO+` 并回车。如果主机信息显示 `Default string`，请以机身铭牌为准。无法确认就按回车取消。

```bash
sudo /usr/bin/python3 -I ./m1a_rgb.py off
```

正常写入后会显示“回读通过  EC[0xFC] = 0x00（关闭）”。若当前值已经是零，程序不会重复写。等旋钮的档位提示结束，观察机身主灯。若读数是零而主灯仍循环变色，先停止操作，不要尝试其他地址，也不要启用自启。

### 需要每次开机自动关灯时

先在这台主机上执行 `off`，确认主灯熄灭后再运行下方命令。它把脚本复制到 `/usr/local/sbin/m1a-rgb`，并启用 `/etc/systemd/system/m1a-rgb-off.service`。从下一次启动起，进入 Linux 后检查一次，需要时关灯。没有常驻进程。通电至 Linux 启动之前可能亮灯，休眠唤醒或切换档位后也可能需要再运行 `off`。

```bash
sudo /usr/bin/python3 -I ./m1a_rgb.py enable
```

重启后，可用 `systemctl status m1a-rgb-off.service --no-pager` 查看服务。正常运行完毕一般显示 `active (exited)`。若失败，用 `sudo journalctl -b -u m1a-rgb-off.service --no-pager` 查看本次开机的记录。换主板或更新 BIOS 后，若识别信息改变，请重新手动验证关灯，再启用服务。

### 恢复灯效和取消自启

如果启用过自启，先在原下载目录运行 `sudo /usr/bin/python3 -I ./m1a_rgb.py disable`。这会移除服务和安装副本，保留下载的脚本与本机备份，灯光不会立刻改变。

运行 `sudo /usr/bin/python3 -I ./m1a_rgb.py restore` 恢复最近一次手动更改前记录的值。重复执行 `off` 或开机自动关灯不会覆盖这份记录。第一次操作时若原本就为零，可能没有可恢复的旧值，此时可以用 `rainbow` 开灯。

| 命令末尾参数 | 用途 | EC 灯效字节 |
| --- | --- | --- |
| `status` | 查询主机、当前值和可恢复值 | 只读 |
| `off` | 关闭主氛围灯 | `0x00` |
| `rainbow` | 打开彩虹灯效 | `0x02` |
| `breathing` | 呼吸灯效 | `0x03` |
| `cycle` | 颜色循环 | `0x04` |
| `restore` | 恢复记录的原值 | 取自本机备份 |

备份保存在 `/var/lib/m1a-rgb/state.json`，包含硬件和 BIOS 信息摘要、关灯检查标志以及有更改时记录的原值。备份仅供本机使用。若要彻底清除，取消自启并完成恢复后，可自行删除这个文件、空的 `/var/lib/m1a-rgb` 目录和下载的脚本。运行锁位于 `/run/m1a-rgb.lock`，重启后自动清理。程序不修改开机模块参数，不会自动卸载已加载的模块。

## 出错时如何判断

| 看到的现象 | 处理方法 |
| --- | --- |
| 处理器不匹配、虚拟化环境或无法读取主板信息 | 核实是否为 Ryzen AI Max+ 395 版，直接在主机的 Ubuntu 系统上运行。不要删掉检查。 |
| 找不到 `ec_sys` 模块 | 执行 `uname -r` 和 `modinfo -F filename ec_sys`。检查 `grep CONFIG_ACPI_EC_DEBUGFS /boot/config-$(uname -r)`。若为 `=m`，再核对当前内核对应的 `linux-modules-$(uname -r)` 是否安装完整。 |
| 找不到 `/sys/kernel/debug/ec/ec0/io` | 若未挂载 debugfs 且系统策略允许，可运行 `sudo systemctl start sys-kernel-debug.mount` 后重试 `status`。若仍无接口，停止操作，可能是固件未向系统提供 ACPI EC。 |
| 内核锁定或权限被拒绝 | 核查是否使用了 sudo。运行 `cat /sys/kernel/security/lockdown`，方括号内是当前状态。程序在 integrity 或 confidentiality 下拒绝更改。无需为灯效降低安全设置。 |
| 起始写开关为 Y | 有其他程序或模块配置在启用 EC 写入。请先检查冲突。本工具不会接管其设置。 |
| 数值大于 4、数值不稳定、回读失败 | 保留终端输出，停止写入。若刚转过旋钮，可等提示结束后只查 `status`。不要反复写或扫描别的寄存器。 |
| 主灯已灭，旋钮还显示固定颜色 | 属于已有同型号反馈的现象。当前软件包没有提供可确认的独立旋钮关灯指令。 |

## 上传的 Windows 包是如何工作的

外层压缩包共有 121 个条目，包括一个含 120 个条目的 `AM08.zip`。除内层压缩包本身外，两套同名文件中，仅 `LightEffectControl.exe` 的 ZIP 校验值不同。外层版本为 2.0.0.1，内层为 2.0.0.0。程序为 x86-64 Windows PE，界面由 Qt 5、皮肤和翻译资源构成。两版的 `inpoutx64.dll` 完全相同。分析采用静态反汇编和资源检查，未运行这些 Windows 文件。

主程序通过 Qt 的动态库接口加载 `inpoutx64`，解析 `Inp32` 和 `Out32`。命令与状态端口为 `0x66`，数据端口为 `0x62`。程序检查输入、输出缓冲区标志，使用 ACPI EC 的 `0x80` 读命令和 `0x81` 写命令。灯效由 EC 空间偏移 `0xFC` 的一个字节控制。**0xFC 是控制器内部的偏移，不能当作 Linux 的 I/O 端口号。**

| 反汇编证据 | 外层 2.0.0.1 中的作用 |
| --- | --- |
| `0x401760` 与 `0x4018C0` | 单字节 EC 读写函数。两个版本中地址一致。 |
| `0x405360` 附近的 Qt 槽分发 | 按槽序号绑定彩虹、呼吸、颜色循环和总开关。 |
| `0x4034BB`、`0x40355B`、`0x4035FB` | 分别调用写函数，偏移为 `0xFC`，值为 2、3、4。 |
| `0x4036EF` 至 `0x4036F6` | 关灯路径把值清零，指定偏移 `0xFC` 并调用写函数。内层在 `0x402594` 处有相同调用。 |
| `0x40396D` 与 `0x4030E0` 附近 | 外层启动和定时检查都把读到的 1 映射为 2。界面没有独立的模式 1 按钮。Linux 工具仅在恢复原值时允许写回原先读到的 1。 |
| `0x403000` 与 `0x403D3E` 附近 | 外层设置 500 毫秒定时器，读取 `0xD4` 以显示档位，并隔次检查和按需重设灯效。未发现向 `0xD4` 写入的调用。 |

### Linux 版的实现边界

Ubuntu 26.04 LTS 首发版使用 Linux 7.0。脚本不要求 26.04.1，也不依赖特定内核小版本。它通过内核 `ec_sys` 接口在 `/sys/kernel/debug/ec/ec0/io` 的十进制偏移 252 处读写一个字节，不直接访问硬件端口，不访问 `0xD4`。是否可以使用，最终取决于当前内核、固件、debugfs 和安全策略。

程序检查 CPU 和主板信息，首次操作需要用户核对铭牌。读数范围只是异常检查，无法单独证明板型。程序连续两次读数一致才继续，写前再核对，使用进程锁，写入时短暂打开 `ec_sys` 全局写开关，随后关闭并核验开关，最后回读灯效。它不会反复重写覆盖固件行为。强制杀死进程或系统崩溃仍可能中断清理，遇到写开关未恢复的警告请停止操作并重启。

本工具用 Python 3.12 和 3.13 在 Debian 环境分别通过了 21 项模拟测试，覆盖读写范围、重复关灯、恢复、写入失败、回读不符、中断、错误机型和开机服务等。服务启用与移除也在隔离目录中用 systemctl 验证过。未在用户的主机或 Ubuntu 26.04 实机上测试，未实测该机休眠唤醒、断电保存或全部灯效。

### 资料与校验

[Ubuntu 26.04 首发说明](https://documentation.ubuntu.com/release-notes/26.04/changes-since-previous-interim/) · [Ubuntu 内核模块打包说明](https://ubuntu.com/kernel/docs/reference/ubuntu-kernel-source-packaging/) · [ACPI EC 规范第 12 章](https://uefi.org/specs/ACPI/6.6/12_Embedded_Controller_Interface_Specification.html) · [Linux ec_sys 源码](https://codebrowser.dev/linux/linux/drivers/acpi/ec_sys.c.html)

[同型号 Linux 项目](https://github.com/PhilAnderson1/acemagic-m1a-pro-rgb)的[实现说明](https://github.com/PhilAnderson1/acemagic-m1a-pro-rgb/blob/main/install-acemagic-rgb.sh)以另一套厂商程序为依据，也使用 `0xFC`。该项目作者注明实测过关闭和恢复彩虹两项。上传包的模式对应关系以上面的实际按钮调用为准。

| 文件 | SHA-256 |
| --- | --- |
| 用户上传的 ZIP | `4a50bce1a5d1c5c82856bfe742fe21bb0deb8b70733f0b255af050a1846389c1` |
| 外层主程序 | `af17aba19d14b35f6d378d45ad2b77645692cd01ffa6341a9935c4733fa35a83` |
| 内层主程序 | `3833c0cafb02ab6b73046adf134be878153c56551b068adb001c53509212106a` |
| Linux 脚本 | `99c92586ee5ca367397e05f9bc526c4cd2b971f51838dbb6209d877deb505d6c` |
