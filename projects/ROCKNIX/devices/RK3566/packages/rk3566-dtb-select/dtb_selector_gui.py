#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
# Copyright (C) 2026-present ROCKNIX (https://github.com/ROCKNIX)
"""FrabbitOS DTB 选择器（Windows 图形窗口版）。

配色与开机画面一致：背景 #323236、文字 #E5E7EB、次要 #787880、
主色渐变 橙 #FB923C → 粉 #F472B6，标题逐字母多色，右侧小兔子。

机型数据与写入逻辑直接复用同目录的 dtb_selector.py（掌机端仍用终端版），
本文件只负责界面，打包成单文件 exe 时 PyInstaller 会一并带上 dtb_selector.py。
"""

import os
import tkinter as tk
from tkinter import font as tkfont

import dtb_selector as core

PLATFORM = getattr(core, "TARGET_NAME", "RK3326")
HAS_CATS = hasattr(core, "CATEGORIES")

RABBIT_B64 = (
    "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"
)

# 开机画面同款配色
BG_TOP = "#26262a"
BG_BOT = "#323236"
TXT = "#e5e7eb"
MUTED = "#787880"
ORANGE = "#fb923c"
PINK = "#f472b6"
CARD = "#2b2b30"
CARD_HOVER = "#35353b"
OK = "#34d399"
BAD = "#f87171"
BROWN = "#c08552"
BROWN_DARK = "#3f2410"
LETTER_COLORS = ["#fb923c", "#fbbf24", "#f472b6", "#a78bfa", "#60a5fa",
                 "#38bdf8", "#34d399", "#fbbf24", "#f472b6"]

W, H = 820, 640
HEADER_H = 132
CARD_H = 52
CARD_GAP = 10


def hexrgb(c):
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def lerp(c1, c2, t):
    r1, g1, b1 = hexrgb(c1)
    r2, g2, b2 = hexrgb(c2)
    return "#%02x%02x%02x" % (int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t))


def read_current():
    """读取当前 extlinux.conf 里的 DTB 文件名（无则空串）。"""
    fn = getattr(core, "current_dtb_name", None) or getattr(core, "current_dtb", None)
    return os.path.basename(fn() or "") if fn else ""


def trim(text, limit=30):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def round_rect(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def grad_round_rect(cv, x1, y1, x2, y2, r, c1, c2, bg, steps=64):
    for i in range(steps):
        t = i / (steps - 1)
        xa = x1 + (x2 - x1) * i / steps
        xb = x1 + (x2 - x1) * (i + 1) / steps
        cv.create_rectangle(xa, y1, xb + 1, y2, fill=lerp(c1, c2, t), outline="")
    for cx, cy in ((x1, y1), (x2, y1), (x1, y2), (x2, y2)):
        cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=bg, outline="")


