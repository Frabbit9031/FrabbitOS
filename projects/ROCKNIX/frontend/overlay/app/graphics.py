"""Small SDL2 renderer shared by the device and the desktop visual check."""
from __future__ import annotations

import ctypes
import math
import os
import threading
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from functools import lru_cache
from textlayout import wrap_text

if os.name == 'posix':
    os.environ.setdefault('PYSDL2_DLL_PATH', '/usr/lib')
    import sys
    # Python 图形依赖随主界面保存在 eMMC，无卡启动不再依赖 TF 上的 PortMaster。
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'vendor'))

import sdl2 as s
from sdl2 import sdlimage as img, sdlttf as ttf

# R50x 优化配色系统 v2.0 - 科技蓝主题
# 基于OKLCH色彩空间，更现代、更高级
BG = (15, 18, 23)              # 深邃墨蓝背景 #0F1217
BG_ELEVATED = (24, 28, 35)     # 卡片抬升背景 #181C23
PANEL = (31, 35, 40)           # 面板背景（保持兼容）
ACCENT = (59, 130, 246)        # 科技蓝主色 #3B82F6
ACCENT_SOFT = (96, 165, 250)   # 柔和蓝（hover） #60A5FA
TEXT = (248, 250, 252)         # 高对比度白色 #F8FAFC
TEXT_SECONDARY = (203, 213, 225) # 次要文字 #CBD5E1
MUTED = (148, 163, 184)        # 弱化文字 #94A3B8
GOLD = (234, 179, 8)           # 金色（推荐标签）#EAB308
SUCCESS = (34, 197, 94)        # 成功绿 #22C55E
WARNING = (251, 146, 60)       # 警告橙 #FB923C
LINE = (71, 85, 105)           # 分割线 #475569

# 主题相关但需要区分的用途色；用近似黑色占位，再由主题映射替换。
SHADOW = (0, 0, 1)             # 卡片投影
SCRIM = (0, 0, 2)              # 菜单遮罩
ON_ACCENT = (26, 29, 31)       # 主色按钮上的文字

# 保持向后兼容的旧名称
BG_OLD = (18, 21, 25)          # 原背景色（保留供兼容）
GOLD_OLD = (190, 169, 135)     # 原金色（保留供兼容）

# 主题只替换界面配色，不改封面、插画和游戏画面。
THEMES = (
    dict(id='future', name='科技蓝', description='深色背景配科技蓝',
         bg=(15, 18, 23), bg_elev=(24, 28, 35), panel=(31, 35, 40),
         accent=(59, 130, 246), accent_soft=(96, 165, 250),
         text=(248, 250, 252), text2=(203, 213, 225), muted=(148, 163, 184),
         gold=(234, 179, 8), line=(71, 85, 105)),
    dict(id='amber', name='暖金', description='深棕背景配暖金',
         bg=(20, 15, 9), bg_elev=(33, 24, 15), panel=(43, 32, 21),
         accent=(240, 154, 69), accent_soft=(248, 193, 120),
         text=(250, 242, 229), text2=(226, 203, 172), muted=(178, 146, 110),
         gold=(246, 176, 84), line=(92, 66, 42)),
    dict(id='forest', name='森绿', description='墨绿背景配青绿',
         bg=(10, 20, 16), bg_elev=(18, 32, 26), panel=(26, 44, 36),
         accent=(74, 190, 134), accent_soft=(122, 214, 166),
         text=(236, 248, 241), text2=(197, 224, 209), muted=(139, 174, 155),
         gold=(214, 188, 110), line=(52, 84, 69)),
    dict(id='sakura', name='樱粉', description='暗紫背景配樱花粉',
         bg=(24, 12, 19), bg_elev=(38, 21, 31), panel=(48, 28, 40),
         accent=(236, 110, 160), accent_soft=(248, 160, 196),
         text=(253, 238, 245), text2=(236, 205, 220), muted=(190, 150, 170),
         gold=(246, 168, 200), line=(96, 58, 78)),
    dict(id='pinkwhite', name='粉白', description='粉白浅色背景配樱粉',
         bg=(253, 249, 248), bg_elev=(255, 252, 251), panel=(250, 239, 239),
         accent=(214, 118, 146), accent_soft=(236, 158, 178),
         text=(74, 56, 62), text2=(108, 88, 94), muted=(152, 128, 134),
         gold=(198, 124, 142), line=(233, 213, 214), select=(250, 222, 226),
         shadow=(206, 178, 182), scrim=(252, 246, 245), on_accent=(255, 253, 252)),
    dict(id='gundam', name='高达', description='深蓝机甲配高达红与警示黄',
         bg=(12, 18, 32), bg_elev=(20, 30, 52), panel=(28, 40, 66),
         accent=(214, 48, 62), accent_soft=(240, 96, 108),
         text=(240, 245, 252), text2=(198, 210, 228), muted=(138, 156, 182),
         gold=(240, 190, 40), line=(52, 72, 108)),
)

