#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2026-present ROCKNIX (https://github.com/ROCKNIX)
"""FrabbitOS 设备树（DTB）选择器：修改启动分区 extlinux.conf 中的 FDT 行。"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from typing import List, Optional, Tuple

TITLE = "FrabbitOS DTB 选择器"
TARGET_NAME = "RK356X · RK3566-Specific"

ALL_DEVICES: List[Tuple[str, str]] = [
    ("泡机堂 Powkiddy X55", "device_trees/rk3566-powkiddy-x55.dtb"),
    ("泡机堂 Powkiddy X35S", "device_trees/rk3566-powkiddy-x35s.dtb"),
    ("泡机堂 Powkiddy X35H", "device_trees/rk3566-powkiddy-x35h.dtb"),
    ("GameMT E5Plus", "device_trees/rk3566-gamemt-e5p.dtb"),
    ("Diium D50Plus", "device_trees/rk3566-diium-d50plus.dtb"),
    ("GameMT E6Plus", "device_trees/rk3566-gamemt-e6p.dtb"),
    ("MINILOONG Pocket1", "device_trees/rk3566-miniloong.dtb"),
    ("Miyoo Flip", "device_trees/rk3566-miyoo-flip.dtb"),
    ("Coolboy H9", "device_trees/rk3566-coolboy-h9.dtb"),
    ("Radxa ZERO 3W", "device_trees/rk3566-radxa-zero-3w.dtb"),
]


# ---------------------------------------------------------------- 控制台基础

def _setup_console() -> None:
    """Windows 控制台切到 UTF-8，让中文、方框字符和 ANSI 颜色都能正常显示。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleCP(65001)
    except Exception:
        pass
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        os.system("")
    except Exception:
        pass


def _supports_unicode() -> bool:
    enc = getattr(sys.stdout, "encoding", None) or "ascii"
    try:
        "█─╔✔".encode(enc)
        return True
    except Exception:
        return False


UNICODE_UI = True
COLOR_UI = True


def clear_screen() -> None:
    sys.stdout.write("\033[2J\033[H" if os.name != "nt" or COLOR_UI else "\n" * 30)
    if os.name == "nt" and COLOR_UI:
        os.system("cls")
    sys.stdout.flush()


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def disp_width(s: str) -> int:
    return sum(_char_width(c) for c in s)


def pad(s: str, width: int) -> str:
    return s + " " * max(width - disp_width(s), 0)


def center(s: str, width: int) -> str:
    gap = width - disp_width(s)
    if gap <= 0:
        return s
    left = gap // 2
    return " " * left + s + " " * (gap - left)


def term_width() -> int:
    try:
        return max(min(shutil.get_terminal_size((80, 24)).columns, 78), 40)
    except Exception:
        return 76


def sty(text: str, code: str = "") -> str:
    if not COLOR_UI or not code:
        return text
    return f"\033[{code}m{text}\033[0m"


def rule(width: int) -> str:
    return ("─" if UNICODE_UI else "-") * width


def box_top(width: int) -> str:
    return ("╔" + "═" * (width - 2) + "╗") if UNICODE_UI else ("+" + "=" * (width - 2) + "+")


def box_mid(width: int) -> str:
    return ("╠" + "═" * (width - 2) + "╣") if UNICODE_UI else ("+" + "=" * (width - 2) + "+")


def box_bottom(width: int) -> str:
    return ("╚" + "═" * (width - 2) + "╝") if UNICODE_UI else ("+" + "-" * (width - 2) + "+")


def box_line(text: str, width: int) -> str:
    v = "║" if UNICODE_UI else "|"
    return v + pad(center(text, width - 2), width - 2) + v


# ---------------------------------------------------------------- 启动分区

def boot_root() -> str:
    """启动 FAT 挂载在 /flash；没有则回退脚本目录（本地 / Windows 使用）。"""
    base = os.environ.get("ROCKNIX_BOOT", "/flash")
    if os.path.isdir(base):
        return base
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def _remount_flash(rw: bool) -> None:
    if os.environ.get("RK356X_DTB_SELECT_NO_REMOUNT"):
        return
    if boot_root() != "/flash":
        return
    mount = "/usr/bin/mount"
    if not os.path.isfile(mount):
        return
    subprocess.run(
        [mount, "-o", f"remount,{'rw' if rw else 'ro'}", "/flash"],
        check=False,
        capture_output=True,
    )


def extlinux_path() -> str:
    return os.path.join(boot_root(), "extlinux", "extlinux.conf")


