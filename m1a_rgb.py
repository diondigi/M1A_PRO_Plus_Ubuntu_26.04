#!/usr/bin/python3 -I
# m1a-rgb | ACEMAGIC M1A PRO+ | tool v1
"""阿迈奇 M1A PRO+（Ryzen AI Max+ 395）主氛围灯工具，面向 Ubuntu 26.04 amd64。

在脚本所在目录运行 sudo /usr/bin/python3 -I ./m1a_rgb.py off
status 仅查询。off 关闭主灯。restore 恢复上次手动修改前的值。
rainbow、breathing、cycle 分别选择彩虹、呼吸、颜色循环。
目视确认主灯已关后用 enable 开启每次开机关灯，用 disable 移除自启。
本工具不控制旋钮、散热或功耗。无网络请求，无通用 EC 写入命令。
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time

REGISTER = 0xFC
# 依据上传包 LightEffectControl.exe 2.0.0.1 和 2.0.0.0 的按钮处理函数。
# 0x01 在 2.0.0.1 界面初始化时按 0x02 显示，只允许从本机备份恢复。
MODES = {"off": 0, "rainbow": 2, "breathing": 3, "cycle": 4}
LABELS = ("关闭", "0x01（原程序按彩虹显示）", "彩虹", "呼吸", "颜色循环")
EC = Path("/sys/kernel/debug/ec/ec0/io")
GATE = Path("/sys/module/ec_sys/parameters/write_support")
DMI = Path("/sys/class/dmi/id")
LOCKDOWN = Path("/sys/kernel/security/lockdown")
LOCK = Path("/run/m1a-rgb.lock")
STATE = Path("/var/lib/m1a-rgb/state.json")
PROGRAM = Path("/usr/local/sbin/m1a-rgb")
UNIT = Path("/etc/systemd/system/m1a-rgb-off.service")
SYSTEMD = Path("/run/systemd/system")
OTHER_UNIT = UNIT.with_name("acemagic-rgb.service")
SERVICE = """# m1a-rgb | ACEMAGIC M1A PRO+ | tool v1
[Unit]
Description=Turn off ACEMAGIC M1A PRO+ ambient LEDs
Requires=sys-kernel-debug.mount
After=sys-kernel-debug.mount systemd-modules-load.service

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/sbin/m1a-rgb boot-off
RemainAfterExit=yes
TimeoutStartSec=25
NoNewPrivileges=yes
ProtectHome=yes
PrivateTmp=yes
UMask=0077