# 设置菜单等旧模块仍使用独立色值，一并映射到当前主题。
_THEME_ALIASES = {
    (18, 21, 25): 'bg', (24, 28, 35): 'bg_elev', (27, 31, 35): 'panel',
    (31, 35, 40): 'panel', (232, 232, 226): 'text', (202, 205, 202): 'text2',
    (178, 181, 179): 'muted', (124, 130, 131): 'muted',
    (190, 169, 135): 'gold', (58, 61, 64): 'line',
    # 主界面、设置菜单和提示框里的固定灰阶一并跟随主题。
    (26, 29, 31): 'bg_elev', (30, 34, 38): 'bg_elev', (32, 38, 42): 'bg_elev',
    (35, 40, 45): 'bg_elev', (19, 20, 24): 'bg_elev',
    (43, 43, 39): 'panel', (56, 51, 42): 'panel',
    (83, 77, 64): 'panel', (37, 41, 45): 'panel',
    (67, 60, 48): 'select', (38, 42, 44): 'select',
    (38, 42, 45): 'panel', (99, 89, 70): 'line',
    (188, 194, 200): 'text2', (203, 206, 201): 'text2', (204, 207, 202): 'text2',
    (211, 213, 207): 'text2', (214, 215, 208): 'text2', (222, 220, 210): 'text2',
    (159, 164, 163): 'muted', (161, 167, 165): 'muted', (186, 193, 190): 'muted',
    (47, 52, 54): 'line', (51, 58, 65): 'line', (54, 60, 65): 'line',
    (65, 69, 72): 'line', (66, 70, 73): 'line', (76, 83, 87): 'line',
    # 各个功能页里写死的深色面板/投影，统一跟随粉白等浅色主题。
    (22, 28, 34): 'bg_elev', (26, 30, 34): 'bg_elev', (26, 31, 37): 'bg_elev',
    (44, 43, 38): 'bg_elev', (28, 32, 37): 'panel', (27, 33, 40): 'panel',
    (25, 32, 40): 'panel', (51, 66, 57): 'panel', (63, 57, 45): 'panel',
    (63, 60, 51): 'select', (76, 67, 52): 'select', (55, 54, 48): 'select',
    (55, 53, 43): 'select', (39, 63, 87): 'select',
    (47, 53, 60): 'line', (55, 60, 65): 'line', (54, 67, 60): 'line',
    (68, 72, 75): 'line',
    (226, 190, 134): 'gold', (219, 195, 141): 'gold', (149, 204, 169): 'gold',
    (147, 205, 179): 'gold',
}
_theme_id = THEMES[0]['id']
_theme_map = {}


def theme_by_id(theme_id):
    return next((theme for theme in THEMES if theme['id'] == theme_id), THEMES[0])


def current_theme():
    return _theme_id


def theme_name(theme_id=None):
    return theme_by_id(theme_id or _theme_id)['name']


def background_color():
    """当前主题的真实背景色；用于绘制浅色版设计封面等派生颜色。"""
    return theme_by_id(_theme_id)['bg']


def set_theme(theme_id):
    """切换界面配色；默认主题保持原始色值不变。"""
    global _theme_id, _theme_map
    theme = dict(theme_by_id(theme_id))
    theme.setdefault('select', theme['panel'])
    theme.setdefault('shadow', (0, 0, 0))
    theme.setdefault('scrim', (0, 0, 0))
    theme.setdefault('on_accent', (26, 29, 31))
    _theme_id = theme['id']
    if theme['id'] == THEMES[0]['id']:
        _theme_map = {}
        return
    mapping = {BG: theme['bg'], BG_ELEVATED: theme['bg_elev'], PANEL: theme['panel'],
               ACCENT: theme['accent'], ACCENT_SOFT: theme['accent_soft'],
               TEXT: theme['text'], TEXT_SECONDARY: theme['text2'],
               MUTED: theme['muted'], GOLD: theme['gold'], LINE: theme['line']}
    for rgb, key in _THEME_ALIASES.items():
        mapping[rgb] = theme[key]
    # 这三个用途色要覆盖上面的通用映射，避免被当作普通背景色。
    mapping[SHADOW] = theme['shadow']
    mapping[SCRIM] = theme['scrim']
    mapping[ON_ACCENT] = theme['on_accent']
    _theme_map = mapping