def current_dtb() -> Optional[str]:
    """读取 extlinux.conf 里当前生效的 FDT 路径；失败返回 None。"""
    try:
        with open(extlinux_path(), "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                core = line.rstrip("\n")
                if re.match(r"^\s*#", core):
                    continue
                m = re.match(r"^\s*FDT\s+(\S+)", core)
                if m:
                    return m.group(1)
    except Exception:
        return None
    return None


def current_index() -> Optional[int]:
    cur = current_dtb()
    if not cur:
        return None
    norm = "/" + cur.lstrip("/")
    for i, (_, dtb) in enumerate(ALL_DEVICES):
        if "/" + dtb.lstrip("/") == norm:
            return i
    return None


def atomic_write_text(path: str, text: str) -> None:
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=d, delete=False) as tf:
        tf.write(text)
        tmp = tf.name
    os.replace(tmp, path)


def patch_fdt_line(content: str, dtb_rel: str) -> str:
    """把首个未被注释的 FDT（或 FDTDIR）行替换为指定设备树，保留缩进。"""
    path = "/" + dtb_rel.strip().lstrip("/")
    out: List[str] = []
    patched = False
    for line in content.splitlines(True):
        nl = "\n" if line.endswith("\n") else ""
        core = line[:-1] if line.endswith("\n") else line
        if not patched and not re.match(r"^\s*#", core):
            m = re.match(r"^(\s*)FDT(DIR)?\s+\S", core)
            if m:
                out.append(f"{m.group(1)}FDT {path}{nl}")
                patched = True
                continue
        out.append(line)
    if not patched:
        raise ValueError("extlinux.conf 中找不到 FDT/FDTDIR 行，无法切换机型")
    return "".join(out)


def apply_dtb(dtb_rel: str) -> Tuple[bool, str]:
    """写入 extlinux.conf，返回 (是否成功, 说明文字)。"""
    path = extlinux_path()
    if not os.path.isfile(path):
        return False, f"找不到 {path}"
    remount = boot_root() == "/flash" and not os.environ.get("RK356X_DTB_SELECT_NO_REMOUNT")
    if remount:
        _remount_flash(True)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        atomic_write_text(path, patch_fdt_line(content, dtb_rel))
    except ValueError as e:
        return False, str(e)
    except Exception as e:
        return False, f"写入失败：{e}"
    finally:
        if remount:
            if os.path.isfile("/usr/bin/sync"):
                subprocess.run(["/usr/bin/sync"], check=False, capture_output=True)
            _remount_flash(False)
    return True, f"已写入 {path}"


# ---------------------------------------------------------------- 输入

def is_tty() -> bool:
    try:
        return sys.stdin.isatty()
    except Exception:
        return False


def read_key() -> Optional[str]:
    """读一个按键：up/down/enter/quit/esc/backspace 或单个字符；不可用时返回 None。"""
    if not is_tty():
        return None
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down"}.get(msvcrt.getwch(), "other")
        if ch == "\r":
            return "enter"
        if ch == "\x1b":
            return "esc"
        if ch == "\x08":
            return "backspace"
        return ch
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = sys.stdin.read(1)
        if ch == "\x1b":
            seq = sys.stdin.read(2)
            return {"[A": "up", "[B": "down", "[C": "right", "[D": "left"}.get(seq, "esc")
        if ch in ("\r", "\n"):
            return "enter"
        if ch in ("\x03", "\x04"):
            return "quit"
        if ch in ("\x7f", "\x08"):
            return "backspace"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


# ---------------------------------------------------------------- 画面

def header_lines(width: int) -> List[str]:
    lines = [box_top(width), box_line(f"{TITLE}", width)]
    sub = f"{TARGET_NAME} · 共 {len(ALL_DEVICES)} 个机型"
    lines.append(box_line(sub, width))
    return lines


def status_line(width: int) -> str:
    idx = current_index()
    cur = current_dtb()
    if idx is not None:
        return "当前：" + sty(ALL_DEVICES[idx][0], "1;32")
    if cur:
        return "当前：" + sty(cur, "1;33") + "（不在列表中）"
    return sty("当前：未检测到有效 FDT 配置", "33")


def render(cursor: int, typed: str) -> None:
    width = term_width()
    clear_screen()
    out = header_lines(width)
    out.append(box_bottom(width))
    out.append("")
    out.append("  " + status_line(width))
    out.append("  " + rule(width - 4))
    for i, (name, _) in enumerate(ALL_DEVICES):
        num = f"{i + 1:>2}"
        mark = "●" if i == current_index() else " "
        row = f" {num}. {name}"
        if typed and typed == str(i + 1):
            out.append(sty(f"{mark}{pad(row, width - 4)}", "1;36"))
        elif i == cursor:
            out.append(sty(f"{mark}{pad(row, width - 4)}", "7"))
        else:
            out.append(f"{mark}{row}")
    out.append("  " + rule(width - 4))
    out.append("  " + sty("↑↓ 移动", "36") + "   " + sty("Enter 确认", "36") + "   "
               + sty("数字直选", "36") + "   " + sty("Q 退出", "36"))
    if typed:
        out.append("  已输入：" + sty(typed, "1;33") + "（Enter 确认 / Backspace 修改）")
    sys.stdout.write("\n".join(out) + "\n")
    sys.stdout.flush()


