#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2024-present ROCKNIX (https://github.com/ROCKNIX)
"""FrabbitOS RK3326 设备树（DTB）选择器。

按厂商分类选择机型，生成启动分区的 extlinux.conf，并按需部署 overlays。

环境变量：
  RK3326_DTB_SELECT_CONFIG     - 自定义 config 目录（模板与 overlays）
  RK3326_DTB_SELECT_NO_REMOUNT - 跳过 /flash 重挂载
  ROCKNIX_BOOT                 - 启动分区挂载点（默认 /flash，不存在时用脚本目录）
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

LANG = "zh"

TRANSLATIONS = {
    "zh": {
        "title": "FrabbitOS DTB 选择器",
        "subtitle": "RK3326 · {n} 个分类 · {m} 个机型",
        "select_vendor": "请选择厂商分类",
        "back": "返回上一级",
        "hint_main": "↑↓ 移动   Enter 进入   数字直选   L 中/英   Q 退出",
        "hint_list": "↑↓ 移动   Enter 确认   Esc 返回   L 中/英   Q 退出",
        "current": "当前",
        "no_current": "当前：未检测到配置",
        "devices": "{n} 台",
        "confirm_title": "确认切换机型",
        "confirm_hint": "Enter 确认   Esc 取消",
        "model": "机型",
        "serial": "SERIAL",
        "vt": "VT",
        "debug": "DEBUG",
        "overlay": "OVERLAY",
        "no_change": "（不改）",
        "applying": "正在写入配置…",
        "done": "配置完成，重启后生效",
        "failed": "配置失败",
        "gen_conf": "已生成 extlinux.conf",
        "deploy_overlay": "已部署 overlays",
        "drop_overlay": "已删除 overlays（该机型无需）",
        "err_config": "缺少 config 目录",
        "err_template": "缺少 extlinux.conf 模板",
        "err_overlay": "缺少 overlays 源目录",
        "press_key": "按任意键返回",
        "lang_name": "中文",
        "input_number": "输入编号：",
    },
    "en": {
        "title": "FrabbitOS DTB Selector",
        "subtitle": "RK3326 · {n} categories · {m} devices",
        "select_vendor": "Select manufacturer",
        "back": "Back",
        "hint_main": "Up/Down move   Enter open   digits select   L lang   Q quit",
        "hint_list": "Up/Down move   Enter apply   Esc back   L lang   Q quit",
        "current": "Current",
        "no_current": "Current: no configuration found",
        "devices": "{n} devices",
        "confirm_title": "Confirm model change",
        "confirm_hint": "Enter confirm   Esc cancel",
        "model": "Model",
        "serial": "SERIAL",
        "vt": "VT",
        "debug": "DEBUG",
        "overlay": "OVERLAY",
        "no_change": "(no change)",
        "applying": "Writing configuration...",
        "done": "Done, reboot to apply",
        "failed": "Configuration failed",
        "gen_conf": "extlinux.conf written",
        "deploy_overlay": "Overlays deployed",
        "drop_overlay": "Overlays removed (not required)",
        "err_config": "Missing config directory",
        "err_template": "Missing extlinux.conf template",
        "err_overlay": "Missing overlays source",
        "press_key": "Press any key to return",
        "lang_name": "English",
        "input_number": "Enter number: ",
    },
}


def t(key: str, *args, **kwargs) -> str:
    text = TRANSLATIONS[LANG].get(key, key)
    return text.format(*args, **kwargs) if (args or kwargs) else text


if getattr(sys, "frozen", False):
    ROOT_DIR = os.path.dirname(sys.executable)
else:
    ROOT_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_DIR = os.environ.get("RK3326_DTB_SELECT_CONFIG", os.path.join(ROOT_DIR, "config"))


def _boot_write_root() -> str:
    """启动 FAT 挂载在 /flash；没有则回退脚本目录（本地 / Windows 使用）。"""
    base = os.environ.get("ROCKNIX_BOOT", "/flash")
    if os.path.isdir(base):
        return base
    return ROOT_DIR


def _remount_flash(rw: bool) -> None:
    if os.environ.get("RK3326_DTB_SELECT_NO_REMOUNT"):
        return
    if _boot_write_root() != "/flash":
        return
    mount = "/usr/bin/mount"
    if not os.path.isfile(mount):
        return
    subprocess.run(
        [mount, "-o", f"remount,{'rw' if rw else 'ro'}", "/flash"],
        check=False,
        capture_output=True,
    )


# ---------------------------------------------------------------- 控制台

def _setup_console() -> None:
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
    if os.name == "nt" and COLOR_UI:
        os.system("cls")
    else:
        sys.stdout.write("\033[2J\033[H")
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


def box_bottom(width: int) -> str:
    return ("╚" + "═" * (width - 2) + "╝") if UNICODE_UI else ("+" + "-" * (width - 2) + "+")


def box_line(text: str, width: int) -> str:
    v = "║" if UNICODE_UI else "|"
    return v + pad(center(text, width - 2), width - 2) + v


def header_lines(width: int) -> List[str]:
    total_models = sum(len(v) for v in CATEGORIES.values())
    return [
        box_top(width),
        box_line(t("title"), width),
        box_line(t("subtitle", n=len(CATEGORIES), m=total_models), width),
        box_bottom(width),
    ]


def is_tty() -> bool:
    try:
        return sys.stdin.isatty()
    except Exception:
        return False


def read_key() -> Optional[str]:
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


def current_dtb_name() -> Optional[str]:
    """读取 extlinux.conf 当前 FDT 的文件名，用于标记当前机型。"""
    path = os.path.join(_boot_write_root(), "extlinux", "extlinux.conf")
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if re.match(r"^\s*#", line):
                    continue
                m = re.match(r"^\s*FDT\s+(\S+)", line)
                if m:
                    return os.path.basename(m.group(1))
    except Exception:
        return None
    return None


def find_current() -> Optional[Tuple[str, str]]:
    cur = current_dtb_name()
    if not cur:
        return None
    for cat, items in CATEGORIES.items():
        for name, entry in items.items():
            if os.path.basename(entry.dtb) == cur:
                return cat, name
    return None


def status_line() -> str:
    hit = find_current()
    if hit:
        return t("current") + "：" + sty(get_device_name(hit[1]), "1;32")
    cur = current_dtb_name()
    if cur:
        return t("current") + "：" + sty(cur, "1;33")
    return sty(t("no_current"), "33")


def render_menu(cat_cursor: int, dev_cursor: int, level: int, cat: str, typed: str) -> None:
    width = term_width()
    clear_screen()
    out = header_lines(width)
    out.append("")
    out.append("  " + status_line())
    out.append("  " + rule(width - 4))
    if level == 0:
        cats = list(CATEGORIES.keys())
        for i, c in enumerate(cats):
            row = f" {i + 1:>2}. {pad(get_category_name(c), 14)}{t('devices', n=len(CATEGORIES[c]))}"
            out.append(sty(pad(row, width - 4), "7") if i == cat_cursor else row)
        out.append("  " + rule(width - 4))
        out.append("  " + sty(t("hint_main"), "36"))
    else:
        items = list(CATEGORIES[cat].keys())
        out.append("  " + sty("‹ " + get_category_name(cat), "1;36"))
        out.append("")
        for i, name in enumerate(items):
            hit = find_current()
            mark = "●" if hit and hit[1] == name else " "
            row = f"  {mark}{i + 1:>3}. {get_device_name(name)}"
            if typed and typed == str(i + 1):
                out.append(sty(pad(row, width - 4), "1;36"))
            elif i == dev_cursor:
                out.append(sty(pad(row, width - 4), "7"))
            else:
                out.append(row)
        out.append("  " + rule(width - 4))
        out.append("  " + sty(t("hint_list"), "36"))
    if typed:
        out.append("  已输入：" + sty(typed, "1;33"))
    sys.stdout.write("\n".join(out) + "\n")
    sys.stdout.flush()


def render_result(ok: bool, lines: List[str]) -> None:
    width = term_width()
    clear_screen()
    out = header_lines(width)
    out.append("")
    out.append("  " + (sty("✔ " + t("done"), "1;32") if ok else sty("✘ " + t("failed"), "1;31")))
    out.extend("  " + ln for ln in lines)
    out.append("")
    out.append("  " + sty(t("press_key"), "36"))
    sys.stdout.write("\n".join(out) + "\n")
    sys.stdout.flush()


def ask_confirm(name: str, entry) -> bool:
    width = term_width()
    s, v, d = _parse_tty_spec(entry.tty)
    sys.stdout.write("\n  " + rule(width - 4) + "\n")
    sys.stdout.write("  " + sty(t("confirm_title"), "1;36") + "\n")
    sys.stdout.write(f"  {t('model')}：{get_device_name(name)}\n")
    sys.stdout.write(f"  DTB     = {entry.dtb}\n")
    sys.stdout.write(f"  {t('serial')}  = {s or t('no_change')}\n")
    sys.stdout.write(f"  {t('vt')}      = {v or t('no_change')}\n")
    sys.stdout.write(f"  {t('debug')}   = {d or t('no_change')}\n")
    if entry.overlay:
        sys.stdout.write(f"  {t('overlay')} = {entry.overlay}\n")
    sys.stdout.write("  " + sty(t("confirm_hint"), "32") + "\n\n")
    sys.stdout.flush()
    while True:
        k = read_key()
        if k is None:
            ans = input("  (Y/n) ").strip().lower()
            return ans in ("", "y", "yes")
        if k == "enter":
            return True
        if k in ("esc", "quit", "q", "n"):
            return False


def wait_anykey() -> None:
    if read_key() is None:
        try:
            input()
        except EOFError:
            pass


@dataclass
class DtbEntry:
    dtb: str
    tty: object
    overlay: Optional[str] = None

# ==== 设备映射 ====
ALL_DEVICES: Dict[str, DtbEntry] = {
    # R36s克隆
    "R36S克隆 种类1带功放": DtbEntry("rk3326-xifan-r36pro.dtb", 101),
    "R36S克隆 种类1不带功放": DtbEntry("rk3326-gameconsole-hg36.dtb", 101),
    "R36S克隆 种类1不带功放并反转右摇杆": DtbEntry("rk3326-gameconsole-k36.dtb", 101),
    "R36S克隆 种类2带功放": DtbEntry("rk3326-r36s-type2-with-amplifier.dtb", 101),
    "R36S克隆 种类2不带功放": DtbEntry("rk3326-r36s-type2-without-amplifier.dtb", 101),
    "R36S克隆 种类3屏幕1": DtbEntry("rk3326-r36s-type3-panel1.dtb", 101),
    "R36S克隆 种类3屏幕2": DtbEntry("rk3326-r36s-type3-panel2.dtb", 101),
    "R36S克隆 种类4": DtbEntry("rk3326-r36s-type4.dtb", 101),

    # R36s酱油
    "R36S酱油 屏幕1": DtbEntry("rk3326-r36s-sauce-panel1.dtb", 202),
    "R36S酱油 屏幕2": DtbEntry("rk3326-r36s-sauce-panel2.dtb", 202),
    "R36S酱油 屏幕3": DtbEntry("rk3326-r36s-sauce-panel3.dtb", 202),
    "R36S酱油 屏幕4": DtbEntry("rk3326-r36s-sauce-panel4.dtb", 202),

    # UDT
    "UDT R36 Ultra": DtbEntry("rk3326-gameconsole-r36ultra.dtb", 101),
    "UDT R36 Ultra V2": DtbEntry("rk3326-gameconsole-r36ultra-v2.dtb", 101),
    "UDT R36 Ultra X": DtbEntry("rk3326-gameconsole-r36ultrax.dtb", 101),

    # K36系列
    "K36 原始版本": DtbEntry("rk3326-gameconsole-k36.dtb", 202),

    # BatleXP
    "BatleXP G350": DtbEntry("rk3326-batlexp-g350.dtb", 101),

    # AISLPC
    "AISLPC K36s": DtbEntry("rk3326-aislpc-k36s.dtb", 101),
    "AISLPC R36T": DtbEntry("rk3326-aislpc-r36t.dtb", 101),
    "AISLPC R36TMax": DtbEntry("rk3326-aislpc-r36tmax.dtb", 101),

    # 其他
    "T16Max": DtbEntry("rk3326-gameconsole-t16max.dtb", 101),
    "U8": DtbEntry("rk3326-gameconsole-u8.dtb", 101),
    "U8 P2屏幕": DtbEntry("rk3326-gameconsole-u8-v2.dtb", 101),
    "RX6H": DtbEntry("rk3326-gameconsole-rx6h.dtb", 101),
    "HG36/HG3506": DtbEntry("rk3326-gameconsole-hg36.dtb", 202),
    "Lenovo Go2": DtbEntry("rk3326-gusgu-h7.dtb", 101),
    "GUSGU H7": DtbEntry("rk3326-gusgu-h7.dtb", 101),
    "XGB36": DtbEntry("rk3326-gameconsole-xgb36.dtb", 202),
    "RG36": DtbEntry("rk3326-gameconsole-rg36.dtb", 202),
    "R40S": DtbEntry("rk3326-gameconsole-r40s.dtb", 202,),
    "R39S": DtbEntry("rk3326-gameconsole-r40s.dtb", 202,),

    # GameConsole
    "Game Console R33s": DtbEntry("rk3326-gameconsole-r33s.dtb", 202),
    "Game Console R36s P1屏幕": DtbEntry("rk3326-gameconsole-r36s.dtb", 202),
    "Game Console R36s P2屏幕": DtbEntry("rk3326-gameconsole-r36s-panel2.dtb", 202),
    "Game Console R36s P3屏幕": DtbEntry("rk3326-gameconsole-r36s-panel3.dtb", 202),
    "Game Console R36s P4屏幕": DtbEntry("rk3326-gameconsole-r36s-panel4.dtb", 202),
    "Game Console R36xx": DtbEntry("rk3326-gameconsole-r36s-panel4.dtb", 202),
    "Game Console R36H": DtbEntry("rk3326-gameconsole-r36s-panel4.dtb", 202),
    "Game Console O30S": DtbEntry("rk3326-gameconsole-r36s-panel4.dtb", 202),
    "Game Console R50S": DtbEntry("rk3326-gameconsole-r50s.dtb", 202,),
    "Game Console R50H": DtbEntry("rk3326-gameconsole-r50h.dtb", 202,),
    "Game Console R36sPlus": DtbEntry("rk3326-gameconsole-r36splus.dtb", 202),
    "Game Console R36H ProMax": DtbEntry("rk3326-gameconsole-r45h.dtb", 202,),
    "Game Console R40XX": DtbEntry("rk3326-gameconsole-r40xx.dtb", 202,),
    "Game Console R40XX ProMax": DtbEntry("rk3326-gameconsole-r40xxpromax.dtb", 202,),
    "Game Console R45H": DtbEntry("rk3326-gameconsole-r45h.dtb", 202,),
    "Game Console R46H": DtbEntry("rk3326-gameconsole-r46h.dtb", 202,),

    # 稀范科技
    "稀范科技 MyMini": DtbEntry("rk3326-xifan-mymini.dtb", 101),
    "稀范科技 Mini40": DtbEntry("rk3326-xifan-mini40.dtb", 101),
    "稀范科技 XF35H": DtbEntry("rk3326-xifan-xf35h.dtb", 101),
    "稀范科技 R36Max": DtbEntry("rk3326-xifan-r36max.dtb", 101),
    "稀范科技 R36Pro": DtbEntry("rk3326-xifan-r36pro.dtb", 101),
    "稀范科技 XF40H": DtbEntry("rk3326-xifan-xf40h.dtb", 100),
    "稀范科技 XF40V": DtbEntry("rk3326-xifan-xf40v.dtb", 101),
    "稀范科技 XF28": DtbEntry("rk3326-xifan-xf28.dtb", 101),
    "稀范科技 DC35V": DtbEntry("rk3326-xifan-dc35v.dtb", 101),
    "稀范科技 DC40V": DtbEntry("rk3326-xifan-dc40v.dtb", 101),
    "稀范科技 DC45V": DtbEntry("rk3326-xifan-dc45v.dtb", 202),
    "稀范科技 R36Max2": DtbEntry("rk3326-xifan-r36max2.dtb", 202),
    "稀范科技 RF35H": DtbEntry("rk3326-xifan-rf35h.dtb", 101),
    "稀范科技 RF40H": DtbEntry("rk3326-xifan-rf40h.dtb", 101),
    "稀范科技 RF45V": DtbEntry("rk3326-xifan-rf45v.dtb", 202),
    "稀范科技 XF45V": DtbEntry("rk3326-xifan-xf45v.dtb", 202),
    "稀范科技 RF45H": DtbEntry("rk3326-xifan-rf45h.dtb", 101),

    # 安伯尼克
    "安伯尼克 RG351M": DtbEntry("rk3326-anbernic-rg351m.dtb", 101),
    "安伯尼克 RG351V": DtbEntry("rk3326-anbernic-rg351v.dtb", 101),
    "安伯尼克 RG351V P2屏幕": DtbEntry("rk3326-anbernic-rg351v-panel2.dtb", 101),
    "安伯尼克 RG351MP": DtbEntry("rk3326-anbernic-rg351mp.dtb", 202),

    # 亿米创
    "YMC A10mini": DtbEntry("rk3326-portablegame-a10mini.dtb", 202),
    "YMC A10mini V4": DtbEntry("rk3326-portablegame-a10mini-v4.dtb", 202),

    # 迪优米
    "Diium D-R28S": DtbEntry("rk3326-diium-dr28s.dtb", 101),
    "Diium D007(Plus)": DtbEntry("rk3326-diium-d007.dtb", 101),

    # Magicx
    "Magicx Xu10": DtbEntry("rk3326-magicx-xu10.dtb", 202),
    "Magicx Xu Mini M": DtbEntry("rk3326-magicx-xu-mini-m.dtb", 101),

    # 泡机堂
    "PowKiddy RGB10": DtbEntry("rk3326-powkiddy-rgb10.dtb", 101),
    "PowKiddy RGBV10": DtbEntry("rk3326-powkiddy-rgbv10.dtb", 101),
    "PowKiddy RGB10X": DtbEntry("rk3326-powkiddy-rgb10x.dtb", 101),
    "PowKiddy RGB10S": DtbEntry("rk3326-powkiddy-rgb10s.dtb", 101),
    "PowKiddy RGB2OS": DtbEntry("rk3326-powkiddy-rgb20s.dtb", 202),
    "PowKiddy RGB10Max1": DtbEntry("rk3326-powkiddy-rgb10max1.dtb", 101),
    "PowKiddy RGB10Max2": DtbEntry("rk3326-powkiddy-rgb10max2.dtb", 101),

    # GAMEMT
    "GAMEMT E6": DtbEntry("rk3326-gamemt-e6.dtb", 101),

    # Odroid
    "ODROID-GO Advance": DtbEntry("rk3326-odroid-go2.dtb", 101),
    "ODROID-GO Advance 1.1": DtbEntry("rk3326-odroid-go2-v11.dtb", 101),
    "Odroid Go Super": DtbEntry("rk3326-odroid-go3.dtb", 101),

    # Batlexp
    "Batlexp G350": DtbEntry("rk3326-batlexp-g350.dtb", 202),
}

# ==== 分组 ====
CATEGORIES: Dict[str, Dict[str, DtbEntry]] = {
    "稀范科技": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("稀范科技 ")},
    "安伯尼克": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("安伯尼克 ")},
    "亿米创": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("YMC ")},
    "迪优米": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("Diium ")},
    "Magicx": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("Magicx ")},
    "泡机堂": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("PowKiddy ")},
    "漫特科技": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("GAMEMT ")},
    "Odroid": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("Odroid ")},
    "Game Console": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("Game Console ")},
    "R36S克隆": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("R36S克隆 ")},
    "R36S酱油": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("R36S酱油 ")},
    "K36系列": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("K36 ")},
    "AISLPC": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("AISLPC ")},
    "Batlexp": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("Batlexp ")},
    "UDT": {k: ALL_DEVICES[k] for k in ALL_DEVICES if k.startswith("UDT ")},
    "其他": {
        "GameConsole T16Max|S6000": ALL_DEVICES["T16Max"],
        "GameConsole U8": ALL_DEVICES["U8"],
        "GameConsole U8 P2屏幕": ALL_DEVICES["U8 P2屏幕"],
        "GameConsole HG36|HG3506": ALL_DEVICES["HG36/HG3506"],
        "GameConsole G26|XGB36": ALL_DEVICES["XGB36"],
        "GameConsole R40S": ALL_DEVICES["R40S"],
        "GameConsole R39S": ALL_DEVICES["R39S"],
    },
}

# ==== 厂商名称英文翻译 ====
CATEGORY_TRANSLATIONS = {
    "稀范科技": "Xifan Tech",
    "安伯尼克": "Anbernic",
    "亿米创": "YMC",
    "迪优米": "Diium",
    "Magicx": "Magicx",
    "泡机堂": "PowKiddy",
    "漫特科技": "GAMEMT",
    "Odroid": "Odroid",
    "Game Console": "Game Console",
    "R36S克隆": "R36S Clone",
    "R36S酱油": "R36S Sauce",
    "K36系列": "K36 Series",
    "AISLPC": "AISLPC",
    "Batlexp": "Batlexp",
    "UDT": "UDT",
    "其他": "Others",
}

# ==== 设备名称英文翻译 ====
DEVICE_TRANSLATIONS = {
    # R36s克隆
    "R36S克隆 种类1带功放": "R36S Clone Type1 with Amp",
    "R36S克隆 种类1不带功放": "R36S Clone Type1 without Amp",
    "R36S克隆 种类1不带功放并反转右摇杆": "R36S Clone Type1 without Amp (Inverted R-Stick)",
    "R36S克隆 种类2带功放": "R36S Clone Type2 with Amp",
    "R36S克隆 种类2不带功放": "R36S Clone Type2 without Amp",
    "R36S克隆 种类3屏幕1": "R36S Clone Type3 Panel1",
    "R36S克隆 种类3屏幕2": "R36S Clone Type3 Panel2",
    "R36S克隆 种类4": "R36S Clone Type4",

    # R36s酱油
    "R36S酱油 屏幕1": "R36S Sauce Panel1",
    "R36S酱油 屏幕2": "R36S Sauce Panel2",
    "R36S酱油 屏幕3": "R36S Sauce Panel3",
    "R36S酱油 屏幕4": "R36S Sauce Panel4",

    # UDT
    "UDT R36 Ultra": "UDT R36 Ultra",
    "UDT R36 Ultra V2": "UDT R36 Ultra V2",
    "UDT R36 Ultra X": "UDT R36 Ultra X",

    # K36系列
    "K36 原始版本": "K36 Original",

    # AISLPC
    "AISLPC K36s": "AISLPC K36s",
    "AISLPC R36T": "AISLPC R36T",
    "AISLPC R36TMax": "AISLPC R36TMax",

    # 其他
    "T16Max": "T16Max",
    "U8": "U8",
    "U8 P2屏幕": "U8 P2 Screen",
    "RX6H": "RX6H",
    "HG36/HG3506": "HG36/HG3506",
    "Lenovo Go2": "Lenovo Go2",
    "GUSGU H7": "GUSGU H7",
    "XGB36": "XGB36",
    "R40S": "R40S",
    "R39S": "R39S",

    # GameConsole
    "Game Console R33s": "Game Console R33s",
    "Game Console R36s P1屏幕": "Game Console R36s P1 Screen",
    "Game Console R36s P2屏幕": "Game Console R36s P2 Screen",
    "Game Console R36s P3屏幕": "Game Console R36s P3 Screen",
    "Game Console R36s P4屏幕": "Game Console R36s P4 Screen",
    "Game Console R36xx": "Game Console R36xx",
    "Game Console R36H": "Game Console R36H",
    "Game Console O30S": "Game Console O30S",
    "Game Console R50S": "Game Console R50S",
    "Game Console R50H": "Game Console R50H",
    "Game Console R36sPlus": "Game Console R36sPlus",
    "Game Console R36H ProMax": "Game Console R36H ProMax",
    "Game Console R40XX": "Game Console R40XX",
    "Game Console R40XX ProMax": "Game Console R40XX ProMax",
    "Game Console R45H": "Game Console R45H",
    "Game Console R46H": "Game Console R46H",

    # 稀范科技
    "稀范科技 MyMini": "Xifan MyMini",
    "稀范科技 Mini40": "Xifan Mini40",
    "稀范科技 XF35H": "Xifan XF35H",
    "稀范科技 R36Max": "Xifan R36Max",
    "稀范科技 R36Pro": "Xifan R36Pro",
    "稀范科技 XF40H": "Xifan XF40H",
    "稀范科技 XF40V": "Xifan XF40V",
    "稀范科技 XF28": "Xifan XF28",
    "稀范科技 DC35V": "Xifan DC35V",
    "稀范科技 DC40V": "Xifan DC40V",
    "稀范科技 DC45V": "Xifan DC45V",
    "稀范科技 R36Max2": "Xifan R36Max2",
    "稀范科技 RF35H": "Xifan RF35H",
    "稀范科技 RF40H": "Xifan RF40H",
    "稀范科技 RF45V": "Xifan RF45V",
    "稀范科技 XF45V": "Xifan XF45V",
    "稀范科技 RF45H": "Xifan RF45H",

    # 安伯尼克
    "安伯尼克 RG351M": "Anbernic RG351M",
    "安伯尼克 RG351V": "Anbernic RG351V",
    "安伯尼克 RG351V P2屏幕": "Anbernic RG351V P2 Screen",
    "安伯尼克 RG351MP": "Anbernic RG351MP",

    # 亿米创
    "YMC A10mini": "YMC A10mini",
    "YMC A10mini V4": "YMC A10mini V4",

    # 迪优米
    "Diium D-R28S": "Diium D-R28S",
    "Diium D007(Plus)": "Diium D007 (Plus)",

    # Magicx
    "Magicx Xu10": "Magicx Xu10",
    "Magicx Xu Mini M": "Magicx Xu Mini M",

    # 泡机堂
    "PowKiddy RGB10": "PowKiddy RGB10",
    "PowKiddy RGB10X": "PowKiddy RGB10X",
    "PowKiddy RGB10S": "PowKiddy RGB10S",
    "PowKiddy RGB2OS": "PowKiddy RGB2OS",
    "PowKiddy RGB10Max1": "PowKiddy RGB10Max1",
    "PowKiddy RGBV10": "PowKiddy RGBV10",
    "PowKiddy RGB10Max2": "PowKiddy RGB10Max2",

    # GAMEMT
    "GAMEMT E6": "GAMEMT E6",

    # Odroid
    "ODROID-GO Advance": "ODROID-GO Advance",
    "ODROID-GO Advance 1.1": "ODROID-GO Advance Black Edition",
    "Odroid Go Super": "Odroid Go Super",

    # Batlexp
    "Batlexp G350": "Batlexp G350",
    "BatleXP G350": "BatleXP G350",

    # 其他
    "RG36": "RG36",
}

def get_device_name(zh_name: str) -> str:
    """根据当前语言获取设备名称"""
    if LANG == "en":
        return DEVICE_TRANSLATIONS.get(zh_name, zh_name)
    return zh_name

def get_category_name(zh_name: str) -> str:
    """根据当前语言获取厂商分类名称"""
    if LANG == "en":
        return CATEGORY_TRANSLATIONS.get(zh_name, zh_name)
    return zh_name

# ==== TTY 解析 ====
def _to_tty_name(v):
    if v is None:
        return None
    if isinstance(v, int):
        return f"ttyS{v % 100}"
    s = str(v).strip()
    if s.startswith("tty"):
        return s
    if s.isdigit():
        return f"ttyS{int(s) % 100}"
    return s

def _to_vt_name(v):
    if v is None:
        return None
    s = str(v).strip()
    if s.startswith("tty"):
        return s
    if s.isdigit():
        return f"tty{s}"
    return s

def _parse_tty_spec(tty_value):
    serial = vt = debug = None
    if isinstance(tty_value, dict):
        serial = _to_tty_name(tty_value.get("serial"))
        vt     = _to_vt_name(tty_value.get("vt"))
        debug  = _to_tty_name(tty_value.get("debug", tty_value.get("serial")))
    elif isinstance(tty_value, (list, tuple)):
        if len(tty_value) == 3:
            serial = _to_tty_name(tty_value[0])
            vt     = _to_vt_name(tty_value[1])
            debug  = _to_tty_name(tty_value[2])
        elif len(tty_value) == 2:
            serial = _to_tty_name(tty_value[0])
            vt     = _to_vt_name(tty_value[1])
            debug  = serial
        elif len(tty_value) == 1:
            serial = _to_tty_name(tty_value[0])
            debug  = serial
    else:
        serial = _to_tty_name(tty_value)
        debug  = serial
    return serial, vt, debug

# ==== APPEND / console 替换 ====
def _apply_tty_in_bootargs_str(bootargs: str, tty_value):
    serial_tty, vt_tty, debug_tty = _parse_tty_spec(tty_value)

    idx = 0
    console_re = re.compile(r'console=(?:/dev/)?tty[^\s,"]+(?P<speed>,\d+)?')

    def repl_console(m):
        nonlocal idx
        idx += 1
        speed = m.group("speed") or ""
        if idx == 1 and serial_tty:
            return f"console={serial_tty}{speed}"
        if idx == 2 and vt_tty:
            return f"console={vt_tty}"
        return m.group(0)

    bootargs = console_re.sub(repl_console, bootargs)

    if debug_tty:
        bootargs = re.sub(
            r'systemd\.debug_shell=(?:/dev/)?tty[^\s,"]+',
            f'systemd.debug_shell={debug_tty}',
            bootargs
        )

    return bootargs

def _apply_tty_in_append(content: str, tty_value):
    """
    在 extlinux.conf 里找到 APPEND 行，替换其中的 console= / systemd.debug_shell=
    """
    def _repl(m):
        prefix = m.group(1)  # "APPEND "
        args   = m.group(2)  # 原始参数串
        new_args = _apply_tty_in_bootargs_str(args, tty_value)
        return prefix + new_args

    return re.sub(r'^(\s*APPEND\s+)(.*)$', _repl, content, flags=re.MULTILINE)

# ==== 原子文件/目录操作 ====
def atomic_write_text(path: str, text: str):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n', dir=d, delete=False) as tf:
        tf.write(text)
        tmp = tf.name
    os.replace(tmp, path)

def atomic_replace_dir(src_dir: str, dst_dir: str):
    if os.path.exists(dst_dir):
        bak = dst_dir + ".bak"
        try:
            if os.path.exists(bak):
                shutil.rmtree(bak)
            os.replace(dst_dir, bak)
        except Exception:
            pass
    os.replace(src_dir, dst_dir)
    bak = dst_dir + ".bak"
    if os.path.exists(bak):
        shutil.rmtree(bak, ignore_errors=True)

# ==== 生成 extlinux.conf / overlays ====
def build_extlinux_conf(dtb_file: str, tty_value, overlay_dir: Optional[str]) -> Tuple[bool, List[str]]:
    """写入 extlinux.conf 并按需部署 overlays，返回 (是否成功, 结果说明)。"""
    if not os.path.isdir(CONFIG_DIR):
        return False, [f"{t('err_config')} → {CONFIG_DIR}"]

    tpath = os.path.join(CONFIG_DIR, "extlinux.conf")
    if not os.path.isfile(tpath):
        return False, [f"{t('err_template')} → {tpath}"]

    base = _boot_write_root()
    remount = base == "/flash" and not os.environ.get("RK3326_DTB_SELECT_NO_REMOUNT")
    if remount:
        _remount_flash(True)

    notes: List[str] = []
    ok = True
    try:
        with open(tpath, "r", encoding="utf-8") as f:
            content = f.read()
        content = content.replace("my.dtb", dtb_file)
        content = _apply_tty_in_append(content, tty_value)
        out_path = os.path.join(base, "extlinux", "extlinux.conf")
        atomic_write_text(out_path, content)
        notes.append(f"{t('gen_conf')}（DTB={dtb_file}）→ {out_path}")

        overlays_path = os.path.join(base, "overlays")
        if overlay_dir:
            src = os.path.join(CONFIG_DIR, overlay_dir)
            if not os.path.isdir(src):
                notes.append(f"{t('err_overlay')} → {src}")
                ok = False
            else:
                tmp = os.path.join(tempfile.gettempdir(), "rk3326-dtb-select-overlays.tmp")
                if os.path.exists(tmp):
                    shutil.rmtree(tmp, ignore_errors=True)
                shutil.copytree(src, tmp)
                atomic_replace_dir(tmp, overlays_path)
                notes.append(f"{t('deploy_overlay')} → {overlay_dir}")
        elif os.path.exists(overlays_path):
            shutil.rmtree(overlays_path, ignore_errors=True)
            notes.append(f"{t('drop_overlay')} → {overlays_path}")
    except Exception as exc:
        ok = False
        notes.append(str(exc))
    finally:
        if remount:
            if os.path.isfile("/usr/bin/sync"):
                subprocess.run(["/usr/bin/sync"], check=False, capture_output=True)
            _remount_flash(False)

    return ok, notes


def apply_entry(name: str) -> None:
    entry = CATEGORIES[selected_category][name]
    clear_screen()
    print("\n  " + sty(t("applying"), "36"))
    ok, notes = build_extlinux_conf(entry.dtb, entry.tty, entry.overlay)
    render_result(ok, notes)
    wait_anykey()


def run_batch() -> int:
    """无交互终端时的兜底：先选分类，再选机型。"""
    cats = list(CATEGORIES.keys())
    width = term_width()
    clear_screen()
    out = header_lines(width)
    out.append("")
    out.append("  " + status_line())
    out.append("  " + rule(width - 4))
    out.extend(f" {i:>2}. {get_category_name(c)}（{t('devices', n=len(CATEGORIES[c]))}）"
               for i, c in enumerate(cats, 1))
    sys.stdout.write("\n".join(out) + "\n")
    try:
        raw = input("  " + t("select_vendor") + " ").strip()
        if not raw.isdigit() or not (1 <= int(raw) <= len(cats)):
            return 0
        cat = cats[int(raw) - 1]
        models = list(CATEGORIES[cat].keys())
        for i, m in enumerate(models, 1):
            print(f" {i:>2}. {get_device_name(m)}")
        raw2 = input("  " + t("input_number")).strip()
        if not raw2.isdigit() or not (1 <= int(raw2) <= len(models)):
            return 0
    except EOFError:
        return 0
    name = models[int(raw2) - 1]
    entry = CATEGORIES[cat][name]
    ok, notes = build_extlinux_conf(entry.dtb, entry.tty, entry.overlay)
    print(("完成：" if ok else "失败：") + "；".join(notes))
    return 0 if ok else 1


def main() -> int:
    global UNICODE_UI, COLOR_UI, LANG, selected_category
    _setup_console()
    UNICODE_UI = _supports_unicode()
    COLOR_UI = sys.stdout.isatty() or os.name == "nt"

    if not is_tty():
        return run_batch()

    cats = list(CATEGORIES.keys())
    cat_cursor = 0
    dev_cursor = 0
    level = 0
    typed = ""
    hit = find_current()
    if hit and hit[0] in CATEGORIES:
        cat_cursor = cats.index(hit[0])

    while True:
        cat = cats[cat_cursor]
        render_menu(cat_cursor, dev_cursor, level, cat, typed)
        key = read_key()

        if key in ("q", "quit"):
            clear_screen()
            return 0
        if key == "l":
            LANG = "en" if LANG == "zh" else "zh"
            typed = ""
            continue

        models = list(CATEGORIES[cat].keys())
        if level == 0:
            if key in ("up", "k"):
                cat_cursor = (cat_cursor - 1) % len(cats)
                typed = ""
            elif key in ("down", "j"):
                cat_cursor = (cat_cursor + 1) % len(cats)
                typed = ""
            elif key == "backspace":
                typed = typed[:-1]
            elif key and key.isdigit():
                typed = (typed + key)[-2:]
                if 1 <= int(typed) <= len(cats):
                    cat_cursor = int(typed) - 1
            elif key == "enter":
                level = 1
                dev_cursor = 0
                typed = ""
        else:
            if key in ("up", "k"):
                dev_cursor = (dev_cursor - 1) % len(models)
                typed = ""
            elif key in ("down", "j"):
                dev_cursor = (dev_cursor + 1) % len(models)
                typed = ""
            elif key in ("esc", "left"):
                level = 0
                typed = ""
            elif key == "backspace":
                typed = typed[:-1]
            elif key and key.isdigit():
                typed = (typed + key)[-2:]
                if 1 <= int(typed) <= len(models):
                    dev_cursor = int(typed) - 1
            elif key == "enter":
                idx = int(typed) - 1 if typed and 1 <= int(typed) <= len(models) else dev_cursor
                name = models[idx]
                if ask_confirm(name, CATEGORIES[cat][name]):
                    selected_category = cat
                    apply_entry(name)
                typed = ""


selected_category = ""

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