class App:
    def __init__(self, root):
        self.root = root
        root.title("FrabbitOS · DTB 选择器")
        root.geometry(f"{W}x{H}")
        root.resizable(False, False)
        root.configure(bg=BG_BOT)

        self.cv = tk.Canvas(root, width=W, height=H, bg=BG_BOT, highlightthickness=0)
        self.cv.pack(fill="both", expand=True)

        self.f_logo = tkfont.Font(family="Microsoft YaHei UI", size=26, weight="bold")
        self.f_sub = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.f_card = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")
        self.f_small = tkfont.Font(family="Consolas", size=9)
        self.f_btn = tkfont.Font(family="Microsoft YaHei UI", size=10, weight="bold")

        self.rabbit = tk.PhotoImage(data=RABBIT_B64)
        try:
            root.iconphoto(True, self.rabbit)
        except tk.TclError:
            pass

        self.message = ""
        self.message_ok = True
        self.hover = -1
        self.top = 0
        self.drag_off = None
        self.back_rect = None
        self.list_top = HEADER_H + 42
        self.list_bottom = H - 92
        self.step = CARD_H + CARD_GAP
        self.visible = max(1, (self.list_bottom - self.list_top + CARD_GAP) // self.step)

        # 有分类的平台（RK3326）从分类层进入，并定位到当前机型所在分类
        start_cat = None
        if HAS_CATS:
            hit = core.find_current()
            start_cat = hit[0] if hit else None
        self.load_level(0 if HAS_CATS else 1, focus_name=start_cat)
        self.select_current()

        self.cv.bind("<Button-1>", self.on_click)
        self.cv.bind("<B1-Motion>", self.on_drag)
        self.cv.bind("<ButtonRelease-1>", self.on_release)
        self.cv.bind("<Motion>", self.on_move)
        self.cv.bind("<Double-Button-1>", self.on_double)
        self.cv.bind("<MouseWheel>", self.on_wheel)
        self.cv.bind("<Button-4>", lambda e: self.scroll_by(-1))
        self.cv.bind("<Button-5>", lambda e: self.scroll_by(1))
        for key, fn in (("<Up>", -1), ("<Down>", 1), ("<Prior>", -self.visible),
                        ("<Next>", self.visible)):
            self.cv.bind(key, lambda e, d=fn: self.move_selection(d))
        self.cv.bind("<Home>", lambda e: self.move_selection(-len(self.items)))
        self.cv.bind("<End>", lambda e: self.move_selection(len(self.items)))
        self.cv.bind("<Return>", lambda e: self.apply())
        self.cv.bind("<Escape>", lambda e: self.back())
        self.cv.bind("<Left>", lambda e: self.back())
        self.cv.focus_set()
        self.ensure_visible()
        self.draw()

    # ---------- 层级与滚动 ----------
    def load_level(self, level, cat=None, focus_name=None):
        self.level = level
        self.cat = cat
        if level == 0:
            cats = list(core.CATEGORIES)
            self.items = [(c, f"{len(core.CATEGORIES[c])} 个机型") for c in cats]
            self.raw = cats
        elif HAS_CATS:
            entries = core.CATEGORIES[cat]
            self.items = [(n, "/" + e.dtb) for n, e in entries.items()]
            self.raw = list(entries.items())
        else:
            self.items = [(n, "/" + d) for n, d in core.ALL_DEVICES]
            self.raw = list(core.ALL_DEVICES)
        self.top = 0
        self.hover = -1
        self.selected = 0
        if focus_name:
            for i, (name, _) in enumerate(self.items):
                if name == focus_name:
                    self.selected = i
                    break

    def dtb_of(self, idx):
        entry = self.raw[idx]
        dtb = entry[1].dtb if HAS_CATS and self.level == 1 else entry[1]
        return os.path.basename(dtb)

    def select_current(self):
        """把光标定位到当前生效的机型（找不到则保持不动）。"""
        cur = read_current()
        if not cur or self.level != 1:
            return
        for i in range(len(self.items)):
            if self.dtb_of(i) == cur:
                self.selected = i
                return

    @property
    def max_top(self):
        return max(0, len(self.items) - self.visible)

    def clamp_top(self, top):
        return max(0, min(top, self.max_top))

    def scroll_by(self, n):
        new = self.clamp_top(self.top + n)
        if new != self.top:
            self.top = new
            self.draw()

    def ensure_visible(self):
        if self.selected < self.top:
            self.top = self.selected
        elif self.selected >= self.top + self.visible:
            self.top = self.selected - self.visible + 1
        self.top = self.clamp_top(self.top)

    def move_selection(self, n):
        self.selected = max(0, min(self.selected + n, len(self.items) - 1))
        self.message = ""
        self.ensure_visible()
        self.draw()

    def on_wheel(self, ev):
        self.scroll_by(-1 if ev.delta > 0 else 1)

    def scrollbar_geom(self):
        """(轨道顶, 轨道高, 滑块顶, 滑块高)，无滚动时返回 None。"""
        if self.max_top <= 0:
            return None
        h = self.list_bottom - self.list_top
        thumb_h = max(36, int(h * self.visible / len(self.items)))
        y = self.list_top + int((h - thumb_h) * self.top / self.max_top)
        return self.list_top, h, y, thumb_h

    def on_drag(self, ev):
        g = self.scrollbar_geom()
        if not g or self.drag_off is None:
            return
        top, h, y, thumb_h = g
        ratio = (ev.y - self.drag_off - top) / max(h - thumb_h, 1)
        new = self.clamp_top(round(ratio * self.max_top))
        if new != self.top:
            self.top = new
            self.draw()

    # ---------- 背景与标题 ----------
    def bg_at(self, y):
        """取该高度处的背景渐变色（用于圆角遮罩，避免出现色块）。"""
        return lerp(BG_TOP, BG_BOT, y / max(H - 1, 1))

    def draw_background(self):
        cv = self.cv
        for y in range(H):
            cv.create_line(0, y, W, y, fill=self.bg_at(y))

    def draw_logo(self, x, y):
        """逐字母上色 + 右侧小兔子。"""
        cv = self.cv
        for i, ch in enumerate("FrabbitOS"):
            col = LETTER_COLORS[i % len(LETTER_COLORS)]
            cv.create_text(x, y, text=ch, anchor="w", fill=col, font=self.f_logo)
            x += self.f_logo.measure(ch) + 1
        # 兔子底部与 FrabbitOS 基线对齐后略微下沉
        baseline = y - self.f_logo.metrics("linespace") / 2 + self.f_logo.metrics("ascent")
        cv.create_image(x + 12, baseline + 5, image=self.rabbit, anchor="sw")

    def draw_header(self):
        cv = self.cv
        cv.create_line(0, HEADER_H, W, HEADER_H, fill="#3d3d44")
        self.draw_logo(34, 52)
        cv.create_text(36, 96, text=f"DTB 选择器 · {PLATFORM}", anchor="w",
                       fill=TXT, font=self.f_sub)
        cur = read_current()
        text = ("当前：" + cur) if cur else "未检测到配置"
        cv.create_text(W - 30, 96, text=text, anchor="e", fill=MUTED, font=self.f_small)

    # ---------- 列表 ----------
    def card_rect(self, idx):
        y1 = self.list_top + (idx - self.top) * self.step
        return 24, y1, W - 24, y1 + CARD_H

    def draw_list(self):
        cv = self.cv
        self.back_rect = None
        x_info = 26
        if self.level == 0:
            info = f"共 {len(self.items)} 个分类 · 点一下进入"
        else:
            info = f"共 {len(self.items)} 个机型 · 双击直接应用"
        if HAS_CATS and self.level == 1:
            self.back_rect = (24, HEADER_H + 4, 132, HEADER_H + 32)
            round_rect(cv, *self.back_rect, 8, fill=CARD, outline="")
            cv.create_text(78, HEADER_H + 18, text="‹ 返回分类", fill=TXT, font=self.f_sub)
            x_info = 146
        cv.create_text(x_info, HEADER_H + 18, text=info, anchor="w", fill=MUTED, font=self.f_sub)

        cur = read_current()
        for i, (name, sub) in enumerate(self.items):
            if i < self.top:
                continue
            x1, y1, x2, y2 = self.card_rect(i)
            if y2 > self.list_bottom:
                break
            if i == self.selected:
                grad_round_rect(cv, x1, y1, x2, y2, 12, ORANGE, PINK,
                                self.bg_at(y1 + CARD_H // 2))
                fg, sub_fg = "#26262a", "#4a3324"
            else:
                fill = CARD_HOVER if i == self.hover else CARD
                round_rect(cv, x1, y1, x2, y2, 12, fill=fill, outline="")
                fg, sub_fg = TXT, MUTED
            cv.create_text(x1 + 24, y1 + CARD_H // 2, text=name, anchor="w",
                           fill=fg, font=self.f_card)
            cv.create_text(x2 - 22, y1 + CARD_H // 2, text=sub, anchor="e",
                           fill=sub_fg, font=self.f_small)
            if cur and self.level == 1 and self.dtb_of(i) == cur:
                # 选中卡片为橙粉渐变，棕色需压深才看得清
                badge = BROWN_DARK if i == self.selected else BROWN
                cv.create_text(x1 + 24 + self.f_card.measure(name) + 14, y1 + CARD_H // 2,
                               text="当前", anchor="w", fill=badge, font=self.f_small)
        self.draw_scrollbar()

    def draw_scrollbar(self):
        g = self.scrollbar_geom()
        if not g:
            return
        top, h, y, thumb_h = g
        x = W - 16
        round_rect(self.cv, x - 2, top, x + 4, top + h, 3, fill="#3a3a41", outline="")
        round_rect(self.cv, x - 3, y, x + 5, y + thumb_h, 4, fill="#6f6f7a", outline="")

    # ---------- 底部 ----------
    def draw_footer(self):
        cv = self.cv
        cv.create_line(24, H - 84, W - 24, H - 84, fill="#3d3d44")
        grad_round_rect(cv, 24, H - 68, 178, H - 22, 12, ORANGE, PINK,
                        self.bg_at(H - 45), steps=48)
        label = "应用选中机型" if self.level == 1 else "进入分类"
        cv.create_text(101, H - 45, text=label, fill="#26262a", font=self.f_btn)
        round_rect(cv, 194, H - 68, 276, H - 22, 12, fill=CARD, outline="")
        cv.create_text(235, H - 45, text="退出", fill=TXT, font=self.f_btn)
        if self.message:
            cv.create_text(296, H - 45, text=self.message, anchor="w",
                           fill=(OK if self.message_ok else BAD), font=self.f_sub)
        elif self.level == 0:
            cv.create_text(296, H - 45, text="先选厂商分类，再选具体机型",
                           anchor="w", fill=MUTED, font=self.f_sub)
        else:
            cv.create_text(296, H - 45, text="选择机型后点“应用”，插回掌机重启生效",
                           anchor="w", fill=MUTED, font=self.f_sub)

    def draw(self):
        self.cv.delete("all")
        self.draw_background()
        self.draw_header()
        self.draw_list()
        self.draw_footer()

    # ---------- 交互 ----------
    def hit_card(self, y):
        if y < self.list_top or y > self.list_bottom:
            return -1
        idx = self.top + int((y - self.list_top) // self.step)
        if 0 <= idx < len(self.items) and idx < self.top + self.visible:
            _, y1, _, y2 = self.card_rect(idx)
            if y1 <= y <= y2:
                return idx
        return -1

    def on_move(self, ev):
        idx = self.hit_card(ev.y)
        if idx != self.hover:
            self.hover = idx
            self.draw()

    def on_click(self, ev):
        if 24 <= ev.x <= 178 and H - 68 <= ev.y <= H - 22:
            self.apply()
            return
        if 194 <= ev.x <= 276 and H - 68 <= ev.y <= H - 22:
            self.root.destroy()
            return
        if self.back_rect and self.back_rect[0] <= ev.x <= self.back_rect[2] \
                and self.back_rect[1] <= ev.y <= self.back_rect[3]:
            self.back()
            return
        # 滚动条：按住滑块拖动，点空白处直接跳转
        g = self.scrollbar_geom()
        if g and ev.x >= W - 24:
            top, h, y, thumb_h = g
            if ev.y < top or ev.y > top + h:
                return
            if y <= ev.y <= y + thumb_h:
                self.drag_off = ev.y - y
            else:
                self.drag_off = thumb_h // 2
                self.on_drag(ev)
            return
        idx = self.hit_card(ev.y)
        if idx >= 0 and idx != self.selected:
            self.selected = idx
            self.message = ""
            self.draw()

    def on_release(self, ev):
        self.drag_off = None

    def on_double(self, ev):
        idx = self.hit_card(ev.y)
        if idx < 0:
            return
        self.selected = idx
        if self.level == 0:
            self.enter(idx)
        else:
            self.apply()

    def enter(self, idx):
        cat = self.items[idx][0]
        self.load_level(1, cat)
        self.select_current()
        self.message = ""
        self.ensure_visible()
        self.draw()

    def back(self):
        if not (HAS_CATS and self.level == 1):
            return
        cat = self.cat
        self.load_level(0, focus_name=cat)
        self.message = ""
        self.ensure_visible()
        self.draw()

    def apply(self):
        if self.level == 0:
            self.enter(self.selected)
            return
        name = self.items[self.selected][0]
        if HAS_CATS:
            entry = self.raw[self.selected][1]
            ok, notes = core.build_extlinux_conf(entry.dtb, entry.tty, entry.overlay)
            detail = "；".join(notes)
        else:
            ok, detail = core.apply_dtb(self.raw[self.selected][1])
        self.message_ok = ok
        self.message = f"✔ {trim(name, 16)} 已应用，重启生效" if ok else f"✘ {trim(detail, 26)}"
        self.draw()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()