def render_result(ok: bool, detail: str, footer: str) -> None:
    width = term_width()
    clear_screen()
    out = header_lines(width)
    out.append(box_bottom(width))
    out.append("")
    mark = sty("✔ 完成" if UNICODE_UI else "OK", "1;32") if ok else sty("✘ 失败", "1;31")
    if not UNICODE_UI:
        mark = sty("完成" if ok else "失败", "1;32" if ok else "1;31")
    out.append("  " + mark)
    out.append("  " + detail)
    out.append("")
    out.append("  " + sty(footer, "36"))
    sys.stdout.write("\n".join(out) + "\n")
    sys.stdout.flush()


def ask_confirm(name: str, dtb: str) -> bool:
    width = term_width()
    sys.stdout.write("\n")
    sys.stdout.write("  " + rule(width - 4) + "\n")
    sys.stdout.write("  即将切换为：" + sty(name, "1;36") + "\n")
    sys.stdout.write("  FDT = /" + dtb.lstrip("/") + "\n")
    sys.stdout.write("  " + sty("Enter 确认", "32") + "   " + sty("Esc 取消", "33") + "\n")
    sys.stdout.flush()
    while True:
        k = read_key()
        if k is None:
            ans = input("  确认切换？(Y/n) ").strip().lower()
            return ans in ("", "y", "yes", "是")
        if k == "enter":
            return True
        if k in ("esc", "quit", "q", "n"):
            return False


def wait_anykey() -> None:
    k = read_key()
    if k is None:
        try:
            input()
        except EOFError:
            pass


def choose_by_number() -> Optional[int]:
    """无终端交互能力时的兜底：按行输入编号。"""
    width = term_width()
    clear_screen()
    out = header_lines(width)
    out.append(box_bottom(width))
    out.append("")
    out.append("  " + status_line(width))
    out.append("  " + rule(width - 4))
    for i, (name, _) in enumerate(ALL_DEVICES, 1):
        out.append(f"{'●' if i - 1 == current_index() else ' '} {i:>2}. {name}")
    out.append("  " + rule(width - 4))
    sys.stdout.write("\n".join(out) + "\n")
    try:
        raw = input("  输入编号（直接回车退出）：").strip()
    except EOFError:
        return None
    if not raw.isdigit():
        return None
    n = int(raw)
    return n - 1 if 1 <= n <= len(ALL_DEVICES) else None


# ---------------------------------------------------------------- 主流程

def main() -> int:
    global UNICODE_UI, COLOR_UI
    _setup_console()
    UNICODE_UI = _supports_unicode()
    COLOR_UI = sys.stdout.isatty() or os.name == "nt"

    if not is_tty():
        idx = choose_by_number()
        if idx is None:
            return 0
        name, dtb = ALL_DEVICES[idx]
        ok, detail = apply_dtb(dtb)
        print(("完成：" if ok else "失败：") + detail)
        return 0 if ok else 1

    cursor = current_index() or 0
    typed = ""
    while True:
        render(cursor, typed)
        key = read_key()
        if key in ("up", "k"):
            cursor = (cursor - 1) % len(ALL_DEVICES)
            typed = ""
            continue
        if key in ("down", "j"):
            cursor = (cursor + 1) % len(ALL_DEVICES)
            typed = ""
            continue
        if key in ("q", "quit", "esc"):
            clear_screen()
            return 0
        if key == "backspace":
            typed = typed[:-1]
            continue
        if key and key.isdigit():
            typed = (typed + key)[-2:]
            if int(typed) >= 1 and int(typed) <= len(ALL_DEVICES):
                cursor = int(typed) - 1
            continue
        if key == "enter":
            idx = int(typed) - 1 if typed and 1 <= int(typed) <= len(ALL_DEVICES) else cursor
            name, dtb = ALL_DEVICES[idx]
            if ask_confirm(name, dtb):
                ok, detail = apply_dtb(dtb)
                if ok:
                    render_result(True, detail, "重启后生效 · 按任意键返回")
                else:
                    render_result(False, detail, "按任意键返回")
                wait_anykey()
            typed = ""
            cursor = idx


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)