[Install]
WantedBy=multi-user.target
"""
MARK = b"# m1a-rgb | ACEMAGIC M1A PRO+ | tool v1"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8",
       "SYSTEMD_PAGER": "cat"}


class Stop(Exception):
    pass


def read_text(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def run(*argv):
    p = subprocess.run(argv, env=ENV, stdin=subprocess.DEVNULL,
                       capture_output=True, encoding="utf-8", errors="replace",
                       timeout=15, check=False)
    if p.returncode:
        raise Stop(f"{argv[0]} 执行失败。{p.stderr.strip() or p.stdout.strip()}")


def identify():
    cpuinfo = read_text(Path("/proc/cpuinfo")).split("\n\n", 1)[0]
    cpu = ""
    for line in cpuinfo.splitlines():
        k, _, value = line.partition(":")
        if k.strip() == "model name":
            cpu = value.strip()
            break
    fields = [read_text(DMI / name) for name in
              ("sys_vendor", "product_name", "board_vendor", "board_name",
               "bios_version", "bios_date")]
    try:
        system = platform.freedesktop_os_release()["PRETTY_NAME"]
    except (OSError, KeyError):
        system = platform.system()
    print(system, "|", platform.release(), "|", platform.machine())
    print("处理器", cpu or "未知")
    print("整机 / 主板 / BIOS", " | ".join(x or "未知" for x in fields))
    if (platform.system() != "Linux" or platform.machine() != "x86_64" or
            not re.search(r"\bAMD\s+Ryzen\s+AI\s+Max\s*\+\s*395\b", cpu, re.I)):
        raise Stop("仅支持 AMD Ryzen AI Max+ 395 版 M1A PRO+ 的 Linux amd64 实机。未访问 EC。")
    if re.search(r"\bhypervisor\b", cpuinfo) or Path("/run/systemd/container").exists():
        raise Stop("检测到虚拟化环境，请直接在主机系统上操作。")
    if not any(fields):
        raise Stop("无法读取主板信息，已停止。")
    lockdown = read_text(LOCKDOWN)
    print("内核锁定状态", lockdown or "未提供")
    # 存储摘要，避免把 BIOS 更新前的授权或灯效带到另一种固件上。
    key = hashlib.sha256("\0".join([cpu, *fields]).encode()).hexdigest()
    return key, bool(re.search(r"\[(integrity|confidentiality)\]", lockdown))


def load_state(key):
    if STATE.exists():
        if STATE.is_symlink() or STATE.stat().st_uid != os.geteuid() or STATE.stat().st_mode & 0o022:
            raise Stop("本机记录的归属或权限异常。")
        data = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise Stop("本机记录格式错误。")
        if data.get("key") == key:
            return data
        print("硬件或 BIOS 信息有变化，旧记录不再适用。")
    return {}


def atomic_save(path, blob, mode):
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    parent = path.parent.stat()
    if parent.st_uid != os.geteuid() or parent.st_mode & 0o022 or path.is_symlink():
        raise Stop(f"请检查目录权限及软链接 {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(blob)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def save_state(data):
    atomic_save(STATE, (json.dumps(data) + "\n").encode(), 0o600)


def prepare_ec(locked):
    if not GATE.exists():
        try:
            # 无参数加载时内核默认关闭写入。锁定环境中不主动设置硬件参数。
            if locked:
                run("modprobe", "ec_sys")
            else:
                run("modprobe", "ec_sys", "write_support=0")
        except (Stop, OSError) as err:
            raise Stop(f"未能加载 ec_sys。{err}\n请检查 modinfo ec_sys 和当前内核的 linux-modules 软件包。") from err
    if not EC.exists():
        mounted = any(" /sys/kernel/debug " in s and " - debugfs " in s
                      for s in read_text(Path("/proc/self/mountinfo")).splitlines())
        hint = ("未发现可用的 ACPI EC。请检查内核或固件支持，勿直接写端口。" if mounted
                else "请检查 debugfs，可运行 sudo systemctl start sys-kernel-debug.mount 后重试。")
        raise Stop(f"找不到 {EC}。{hint}")
    if (EC.parent.parent / "ec1").exists():
        raise Stop("发现多个 EC，无法确定灯控所在的控制器。")
    print("ec_sys 写开关", read_text(GATE) or "未知")


def sample(fd):
    # 严格按一个字节读取，禁用用户态预读。
    raw = os.pread(fd, 1, REGISTER)
    if len(raw) != 1:
        raise Stop("EC 读取长度异常。")
    if raw[0] >= len(LABELS):
        raise Stop(f"EC[0xFC] 为未知值 0x{raw[0]:02X}，停止操作。请勿尝试其他地址。")
    return raw[0]


def current():
    fd = os.open(EC, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        value = sample(fd)
        time.sleep(0.05)
        if sample(fd) != value:
            raise Stop("灯效值正在变化，请等旋钮档位提示结束后重试。")
        return value
    finally:
        os.close(fd)


def gate(value):
    with GATE.open("wb", buffering=0) as f:
        if f.write(value + b"\n") != 2:
            raise Stop("写开关操作未完成。")
    if GATE.read_bytes().strip() != value:
        raise Stop("写开关状态未通过校验。")


def change(before, target, backup):
    if type(target) is not int or target not in range(5):
        raise Stop("灯效值无效。")
    fd = os.open(EC, os.O_RDWR | os.O_NOFOLLOW)
    try:
        if GATE.read_bytes().strip() != b"N":
            raise Stop("EC 写开关未关闭，可能有其他控制程序在用，请先检查。")
        if sample(fd) != before:
            raise Stop("灯效状态已改变，未写入。")
        if backup is not None:
            save_state(backup)
            print(f"已记录修改前的 0x{before:02X}，可用 restore 恢复。", flush=True)
            if sample(fd) != before or GATE.read_bytes().strip() != b"N":
                raise Stop("准备期间 EC 状态发生改变，未写入。")
        oldmask = signal.pthread_sigmask(signal.SIG_BLOCK,
                                         {signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT})
        try:
            try:
                gate(b"Y")
                if os.pwrite(fd, bytes([target]), REGISTER) != 1:
                    raise Stop("未完成单字节写入。")
            finally:
                # 先关闭全局写入，再做灯效回读。失败时不再写 EC。
                if read_text(GATE) != "N":
                    try:
                        gate(b"N")
                    except (OSError, Stop) as err:
                        raise Stop("警告！未能确认 EC 写开关已关闭。请检查 write_support 并重启。") from err
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, oldmask)
        time.sleep(0.15)
        got = sample(fd)
        if got != target:
            raise Stop(f"请求 0x{target:02X}，回读 0x{got:02X}。没有重试，请核对主机与固件。")
        print(f"回读通过  EC[0xFC] = 0x{got:02X}（{LABELS[got]}）")
    finally:
        os.close(fd)


def boot_service(enable):
    if not SYSTEMD.is_dir():
        raise Stop("当前未运行 systemd，无法更改自启。")
    for p in (PROGRAM, UNIT):
        if p.is_symlink() or (p.exists() and
                (not p.is_file() or MARK not in p.read_bytes()[:120])):
            raise Stop(f"{p} 已被其他文件占用，请人工检查。")
    if enable:
        if OTHER_UNIT.exists():
            raise Stop("检测到其他灯控服务 acemagic-rgb，请避免同时启用。")
        src = Path(__file__).read_bytes()
        if MARK not in src[:120]:
            raise Stop("找不到完整的脚本文件。")
        atomic_save(PROGRAM, src, 0o755)
        atomic_save(UNIT, SERVICE.encode(), 0o644)
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", UNIT.name)
        print("已启用开机自动关灯。每次启动只检查一次，不会常驻。")
    else:
        if UNIT.exists():
            run("systemctl", "disable", "--now", UNIT.name)
            UNIT.unlink()
        PROGRAM.unlink(missing_ok=True)
        run("systemctl", "daemon-reload")
        print("已移除自启和安装副本。当前灯效不变，仍可用下载的脚本执行 restore。")


def confirmed():
    if not sys.stdin.isatty():
        raise Stop("首次写入需要在终端确认机身型号。")
    print("不同主板的 EC 地址可能有其他用途。请先核对机身铭牌。")
    reply = input("仅当本机是阿迈奇 M1A PRO+ 时输入 M1A PRO+ 并回车，其他输入取消  ")
    if re.sub(r"\s+", "", reply).upper() != "M1APRO+":
        raise Stop("已取消，未写入 EC。")


def execute(action):
    if action == "disable":
        boot_service(False)
        return
    key, locked = identify()
    data = load_state(key)
    boot = action == "boot-off"
    if boot and not (data.get("tested_off") is True and Path(__file__).resolve() == PROGRAM):
        raise Stop("没有匹配当前硬件及 BIOS 的关灯记录，请先手动运行 off。")
    if action != "status" and locked:
        raise Stop("内核锁定中，已停止。请勿绕过安全策略直接访问 EC。")
    prepare_ec(locked)
    if action != "status" and read_text(GATE) != "N":
        raise Stop("EC 写开关未处于关闭状态，可能有其他程序在用。未改动原设置。")
    before = current()
    print(f"当前值  EC[0xFC] = 0x{before:02X}（{LABELS[before]}）")
    prev = data.get("previous")
    if prev is not None and (type(prev) is not int or prev not in range(5)):
        raise Stop("本机记录中的灯效值异常。")
    if action == "status":
        if prev is not None:
            print(f"可恢复  0x{prev:02X}（{LABELS[prev]}）")
        print("只读检查结束，未写入 EC。")
        return
    if action == "enable":
        if before != 0 or data.get("tested_off") is not True:
            raise Stop("请先手动运行 off 并目视确认主氛围灯已熄灭。")
        boot_service(True)
        return
    if action == "restore":
        if prev is None:
            raise Stop("没有可恢复的原值。如需打开彩虹灯，请运行 rainbow。")
        target = prev
    else:
        target = 0 if boot else MODES[action]
    if not boot and not data:
        confirmed()
        data = {"key": key}
    if before == target:
        print("当前值已符合要求，未写入 EC。")
    else:
        backup = None
        if not boot and action != "restore":
            # 在写 EC 前保存原值。开机自动关灯及重复关灯不得覆盖备份。
            data["previous"] = before
            backup = data
        change(before, target, backup)
    if action == "off":
        data["tested_off"] = True
        save_state(data)
    elif not boot and target != 0 and UNIT.exists():
        print("开机关灯服务仍已安装。若要取消，请执行 disable。")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", nargs="?", default="status",
                        choices=["status", *MODES, "restore", "enable", "disable", "boot-off"],
                        help="默认 status，boot-off 由开机服务内部使用。")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise Stop(f"请在脚本目录中使用 sudo /usr/bin/python3 -I ./{Path(__file__).name} {args.action}")
    os.umask(0o022)
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_uid != 0:
            raise Stop("锁文件无效。")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as err:
            raise Stop("另一个灯控命令正在执行。") from err
        execute(args.action)
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("操作已中断，可用 status 复查。")
    except (Stop, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print("停止操作。", exc, file=sys.stderr)
        if isinstance(exc, PermissionError):
            print("请核对 sudo 权限、内核锁定状态和 debugfs 访问限制。", file=sys.stderr)
        sys.exit(1)