def themed(color):
    """精确匹配基础色值后替换；封面等任意颜色原样保留。"""
    if not _theme_map:
        return color
    return _theme_map.get(tuple(color[:3]), color)


def is_light():
    """浅色主题需要替换深色背景图与白色图标。"""
    return sum(theme_by_id(_theme_id)['bg']) / 3 > 140


def ui_icon_tint():
    """浅色主题下给白色 UI 图标着深色；封面与插画不经过此规则。"""
    return theme_by_id(_theme_id)['text'] if is_light() else None


def _hex(rgb):
    return '#%02x%02x%02x' % tuple(rgb[:3])


def page_theme():
    """手机网页使用的配色；键名与 game-upload.html 的 CSS 变量一致。"""
    theme = theme_by_id(_theme_id)
    gold, bg = theme['gold'], theme['bg']

    def blend(color, base, ratio):
        return tuple(round(color[i] * ratio + base[i] * (1 - ratio)) for i in range(3))

    def rgba(color, alpha):
        return 'rgba(%d,%d,%d,%.2f)' % (color[0], color[1], color[2], alpha)

    return {
        'meta': _hex(bg),
        'vars': {
            '--bg': _hex(bg), '--card': _hex(theme['bg_elev']),
            '--card-2': _hex(theme['panel']), '--line': _hex(theme['line']),
            '--text': _hex(theme['text']), '--text2': _hex(theme['text2']),
            '--muted': _hex(theme['muted']), '--gold': _hex(gold),
            '--gold-dim': _hex(blend(gold, bg, 0.55)),
            '--ok': _hex((147, 192, 107)), '--warn': _hex((240, 154, 69)),
            '--bad': _hex((226, 112, 74)), '--info': _hex(theme['accent_soft']),
            '--input': _hex(theme['bg_elev']), '--track': _hex(theme['panel']),
            '--btn-a': _hex(theme['accent_soft']), '--btn-b': _hex(theme['accent']),
            '--btn-text': _hex(bg),
            '--next-bg': rgba(gold, .10), '--next-line': rgba(gold, .30),
            '--next-text': _hex(theme['text2']),
            '--gold-line': rgba(gold, .35), '--glow1': rgba(gold, .28),
            '--glow2': rgba(blend(gold, bg, 0.45), .18),
            '--hero-a': rgba(gold, .10), '--hero-b': rgba(gold, .02),
            '--warn-ring': rgba(gold, .15), '--pick-bg': rgba(gold, .05),
            '--pick-active': rgba(gold, .12), '--focus-ring': rgba(gold, .50),
            '--info-bg': rgba(theme['accent_soft'], .14), '--radius': '20px',
        }}


def error():
    return (s.SDL_GetError() or b'Unknown SDL error').decode('utf-8', 'replace')


class Canvas:
    def __init__(self, assets, desktop=False):
        self.assets = Path(assets)
        self.desktop = desktop
        self.window = self.renderer = None
        self.fonts = {}
        self.textures = OrderedDict()
        self.images = OrderedDict()
        self.shapes = OrderedDict()
        # 封面 JPEG 解码(~17ms/张)放到后台线程，渲染线程只做廉价的纹理上传，
        # 避免游戏目录滚动/翻页时同步解码造成卡顿。surface 仅在后台线程创建，
        # 渲染线程从这里取走并上传为 texture，全程不跨线程触碰 renderer。
        self._surf_cache = OrderedDict()
        self._warm_inflight = set()
        self._uploaded = set()
        self._warm_cond = threading.Condition()
        self._warm_queue = []
        self._warm_stop = False
        self._warm_thread = threading.Thread(target=self._warm_loop, name='r50x-warm', daemon=True)
        self._warm_thread.start()
        self.width, self.height = 1024, 768
        self.output_size = (1024, 768)
        self.offset_x = 0
        self.open()

    def open(self):
        s.SDL_SetHint(s.SDL_HINT_RENDER_SCALE_QUALITY, b'1')
        s.SDL_SetHint(b'SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS', b'1')
        if s.SDL_Init(s.SDL_INIT_VIDEO | s.SDL_INIT_JOYSTICK | s.SDL_INIT_EVENTS) != 0:
            raise RuntimeError('SDL initialization: ' + error())
        if ttf.TTF_Init() != 0:
            raise RuntimeError('Font initialization: ' + error())
        img.IMG_Init(img.IMG_INIT_PNG | img.IMG_INIT_JPG)
        flags = s.SDL_WINDOW_SHOWN
        if not self.desktop:
            flags |= s.SDL_WINDOW_FULLSCREEN_DESKTOP
        self.window = s.SDL_CreateWindow('FrabbitOS'.encode(), s.SDL_WINDOWPOS_CENTERED,
                                         s.SDL_WINDOWPOS_CENTERED, 1024, 768, flags)
        if not self.window:
            raise RuntimeError('Display initialization: ' + error())
        self.renderer = s.SDL_CreateRenderer(self.window, -1, s.SDL_RENDERER_ACCELERATED | s.SDL_RENDERER_PRESENTVSYNC)
        if not self.renderer:
            self.renderer = s.SDL_CreateRenderer(self.window, -1, s.SDL_RENDERER_SOFTWARE)
        if not self.renderer:
            raise RuntimeError('Renderer initialization: ' + error())
        info = s.SDL_RendererInfo()
        self.vsync = False
        self.renderer_name = 'unknown'
        if s.SDL_GetRendererInfo(self.renderer, ctypes.byref(info)) == 0:
            self.vsync = bool(info.flags & s.SDL_RENDERER_PRESENTVSYNC)
            self.renderer_name = (info.name or b'unknown').decode('ascii', 'replace')
        self._layout_ready = False
        self.update_layout()
        s.SDL_SetRenderDrawBlendMode(self.renderer, s.SDL_BLENDMODE_BLEND)
        s.SDL_ShowCursor(s.SDL_DISABLE)
        s.SDL_StartTextInput()
        # 游戏退出时 close() 已经停掉解码线程，重新打开显示后必须重启它。
        if not (self._warm_thread and self._warm_thread.is_alive()):
            self._warm_stop = False
            self._warm_thread = threading.Thread(target=self._warm_loop, name='r50x-warm', daemon=True)
            self._warm_thread.start()

    def update_layout(self):
        """Keep square pixels and extend the logical canvas on wide displays."""
        w, h = ctypes.c_int(), ctypes.c_int()
        if s.SDL_GetRendererOutputSize(self.renderer, ctypes.byref(w), ctypes.byref(h)) != 0:
            return False
        if not (0 < w.value <= 8192 and 0 < h.value <= 8192):
            return False
        width = max(1024, round(768 * w.value / h.value))
        changed = (width, 768) != (self.width, self.height)
        if self.output_size != (w.value, h.value) or not getattr(self, '_layout_ready', False):
            if s.SDL_RenderSetLogicalSize(self.renderer, width, 768) != 0:
                raise RuntimeError('Display layout: ' + error())
            self.width, self.height = width, 768
            self.output_size = (w.value, h.value)
            self._layout_ready = True
        return changed

    @contextmanager
    def centered(self, right=False):
        # Forms and readers keep a readable line length on the expanded backdrop.
        previous = self.offset_x
        self.offset_x = (self.width - 1024) / (1 if right else 2)
        try:
            yield
        finally:
            self.offset_x = previous

    def close(self):
        self._stop_warmer()
        with self._warm_cond:
            for surface in self._surf_cache.values():
                if surface:
                    s.SDL_FreeSurface(surface)
            self._surf_cache.clear()
            # 纹理销毁后这些标记必须一起清掉，否则 resume 后封面不会再入队。
            self._uploaded.clear()
            self._warm_inflight.clear()
            self._warm_queue.clear()
        for texture, *_ in (list(self.textures.values()) + [v for v in self.images.values() if v]
                            + list(self.shapes.values())):
            s.SDL_DestroyTexture(texture)
        self.textures.clear()
        self.images.clear()
        self.shapes.clear()
        for font in self.fonts.values():
            ttf.TTF_CloseFont(font)
        self.fonts.clear()
        if self.renderer:
            s.SDL_DestroyRenderer(self.renderer)
        if self.window:
            s.SDL_DestroyWindow(self.window)
        self.renderer = self.window = None
        img.IMG_Quit()
        ttf.TTF_Quit()
        s.SDL_Quit()

    def font(self, size, bold=False):
        size = int(size)
        key = (size, bold)
        if key not in self.fonts:
            medium = self.assets / 'identity/NotoSansSC-Medium.otf'
            if not medium.is_file():
                medium = self.assets / 'collection/NotoSansSC-Medium.otf'
            filename = medium if bold and medium.is_file() else self.assets / 'NotoSansSC-Regular.ttf'
            font = ttf.TTF_OpenFont(os.fsencode(filename), size)
            if not font:
                raise RuntimeError('Chinese font: ' + error())
            self.fonts[key] = font
        return self.fonts[key]

    def clear(self):
        s.SDL_SetRenderDrawColor(self.renderer, *themed(BG), 255)
        s.SDL_RenderClear(self.renderer)

    def rect(self, x, y, w, h, color, alpha=255, border=False):
        if w <= 0 or h <= 0:
            return
        color = themed(color)
        s.SDL_SetRenderDrawColor(self.renderer, *color[:3], alpha)
        # Legacy full-width overlays must cover the wide backdrop too.
        if x == 0 and w == 1024 and self.offset_x and not border:
            x, w = -self.offset_x, self.width
        rectangle = s.SDL_Rect(round(x + self.offset_x), round(y), round(w), round(h))
        (s.SDL_RenderDrawRect if border else s.SDL_RenderFillRect)(self.renderer, ctypes.byref(rectangle))

    def line(self, x1, y1, x2, y2, color, alpha=255):
        color = themed(color)
        s.SDL_SetRenderDrawColor(self.renderer, *color[:3], alpha)
        s.SDL_RenderDrawLine(self.renderer, round(x1 + self.offset_x), round(y1), round(x2 + self.offset_x), round(y2))

    def round_rect(self, x, y, w, h, radius, color, alpha=255):
        color = themed(color)
        width, height = round(w), round(h)
        radius = int(min(radius, width / 2, height / 2))
        if radius <= 0:
            self.rect(x, y, w, h, color, alpha)
            return
        key = (width, height, radius)
        if key not in self.shapes:
            surface = s.SDL_CreateRGBSurfaceWithFormat(0, width, height, 32, s.SDL_PIXELFORMAT_ARGB8888)
            if not surface:
                self.rect(x, y, w, h, color, alpha)
                return
            s.SDL_FillRect(surface, None, s.SDL_MapRGBA(surface.contents.format, 255, 255, 255, 255))
            self.mask_corners(surface, radius)
            texture = s.SDL_CreateTextureFromSurface(self.renderer, surface)
            s.SDL_FreeSurface(surface)
            if not texture:
                self.rect(x, y, w, h, color, alpha)
                return
            s.SDL_SetTextureBlendMode(texture, s.SDL_BLENDMODE_BLEND)
            self.shapes[key] = (texture, width * height * 4)
            while len(self.shapes) > 64 or sum(value[1] for value in self.shapes.values()) > 16 * 1024 * 1024:
                s.SDL_DestroyTexture(self.shapes.popitem(last=False)[1][0])
        texture, _ = self.shapes[key]
        self.shapes.move_to_end(key)
        s.SDL_SetTextureColorMod(texture, *color[:3])
        s.SDL_SetTextureAlphaMod(texture, alpha)
        destination = s.SDL_Rect(round(x + self.offset_x), round(y), width, height)
        s.SDL_RenderCopy(self.renderer, texture, None, ctypes.byref(destination))

    def clip(self, rectangle=None):
        rect = s.SDL_Rect(round(rectangle[0] + self.offset_x), *map(round, rectangle[1:])) if rectangle else None
        s.SDL_RenderSetClipRect(self.renderer, ctypes.byref(rect) if rect else None)

    @lru_cache(maxsize=8192)
    def measure(self, text, size, bold=False):
        width, height = ctypes.c_int(), ctypes.c_int()
        ttf.TTF_SizeUTF8(self.font(size, bold), str(text).encode('utf-8'), ctypes.byref(width), ctypes.byref(height))
        return width.value, height.value

    @lru_cache(maxsize=4096)
    def fit(self, text, size, width, bold=False):
        text = str(text).replace('\n', ' ')
        if self.measure(text, size, bold)[0] <= width:
            return text
        while text and self.measure(text + '…', size, bold)[0] > width:
            text = text[:-1]
        return text + '…'

    def text(self, value, x, y, size=20, color=TEXT, width=None, alpha=255, align='left', bold=False):
        value = str(value)
        color = themed(color)
        if width:
            value = self.fit(value, size, width, bold)
        if not value:
            return 0
        key = (value, size, tuple(color[:3]), bold)
        if key not in self.textures:
            surface = ttf.TTF_RenderUTF8_Blended(self.font(size, bold), value.encode('utf-8'), s.SDL_Color(*color[:3], 255))
            if not surface:
                return 0
            texture = s.SDL_CreateTextureFromSurface(self.renderer, surface)
            dimensions = surface.contents.w, surface.contents.h
            s.SDL_FreeSurface(surface)
            if not texture:
                return 0
            s.SDL_SetTextureBlendMode(texture, s.SDL_BLENDMODE_BLEND)
            self.textures[key] = (texture, *dimensions)
            if len(self.textures) > 320:
                old, *_ = self.textures.popitem(last=False)[1]
                s.SDL_DestroyTexture(old)
        texture, w, h = self.textures[key]
        self.textures.move_to_end(key)
        s.SDL_SetTextureAlphaMod(texture, alpha)
        if align == 'center':
            x -= w / 2
        elif align == 'right':
            x -= w
        rect = s.SDL_Rect(round(x + self.offset_x), round(y), w, h)
        s.SDL_RenderCopy(self.renderer, texture, None, ctypes.byref(rect))
        return w

    @lru_cache(maxsize=4096)
    def wrapped(self, value, width, size=18, lines=None, bold=False):
        return tuple(wrap_text(str(value), width, lambda text: self.measure(text, size, bold)[0],
                               max_lines=lines))

    def paragraph(self, value, x, y, width, size=18, color=MUTED, lines=5, gap=11, bold=False):
        rows = self.wrapped(str(value), width, size, lines, bold)
        for index, row in enumerate(rows):
            self.text(row, x, y + index * (size + gap), size, color, bold=bold)
        return len(rows) * (size + gap)

    def release_images(self, paths):
        """按明确路径释放图库纹理；其他页面缓存保持原样。"""
        paths = {str(path) for path in paths}
        for key in list(self.images):
            source = key[0] if isinstance(key, tuple) else key
            if source in paths:
                value = self.images.pop(key)
                if value:
                    s.SDL_DestroyTexture(value[0])
        with self._warm_cond:
            for key in list(self._surf_cache):
                source = key[0] if isinstance(key, tuple) else key
                if source in paths:
                    surface = self._surf_cache.pop(key)
                    if surface:
                        s.SDL_FreeSurface(surface)
            for key in list(self._uploaded):
                source = key[0] if isinstance(key, tuple) else key
                if source in paths:
                    self._uploaded.discard(key)

    def _evict_images(self):
        # 封面纹理 428x536 ARGB≈0.9MB；RK3562 内存充足，扩大 LRU 减少回滚重解码。
        while len(self.images) > 96:
            old_key, old = self.images.popitem(last=False)
            if old:
                s.SDL_DestroyTexture(old[0])
            # 淘汰后允许重新入队预热，否则滚回的封面会一直停留在占位。
            with self._warm_cond:
                self._uploaded.discard(old_key)

    def warm_image(self, path, rounded):
        """请求后台线程预解码封面；已缓存/已在队列则忽略。仅渲染线程调用。"""
        if not path:
            return
        key = (str(path), rounded) if rounded else str(path)
        if key in self.images:
            return
        with self._warm_cond:
            if key in self._uploaded or key in self._warm_inflight or key in self._surf_cache:
                return
            self._warm_inflight.add(key)
            self._warm_queue.append((str(path), rounded, key))
            self._warm_cond.notify()

    def _load_surface(self, path, rounded):
        try:
            if not Path(path).is_file():
                return None
            surface = img.IMG_Load(os.fsencode(path))
            if not surface:
                return None
            if rounded:
                surface = self.rounded_surface(surface, rounded)
            return surface
        except Exception:
            return None

    def _warm_loop(self):
        while True:
            with self._warm_cond:
                while not self._warm_queue and not self._warm_stop:
                    self._warm_cond.wait(0.5)
                if self._warm_stop:
                    return
                path, rounded, key = self._warm_queue.pop(0)
            surface = self._load_surface(path, rounded)
            with self._warm_cond:
                self._warm_inflight.discard(key)
                if self._warm_stop or key in self._uploaded:
                    if surface:
                        s.SDL_FreeSurface(surface)
                    continue
                self._surf_cache[key] = surface
                self._surf_cache.move_to_end(key)
                while len(self._surf_cache) > 48:
                    _, old = self._surf_cache.popitem(last=False)
                    if old:
                        s.SDL_FreeSurface(old)

    def _stop_warmer(self):
        with self._warm_cond:
            self._warm_stop = True
            self._warm_cond.notify_all()
        thread = self._warm_thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2)

    def image(self, path, x, y, w, h, alpha=255, mode='cover', rounded=None, tint=None, defer=False):
        if not path:
            return False
        path = str(path)
        key = (path, rounded) if rounded else path
        # 后台线程已解码好的 surface 在渲染线程上传为纹理（廉价）。
        ready = None
        with self._warm_cond:
            if key in self._surf_cache:
                ready = self._surf_cache.pop(key)
            if ready is not None:
                self._uploaded.add(key)
                self._warm_inflight.discard(key)
        if ready is not None:
            texture = s.SDL_CreateTextureFromSurface(self.renderer, ready)
            if texture:
                s.SDL_SetTextureBlendMode(texture, s.SDL_BLENDMODE_BLEND)
                self.images[key] = (texture, ready.contents.w, ready.contents.h)
                self._evict_images()
            s.SDL_FreeSurface(ready)
        if key not in self.images:
            if defer:
                # 未就绪则先显示占位，下一帧后台解码完成后再出现，避免阻塞渲染。
                self.warm_image(path, rounded)
                return False
            # SVG assets are converted during packaging; the device only decodes PNG/JPEG.
            surface = img.IMG_Load(os.fsencode(path)) if Path(path).is_file() else None
            value = None
            if surface:
                if rounded:
                    surface = self.rounded_surface(surface, rounded)
                texture = s.SDL_CreateTextureFromSurface(self.renderer, surface)
                if texture:
                    s.SDL_SetTextureBlendMode(texture, s.SDL_BLENDMODE_BLEND)
                    value = (texture, surface.contents.w, surface.contents.h)
                s.SDL_FreeSurface(surface)
            self.images[key] = value
            with self._warm_cond:
                self._uploaded.add(key)
                self._warm_inflight.discard(key)
            self._evict_images()
        value = self.images[key]
        self.images.move_to_end(key)
        if not value:
            return False
        texture, iw, ih = value
        if tint is None and 'assets/collection' in str(path).replace('\\', '/'):
            tint = ui_icon_tint()
        s.SDL_SetTextureColorMod(texture, *(themed(tint) if tint else (255, 255, 255)))
        s.SDL_SetTextureAlphaMod(texture, alpha)
        source = s.SDL_Rect(0, 0, iw, ih)
        if mode == 'contain':
            scale = min(w / iw, h / ih)
            dw, dh = iw * scale, ih * scale
            destination = s.SDL_Rect(round(x + self.offset_x + (w - dw) / 2), round(y + (h - dh) / 2), round(dw), round(dh))
        else:
            scale = max(w / iw, h / ih)
            sw, sh = min(iw, w / scale), min(ih, h / scale)
            source = s.SDL_Rect(round((iw - sw) / 2), round((ih - sh) / 2), round(sw), round(sh))
            destination = s.SDL_Rect(round(x + self.offset_x), round(y), round(w), round(h))
        s.SDL_RenderCopy(self.renderer, texture, ctypes.byref(source), ctypes.byref(destination))
        return True

    @staticmethod
    def rounded_surface(surface, shape):
        # Prepare rounded corners once on load, keeping per-frame work on the GPU.
        width, height, radius = (int(value * 2) for value in shape)
        output = s.SDL_CreateRGBSurfaceWithFormat(0, width, height, 32, s.SDL_PIXELFORMAT_ARGB8888)
        if not output:
            return surface
        converted = s.SDL_ConvertSurfaceFormat(surface, s.SDL_PIXELFORMAT_ARGB8888, 0)
        if not converted:
            s.SDL_FreeSurface(output)
            return surface
        iw, ih = surface.contents.w, surface.contents.h
        scale = max(width / iw, height / ih)
        sw, sh = width / scale, height / scale
        source = s.SDL_Rect(round((iw - sw) / 2), round((ih - sh) / 2), round(sw), round(sh))
        s.SDL_SetSurfaceBlendMode(converted, s.SDL_BLENDMODE_NONE)
        result = s.SDL_BlitScaled(converted, ctypes.byref(source), output, None)
        s.SDL_FreeSurface(converted)
        if result != 0:
            s.SDL_FreeSurface(output)
            return surface
        s.SDL_FreeSurface(surface)
        Canvas.mask_corners(output, radius)
        s.SDL_SetSurfaceBlendMode(output, s.SDL_BLENDMODE_BLEND)
        return output

    @staticmethod
    def mask_corners(output, radius):
        width, height = output.contents.w, output.contents.h
        stride = output.contents.pitch // 4
        pixels = ctypes.cast(output.contents.pixels, ctypes.POINTER(ctypes.c_uint32))
        for yy in range(radius):
            for xx in range(radius):
                distance = math.hypot(radius - xx - .5, radius - yy - .5)
                coverage = max(0, min(1, radius - distance + .5))
                if coverage >= 1:
                    continue
                for px, py in ((xx, yy), (width-xx-1, yy), (xx, height-yy-1), (width-xx-1, height-yy-1)):
                    offset = py * stride + px
                    old = pixels[offset]
                    pixels[offset] = (old & 0x00ffffff) | (round((old >> 24) * coverage) << 24)

    def fade(self, x, y, w, h, color=BG, horizontal=False, reverse=False, maximum=255):
        count = int(w if horizontal else h)
        for index in range(0, count, 4):
            fraction = index / max(count - 1, 1)
            if reverse:
                fraction = 1 - fraction
            self.rect(x + (index if horizontal else 0), y + (0 if horizontal else index),
                      min(4, count - index) if horizontal else w,
                      h if horizontal else min(4, count - index), color, round(fraction * maximum))

    def heart(self, x, y, active=False, scale=1):
        refined = self.assets / 'collection' / ('heart-filled.png' if active else 'heart.png')
        if self.image(refined, x-3*scale, y-3*scale, 24*scale, 24*scale, mode='contain'):
            return
        # Outline drawn locally: independent of font symbol coverage.
        points = [(0, 3), (3, 0), (6, 0), (9, 3), (12, 0), (15, 0), (18, 3),
                  (18, 8), (9, 17), (0, 8), (0, 3)]
        color = GOLD if active else MUTED
        for first, second in zip(points, points[1:]):
            self.line(x + first[0] * scale, y + first[1] * scale,
                      x + second[0] * scale, y + second[1] * scale, color)
        if active:
            self.rect(x + 5 * scale, y + 5 * scale, 9 * scale, 5 * scale, GOLD)

    def present(self):
        s.SDL_RenderPresent(self.renderer)

    def screenshot(self, path):
        # Readback always uses physical pixels, independently of logical layout.
        width, height = ctypes.c_int(), ctypes.c_int()
        if s.SDL_GetRendererOutputSize(self.renderer, ctypes.byref(width), ctypes.byref(height)) != 0:
            raise RuntimeError('Screenshot dimensions: ' + error())
        width, height = width.value, height.value
        if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= 16777216):
            raise RuntimeError('Screenshot output dimensions are unsupported')
        surface = s.SDL_CreateRGBSurfaceWithFormat(0, width, height, 32, s.SDL_PIXELFORMAT_ARGB8888)
        if not surface:
            raise RuntimeError('Screenshot allocation: ' + error())
        try:
            # Explicit bounds remain safe even if an HDMI mode change races this capture.
            rect = s.SDL_Rect(0, 0, width, height)
            if s.SDL_RenderReadPixels(self.renderer, ctypes.byref(rect), s.SDL_PIXELFORMAT_ARGB8888,
                                      surface.contents.pixels, surface.contents.pitch) != 0:
                raise RuntimeError('Screenshot readback: ' + error())
            if s.SDL_SaveBMP(surface, os.fsencode(path)) != 0:
                raise RuntimeError('Screenshot save: ' + error())
        finally:
            s.SDL_FreeSurface(surface)
