#!/usr/bin/env python3
"""R50X native frontend; launch from Ports or the supervised boot service."""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from collections import OrderedDict

BOOT_STARTED = time.monotonic()
from graphics import Canvas, s, BG, PANEL, TEXT, MUTED, GOLD, LINE, set_theme, is_light, SHADOW, SCRIM, ON_ACCENT, background_color
from storage_layout import DATA_ROOT, probe_card, require_card, CardUnavailable

HERE = Path(__file__).resolve().parent
VERSION = '0.8.8.2-emmc'
GRID_COLUMNS = 4
CARD_W, CARD_H, CARD_STEP = 214, 268, 240
RECENT_H = 152
GRID_ROW_STEP, CARD_EXTENT = 376, 358
CONTENT_BOTTOM = 694
MENU = ['搜索游戏', '我的收藏', '全部平台', '界面设置', '关于 FrabbitOS']
KEYS = list('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789') + ['空格', '删除', '清空', '查看结果']


def boot_mark(stage):
    """把真实启动时间写入 boot-session.log，便于核对画面出现的时刻。"""
    try:
        uptime = Path('/proc/uptime').read_text().split()[0]
    except OSError:
        uptime = '--'
    print('R50X_TIMING', stage, 'uptime=' + uptime,
          'main_seconds=' + str(round(time.monotonic() - BOOT_STARTED, 3)), flush=True)


def load_application_modules():
    """封面显示后再加载业务模块，避免导入过程一直黑屏。"""
    global Library, atomic_json, move_grid, LibraryRuntime, load_catalog
    global SECTIONS, SECTIONS_LIGHT, clean_title, platform_icon, power_visual, read_power
    global load_overrides, override_path, designed_style, edition_label
    global load_descriptions, content_for, SettingsController, PocketMedia
    global ScreenshotGallery, GameTransferUI, UpdateTransferUI, GameManagerUI
    global managed, SupportPages, StardewBackupUI, SaveGuardSession
    from model import Library, atomic_json, move_grid
    from library_runtime import LibraryRuntime, load_catalog
    from identity import SECTIONS, SECTIONS_LIGHT, clean_title, platform_icon, power_visual
    from power_status import read_power
    from artwork import load_overrides, override_path, designed_style, edition_label
    from details import load_descriptions, content_for
    from settings_controller import SettingsController
    from pocket_media import PocketMedia
    from screenshot_gallery import ScreenshotGallery
    from game_transfer_ui import GameTransferUI
    from update_transfer_ui import UpdateTransferUI
    from game_manager_ui import GameManagerUI
    from game_manager import managed
    from support_pages import SupportPages
    from stardew_backup_ui import StardewBackupUI
    from save_guard_session import SaveGuardSession
    boot_mark('modules_loaded')


class BootLibrary(threading.Thread):
    """后台建库线程：导入业务模块、读取目录并计算索引，供启动动画覆盖等待。"""

    def __init__(self, app):
        super().__init__(name='boot-library', daemon=True)
        self.app = app
        self.error = None

    def run(self):
        app = self.app
        try:
            load_application_modules()
            catalog, cached = load_catalog(HERE / 'catalog.json', app.data / 'library-cache.json')
            library = Library(catalog,
                              json.loads((HERE / 'design.json').read_text(encoding='utf-8')),
                              app.data / 'state.json')
            if cached and not any(g['id'] == 'unclassified' for g in library.design['genres']):
                library.design['genres'].append(dict(id='unclassified', name='其他游戏',
                                                     icon='genre-adventure', color=[153, 189, 223]))
            rows = library.rows()
            artwork = load_overrides(HERE / 'artwork.json')
            descriptions = load_descriptions(HERE / 'details_zh.json')
        except BaseException as exc:  # 界面线程需要看到真实失败原因，不能静默吞掉
            self.error = exc
            return
        app.library = library
        app.library_cache_loaded = cached
        app.rows = rows
        app.artwork = artwork
        app.descriptions = descriptions


class App:
    def __init__(self, args):
        self.args = args
        # 主界面状态留在 eMMC，电脑预览仍使用本地目录。
        self.data = Path(args.data) if args.data else (HERE / 'data' if args.desktop or args.capture else DATA_ROOT)
        self._card_state = None
        self._card_checked = 0
        self.data.mkdir(parents=True, exist_ok=True)
        try:
            saved_theme = json.loads((self.data / 'theme.json').read_text(encoding='utf-8')).get('id')
        except (OSError, ValueError, AttributeError):
            saved_theme = None
        set_theme(saved_theme or 'future')
        # 启动静态帧使用软件 KMS；此设备的硬件 GBM 静态帧会实际输出黑屏。
        if args.boot and not args.capture:
            s.SDL_SetHint(b'SDL_RENDER_DRIVER', b'software')
        self.c = Canvas(HERE / 'assets', args.desktop or bool(args.capture))
        self.c.clear()
        # 欢迎动画与建库并行：动画先出场，建库时间藏在动画里，不再重复显示提示图。
        self.intro_done = False
        self.running = True
        self.library_job = BootLibrary(self)
        self.library_job.start()
        self.bootstrap_screen()
        boot_mark('startup_screen_shown')
        self._path_cache = OrderedDict()
        self.page = 'home'
        self.row = next((i for i,r in enumerate(self.rows) if r['items']), 0)
        self.columns = [0] * len(self.rows)
        self.scroll = 0.0
        self.row_offsets = [0.0] * len(self.rows)
        self.grid = []
        self.grid_index = 0
        self.grid_scroll = 0.0
        self.grid_title = ''
        self.grid_theme = 1
        self.detail_theme = 1
        self.stack = []
        self.detail = None
        self.detail_action = 0
        self.description_scroll = 0
        self.description_lines = []
        self.menu = False
        self.menu_index = 0
        self.settings_index = 0
        self.query = ''
        self.search_keyboard = True
        self.key_index = 0
        self.exit_code = 0
        self.boot_mode = bool(getattr(args, 'boot', False))
        self.controller_error = ''
        self.toast = ''
        self.toast_until = 0
        self.volume_level = None
        self.volume_osd = None
        self.brightness_level = None
        self.brightness_osd = None
        self.mute_level = 0
        self.mute_osd = None
        self.volume_probe_at = 0
        self.last_status = 0
        self.device_status = ('--', {'percent': None, 'state': 'unknown', 'external_power': None, 'raw': {}})
        self.saved_power = None
        self.last_power_write = 0
        self.held = {}
        self.intro_skip_keys = set()
        self.joysticks = []
        self.bindings = {}
        self.last_action = 0
        self.effects = OrderedDict()
        self.frame_delta = 1 / 60
        self.frame_time = time.monotonic()
        self.ambient = None
        self.previous_ambient = None
        self.ambient_blend = 1.0
        self.open_inputs()
        self.pocket = PocketMedia(self, HERE)
        # 截图使用独立页面，复用首页导航与原生绘图。
        self.gallery = ScreenshotGallery(self)
        self.game_transfer = GameTransferUI(self, HERE)
        self.update_transfer = UpdateTransferUI(self, HERE)
        self.game_manager = GameManagerUI(self, HERE)
        # 帮助与存档恢复使用独立页面；所有文件写入由备份引擎后台执行。
        self.support = SupportPages(self, HERE)
        self.save_backups = StardewBackupUI(self, HERE)
        self.system_settings = SettingsController(self, VERSION)
        self.library.user_collections = self.system_settings.collections
        self.refresh_home_rows()
        self.system_settings.initialize_device()
        self.write_status('starting')
        self.initial_ready = False
        self.library_runtime = LibraryRuntime(self)
        boot_mark('app_initialized')
        if self.boot_mode and not self.args.capture:
            # 启动提示已完成使命；动画和主界面恢复硬件渲染。
            self.close_inputs()
            self.c.close()
            s.SDL_SetHint(b'SDL_RENDER_DRIVER', b'opengles2')
            self.c = Canvas(HERE / 'assets', self.args.desktop)
            self.open_inputs()
            boot_mark('hardware_renderer_ready')

    def bootstrap_screen(self):
        """启动画面：先放欢迎动画；建库未完成时停在末帧继续提示。"""
        if not self.args.capture:
            self.play_intro()
            if self.library_job.is_alive():
                self.play_wait()
        self.library_job.join()
        if self.library_job.error is not None:
            raise self.library_job.error

    def play_intro(self):
        """欢迎动画提前播放，与后台建库并行；设置里关闭时直接跳过。"""
        from transition import BrandClip
        try:
            enabled = json.loads((self.data / 'state.json').read_text(encoding='utf-8')).get('intro', True) is not False
        except (OSError, ValueError, AttributeError):
            enabled = True
        self.intro_done = True
        if not enabled:
            # 关闭欢迎动画时退回静态启动图，避免建库期间黑屏。
            self.c.clear()
            with self.c.centered():
                self.c.image(HERE / 'assets/transition/poster.png', 0, 0, 1024, 768, mode='contain')
                self.c.text('正在启动，请稍候…', 512, 680, 22, MUTED, align='center')
            for _ in range(3):
                self.c.present()
                s.SDL_Delay(20)
            return
        clip = BrandClip(self.c, HERE / 'assets/transition')
        start = time.monotonic()
        event = s.SDL_Event()
        outcome = 'completed'
        boot_mark('intro_started')
        try:
            while time.monotonic() - start < clip.duration and self.running:
                while s.SDL_PollEvent(ctypes.byref(event)):
                    if event.type == s.SDL_QUIT:
                        self.running = False
                        outcome = 'quit'
                        return
                    if event.type in (s.SDL_JOYBUTTONDOWN, s.SDL_KEYDOWN):
                        outcome = 'skipped'
                        return
                with self.c.centered():
                    drawn = clip.draw(time.monotonic() - start)
                if not drawn:
                    outcome = 'missing-media'
                    return
                self.c.present()
                s.SDL_Delay(16)
        finally:
            clip.close()
            self.log_event('intro', result=outcome, seconds=round(time.monotonic() - start, 3),
                           draws=clip.drawn, fallbacks=clip.fallbacks)

    def play_wait(self):
        """停在动画末帧并显示动态提示，避免再闪一张加载图。"""
        last = HERE / 'assets/transition/intro-071.jpg'
        if not last.is_file():
            last = HERE / 'assets/transition/poster.png'
        event = s.SDL_Event()
        while self.library_job.is_alive() and self.running:
            while s.SDL_PollEvent(ctypes.byref(event)):
                if event.type == s.SDL_QUIT:
                    self.running = False
                    return
            dots = '…' * (1 + int(time.monotonic() * 2) % 3)
            self.c.clear()
            with self.c.centered():
                self.c.image(last, 0, 0, 1024, 768, mode='contain')
                self.c.text('正在载入游戏库' + dots, 512, 680, 22, MUTED, align='center')
            self.c.present()
            s.SDL_Delay(120)

    def refresh_home_rows(self):
        self.rows = self.library.rows()
        self.row = min(self.row, len(self.rows)-1)
        if not self.rows[self.row]['items']:
            self.row = next((i for i,r in enumerate(self.rows) if r['items']), 0)
        for index, row in enumerate(self.rows):
            self.columns[index] = min(self.columns[index], max(0, len(row['items']) - 1))

    def move_home_row(self, delta):
        visible = [i for i,r in enumerate(self.rows) if r['items']]
        if not visible: return
        pos = visible.index(self.row) if self.row in visible else 0
        self.row = visible[max(0,min(len(visible)-1,pos+delta))]

    def write_status(self, stage, **extra):
        from launcher import controllers_from_args
        info = {'app': 'R50X', 'version': VERSION, 'stage': stage,
                'timestamp': time.time(), 'screen': [self.c.width, self.c.height], 'output': list(self.c.output_size), 'page': self.page,
                'games': len(self.library.games), 'inputs': self.input_info,
                'launch_mode': 'boot' if self.boot_mode else 'ports',
                'controller_error': self.controller_error,
                'controllers_received': bool(controllers_from_args(self.args.es_args)),
                'power': self.device_status[1]}
        info.update(extra)
        atomic_json(self.data / 'status.json', info)

    def log_event(self, kind, **data):
        path = self.data / 'events.jsonl'
        if path.exists() and path.stat().st_size > 512 * 1024:
            os.replace(path, self.data / 'events.previous.jsonl')
        with path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'time': time.time(), 'event': kind, **data}, ensure_ascii=False) + '\n')

    def open_inputs(self):
        from inputmap import InputMapper
        self.joysticks = []
        self.bindings = {}
        self.input_info = []
        input_path = Path('/storage/.config/emulationstation/es_input.cfg')
        if self.args.input_config:
            input_path = Path(self.args.input_config)
        for index in range(s.SDL_NumJoysticks()):
            joystick = s.SDL_JoystickOpen(index)
            if not joystick:
                continue
            self.joysticks.append(joystick)
            raw_name = s.SDL_JoystickName(joystick) or b'gamepad'
            name = raw_name.decode('utf-8', 'replace')
            guid_buffer = ctypes.create_string_buffer(33)
            s.SDL_JoystickGetGUIDString(s.SDL_JoystickGetGUID(joystick), guid_buffer, 33)
            guid = guid_buffer.value.decode('ascii')
            instance = s.SDL_JoystickInstanceID(joystick)
            try:
                binding = InputMapper.from_es_config(input_path, name, guid, instance_id=instance)
                s.SDL_JoystickUpdate()
                binding.block_current_state(
                    buttons=[s.SDL_JoystickGetButton(joystick, i)
                             for i in range(s.SDL_JoystickNumButtons(joystick))],
                    axes=[s.SDL_JoystickGetAxis(joystick, i)
                          for i in range(s.SDL_JoystickNumAxes(joystick))],
                    hats=[s.SDL_JoystickGetHat(joystick, i)
                          for i in range(s.SDL_JoystickNumHats(joystick))],
                )
                self.bindings[instance] = binding
            except (ValueError, OSError) as exc:
                self.log_event('input_unmapped', name=name, reason=str(exc))
            self.input_info.append({'index': index, 'instance': instance, 'name': name, 'guid': guid,
                                    'buttons': s.SDL_JoystickNumButtons(joystick),
                                    'axes': s.SDL_JoystickNumAxes(joystick),
                                    'hats': s.SDL_JoystickNumHats(joystick)})
        s.SDL_JoystickEventState(s.SDL_ENABLE)
        s.SDL_FlushEvents(s.SDL_FIRSTEVENT, s.SDL_LASTEVENT)
        self.held.clear()
        from controller_payload import build_controller_payload, ControllerPayloadError
        self.args.es_args = [arg for arg in self.args.es_args if not arg.startswith('--controllers=')]
        try:
            payload = build_controller_payload(self.input_info)
            self.args.es_args.append('--controllers=' + payload)
            self.controller_error = ''
        except ControllerPayloadError as exc:
            self.controller_error = str(exc)

    def close_inputs(self):
        for joystick in self.joysticks:
            s.SDL_JoystickClose(joystick)
        self.joysticks = []
        self.bindings.clear()
        self.held.clear()

    def suspend(self):
        self.pocket.close()
        self.gallery.close()
        self.game_transfer.close()
        self.update_transfer.close()
        self.close_inputs()
        self.c.close()

    def resume(self):
        # 3DS 等独立模拟器退出后，DRM/GBM 的释放比 RetroArch 慢。
        # 立刻重建 SDL 偶发抢不到显示，会触发回退原系统，出现两个界面交替闪屏。
        # 这里等显示真正可用后再重建，并主动丢弃模拟器残留的旧帧。
        last = None
        for attempt in range(12):
            try:
                self.c.open()
                break
            except Exception as exc:
                last = exc
                s.SDL_Quit()
                # SDL_Quit 已销毁可能创建到一半的窗口/渲染器，清空避免留下野指针。
                self.c.window = self.c.renderer = None
                s.SDL_Delay(300 + attempt * 100)
        else:
            raise RuntimeError('display restore failed: ' + str(last))
        for _ in range(2):
            self.c.clear()
            self.c.present()
            s.SDL_Delay(40)
        self.open_inputs()

    def notify(self, message):
        self.toast = message
        self.toast_until = time.monotonic() + 3.5

    def selected(self):
        if self.page in ('detail', 'description'):
            return self.detail
        if self.page == 'home':
            items = self.rows[self.row]['items']
            item = items[self.columns[self.row]] if items else None
            return item if self.rows[self.row]['kind'] == 'games' else None
        if self.page in ('grid', 'search'):
            return self.grid[self.grid_index] if self.grid else None
        return None

    def favorite(self):
        game = self.selected()
        if not game or game.get('unavailable'):
            return
        active = self.library.toggle_favorite(game)
        if self.page == 'grid' and self.grid_title == '我的收藏':
            self.grid = self.library.favorites()
            self.grid_index = min(self.grid_index, max(0, len(self.grid) - 1))
        for snapshot in self.stack:
            if snapshot['page'] == 'grid' and snapshot['grid_title'] == '我的收藏':
                snapshot['grid'] = self.library.favorites()
                snapshot['grid_index'] = min(snapshot['grid_index'], max(0, len(snapshot['grid']) - 1))
        self.notify('已加入收藏' if active else '已取消收藏')

    def snapshot_navigation(self):
        return {'page': self.page, 'grid': self.grid, 'grid_index': self.grid_index,
                'grid_title': self.grid_title, 'grid_scroll': self.grid_scroll,
                'search_keyboard': self.search_keyboard, 'detail': self.detail,
                'detail_action': self.detail_action, 'grid_theme': self.grid_theme,
                'detail_theme': self.detail_theme, 'description_scroll': self.description_scroll,
                'description_lines': self.description_lines}

    def back(self):
        if self.menu:
            self.menu = False
        elif self.stack:
            for key, value in self.stack.pop().items():
                setattr(self, key, value)
        elif self.page != 'home':
            self.page = 'home'
        else:
            self.system_settings.open('power')

    def show_grid(self, title, games, theme=None):
        """所有普通游戏列表统一过滤隐藏项，原系统专辑入口也遵循本前端偏好。"""
        next_theme = self.theme_index() if theme is None else theme
        self.stack.append(self.snapshot_navigation())
        self.page = 'grid'
        self.grid_theme = next_theme
        self.grid_title, self.grid = title, self.library.visible_games(games)
        self.grid_index = 0
        self.grid_scroll = 0

    def show_detail(self, game):
        if not game:
            return
        if game.get('unavailable'):
            self.notify('机器里尚未匹配到这款游戏')
            return
        self.stack.append(self.snapshot_navigation())
        self.detail_theme = self.theme_index()
        self.page, self.detail = 'detail', game
        self.detail_action = 0

    @staticmethod
    def enhanced_stardew(game):
        # Match the known enhanced entry, never a title or the unmodified 1615 port.
        known = set()
        # TongNianOS 的移植脚本放在 ports 下；只有带存档保护组件的安装才按增强版处理。
        if Path('/storage/roms/ports/stardewvalleymainline/Mods/TYM.SaveGuard/manifest.json').is_file():
            known |= {'/storage/roms/ports/StardewValleyMainline.sh',
                      '/roms/ports/StardewValleyMainline.sh'}
        return bool(game and game.get('system') == 'ports' and
                    str(game.get('rom') or game.get('path') or '') in known)

    def draw_stardew_startup_notice(self, elapsed=0):
        c = self.c
        c.update_layout()
        c.clear()
        if is_light():
            # 浅色主题不铺深色背景图，避免启动提示页大面积发黑。
            pink = HERE / 'assets/polish/background-pink.png'
            if pink.is_file():
                c.image(pink, 0, 0, c.width, 768)
            else:
                c.rect(0, 0, c.width, 768, BG)
        else:
            c.image(HERE / 'assets/polish/background-charcoal.png', 0, 0, c.width, 768)
        c.image(HERE / 'assets/collection/r50x-matte-220.png', 42, 36, 220, 32, mode='contain')
        c.line(42, 104, c.width-42, 104, LINE)
        c.round_rect(48, 164, c.width-96, 454, 16, PANEL)
        c.text('星露谷增强版', c.width/2, 199, 40, GOLD, align='center', bold=True)
        c.text('每次启动都需要较长时间加载 Mod', c.width/2, 286, 28, TEXT, align='center')
        c.text('加载期间可能出现黑屏，请耐心等待', c.width/2, 346, 26, MUTED, align='center')
        c.text('请勿重复启动或关机', c.width/2, 398, 26, MUTED, align='center')
        dots = '.' * (1 + int(elapsed * 2) % 3)
        c.text('正在准备' + dots, c.width/2, 505, 30, GOLD, align='center')
        c.text('即将自动进入游戏', c.width/2, 651, 24, MUTED, align='center')

    def stardew_startup_notice(self):
        # Explain the upcoming black screen before releasing SDL to the game.
        # This is a eight-second notice, not a progress estimate or an overlay.
        start = time.monotonic()
        event = s.SDL_Event()
        while self.running and time.monotonic() - start < 8.0:
            while s.SDL_PollEvent(ctypes.byref(event)):
                if event.type == s.SDL_QUIT:
                    self.running = False
                    return False
                # Consume repeated launch keys; they must not start a second game.
            self.draw_stardew_startup_notice(time.monotonic() - start)
            self.c.present()
            s.SDL_Delay(16)
        return self.running

    def launch(self):
        # 备份或恢复期间不允许任何入口启动游戏，避免存档被边写边读。
        if self.save_backups.busy:
            self.notify('存档正在处理中，请稍后再试。')
            return
        if self.args.desktop or self.args.capture:
            self.notify('电脑预览模式：请在游戏机上启动游戏')
            return
        # 启动前实时复核，缓存中的游戏条目不能绕过缺卡和只读检查。
        try:
            require_card(writable=True)
        except CardUnavailable as exc:
            self.notify(str(exc))
            return
        if self.boot_mode and self.controller_error:
            self.notify(self.controller_error)
            return
        if not self.system_settings.startup_ready:
            self.notify('设备设置尚未就绪，请在系统设置中刷新状态')
            return
        from launcher import GameLauncher, controllers_from_args, DisplayRestoreError
        game = self.detail
        if not game or game.get('unavailable'):
            return
        # 隐藏后留下的旧详情焦点不能启动游戏，用户需从已隐藏列表恢复显示。
        if self.library.preferences.is_hidden(game):
            self.notify('此游戏已隐藏，请先到“已隐藏游戏”中恢复。')
            return
        try:
            selected = dict(game, path=game.get('rom') or game.get('path'))
            launcher = GameLauncher(controllers=controllers_from_args(self.args.es_args),
                                    log_dir=self.data / 'game-logs')
            plan = launcher.prepare(selected, core_choice=self.library.preferences.core_choice(game))
            enhanced = self.enhanced_stardew({'system': plan.system, 'rom': plan.rom})
            if enhanced and not self.save_backups.prepare_launch(game):
                return
            self.library_runtime.pause_for_game()
            if self.enhanced_stardew({'system': plan.system, 'rom': plan.rom}):
                if not self.stardew_startup_notice():
                    return
                self.log_event('startup_notice', game_id=game['id'], notice='sdv_enhanced_every_launch')
            self.write_status('launching', game_id=game['id'], game_title=game['title'])
            self.log_event('launch', game_id=game['id'])
            if not self.enhanced_stardew({'system': plan.system, 'rom': plan.rom}):
                self.notify('正在进入游戏…')
                self.render()
                self.c.present()
            start = time.monotonic()
            # 星露谷启动与恢复共用进程间锁，直到真实启动脚本结束才释放。
            if enhanced:
                with self.save_backups.engine.game_session() as snapshot_saved:
                    # 游戏保存完成时同步请求持锁备份服务；服务结束后才归还游戏会话锁。
                    with SaveGuardSession(snapshot_saved, self.data / 'stardew-backup-status.json') as protection:
                        result = launcher.run(plan, self.suspend, self.resume, env=protection.environment)
            else:
                result = launcher.run(plan, self.suspend, self.resume)
            elapsed = result.elapsed
            code = result.returncode
            self.library.record_return(game, code, elapsed)
            self.rows = self.library.rows()
            self.write_status('ready', last_game=game['id'], returncode=code, seconds=round(elapsed, 1))
            self.log_event('returned', game_id=game['id'], returncode=code, seconds=round(elapsed, 1))
            # 校验失败要给出明确售后入口，不能让客户反复尝试启动损坏文件。
            self.notify('欢迎回来' if code == 0 else
                        '星露谷运行文件未通过检查，请联系售后' if code == 24 and enhanced
                        else '游戏未正常结束，请稍后重试')
            self.save_backups.after_game(game, result)
        except DisplayRestoreError:
            raise
        except Exception as exc:
            self.log_event('launch_error', error=str(exc), traceback=traceback.format_exc())
            self.write_status('launch_error', error=str(exc))
            self.notify('暂时无法启动：' + str(exc))
        finally:
            self.library_runtime.resume_after_game()

    def pad_test(self):
        """打开系统手柄测试工具；与启动游戏一样先释放显示，退出后重建界面。"""
        if self.args.desktop or self.args.capture:
            self.notify('电脑预览模式：请在游戏机上测试手柄')
            return
        if not self.joysticks:
            self.notify('未检测到手柄，请连接后再试')
            return
        script = '/storage/.config/modules/Test Gamepad.sh'
        if not os.path.exists(script):
            self.notify('未找到系统手柄测试工具')
            return
        env = os.environ.copy()
        # 前端自带的私有库路径不能带进系统工具，否则会加载到不兼容的 SDL。
        for name in ('PYSDL2_DLL_PATH', 'PYTHONHOME', 'PYTHONPATH'):
            env.pop(name, None)
        self.log_event('pad_test')
        self.notify('正在打开手柄测试…')
        self.render()
        self.c.present()
        self.suspend()
        try:
            process = subprocess.Popen(['/bin/bash', script], env=env,
                                       stdin=subprocess.DEVNULL,
                                       start_new_session=True)
            try:
                process.wait(timeout=600)
            except subprocess.TimeoutExpired:
                # 手柄中途断开时测试程序没有退出手段，超时整组结束，避免停在黑屏。
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                self.notify('手柄测试已超时结束')
        except Exception as exc:
            self.notify('手柄测试启动失败：' + str(exc))
        finally:
            self.resume()

    def show_description(self):
        if not self.detail:
            return
        self.stack.append(self.snapshot_navigation())
        content = content_for(self.detail, self.library, self.descriptions)
        parts = [heading + '\n' + value for heading, value in content['sections']]
        self.description_lines = list(self.c.wrapped('\n\n'.join(parts), 872, 24))
        self.description_scroll = 0
        self.page = 'description'

    def activate_menu(self):
        self.menu = False
        if self.menu_index == 0:
            self.stack.append(self.snapshot_navigation())
            self.page = 'search'
            self.grid_theme = 4
            self.query, self.grid, self.grid_index = '', [], 0
            self.grid_scroll = 0
            self.search_keyboard = True
        elif self.menu_index == 1:
            self.show_grid('我的收藏', self.library.favorites(), 1)
        elif self.menu_index == 2:
            self.page = 'home'
            self.stack = []
            self.row = 5
        elif self.menu_index in (3, 4):
            self.stack.append(self.snapshot_navigation())
            # 关于页只在进入时计算一次，绘制过程中不反复遍历完整游戏库。
            if self.menu_index == 4:
                self.about_visible_count = len(self.library.visible_games(self.library.ordered_games))
            self.page = 'settings' if self.menu_index == 3 else 'about'

    def update_query(self):
        self.grid = self.library.search(self.query)
        self.grid_index = 0
        self.grid_scroll = 0

    def action(self, action):
        # 管理任务执行中先锁住所有入口，不能从设置或维护快捷键绕过。
        if not self.running:
            return
        if self.save_backups.busy:
            return
        self.last_action = time.monotonic()
        if self.game_manager.worker is not None:
            return
        if action == 'original_system':
            # Only the physical-controller sequence emits this action. Keep it
            # ahead of menus/text entry so Select/Start cannot leak into them.
            if (self.system_settings.worker is not None or self.pocket.worker is not None or
                    self.game_transfer.worker is not None or self.update_transfer.worker is not None or
                    self.game_manager.worker is not None or
                    (self.game_transfer.transfer and self.game_transfer.transfer.uploading) or
                    (self.update_transfer.transfer and not self.update_transfer.transfer.idle())):
                self.notify('设置正在处理，请稍后再试')
                return
            self.log_event('original_system_shortcut')
            self.pocket.close()
            self.gallery.close()
            self.game_transfer.close()
            self.update_transfer.close()
            self.system_settings.exit_original()
            return
        if action in ('leftanalogup', 'leftanalogdown', 'leftanalogleft', 'leftanalogright'):
            action = action.replace('leftanalog', '')
        if self.system_settings.active:
            self.system_settings.handle(action)
            return
        if self.page == 'support':
            self.support.handle(action)
            return
        if self.page == 'stardew_backups':
            self.save_backups.handle(action)
            return
        if self.page == 'game_manage':
            self.game_manager.handle(action)
            return
        if action == 'select' and self.page in ('detail','grid') and managed(self.selected()):
            self.game_manager.open(self.selected())
            return
        if self.page == 'game_transfer':
            self.game_transfer.handle(action)
            return
        if self.page == 'update_transfer':
            self.update_transfer.handle(action)
            return
        if self.page == 'gallery':
            self.gallery.handle(action)
            return
        if self.page == 'pocket':
            self.pocket.handle(action)
            return
        if action == 'start':
            self.menu = False
            self.system_settings.open()
            return
        if action == 'b':
            if self.page == 'search' and not self.search_keyboard and not self.menu:
                self.search_keyboard = True
            else:
                self.back()
            return
        # 无卡首页只保留系统菜单和返回，防止按键激活被提示页遮住的旧游戏。
        if self.page == 'home':
            card = self.card_state()
            if not card['ready'] or card['read_only']:
                if action == 'a':self.notify(card['message'])
                return
        if self.menu:
            if action in ('up', 'down'):
                self.menu_index = (self.menu_index + (1 if action == 'down' else -1)) % len(MENU)
            elif action == 'a':
                self.activate_menu()
            return
        if action == 'x':
            self.favorite()
            return
        if action == 'select':
            self.menu_index = 0
            self.activate_menu()
            return
        dx = int(action == 'right') - int(action == 'left')
        dy = int(action == 'down') - int(action == 'up')
        if self.page == 'home':
            if dy:
                self.move_home_row(dy)
            items = self.rows[self.row]['items']
            if dx:
                self.columns[self.row] = max(0, min(max(0, len(items) - 1), self.columns[self.row] + dx))
            if action in ('leftshoulder', 'rightshoulder'):
                self.move_home_row(1 if action == 'rightshoulder' else -1)
            if action == 'a' and items:
                item = items[self.columns[self.row]]
                if self.rows[self.row]['kind'] == 'games':
                    self.show_detail(item)
                elif item.get('field') == 'game_transfer':
                    if item['id'] == 'upload': self.game_transfer.open()
                    elif item['id'] == 'imported': self.game_transfer.show_games()
                elif item.get('field') == 'gallery':
                    self.gallery.open()
                elif item.get('field') == 'pocket':
                    self.pocket.open(item['id'])
                else:
                    self.show_grid(item['name'], self.library.collection(item['field'], item['id']))
        elif self.page in ('grid', 'search'):
            if self.page == 'search' and self.search_keyboard:
                self.key_index = move_grid(self.key_index, dx, dy, len(KEYS), 10)
                if action == 'a':
                    key = KEYS[self.key_index]
                    if key == '查看结果':
                        self.search_keyboard = False
                    elif key == '删除':
                        self.query = self.query[:-1]
                    elif key == '清空':
                        self.query = ''
                    else:
                        self.query = (self.query + (' ' if key == '空格' else key))[:48]
                    self.update_query()
                elif action == 'y':
                    self.query = self.query[:-1]
                    self.update_query()
                elif action == 'rightshoulder':
                    self.search_keyboard = False
            else:
                if action in ('leftshoulder', 'rightshoulder'):
                    dy = 2 if action == 'rightshoulder' else -2
                self.grid_index = move_grid(self.grid_index, dx, dy, len(self.grid), GRID_COLUMNS)
                if action == 'a' and self.grid:
                    self.show_detail(self.grid[self.grid_index])
        elif self.page == 'detail':
            if action == 'y':
                self.show_description()
                return
            self.detail_action = max(0, min(1, self.detail_action + dx + dy))
            if action == 'a':
                if self.detail_action == 0:
                    self.launch()
                elif self.detail_action == 1:
                    self.favorite()
        elif self.page == 'description':
            step = dy * 2 + dx * 11
            if action in ('leftshoulder', 'rightshoulder'):
                step = 11 if action == 'rightshoulder' else -11
            self.description_scroll = max(0, min(max(0, len(self.description_lines)-13), self.description_scroll+step))
        elif self.page == 'settings':
            self.settings_index = max(0, min(1, self.settings_index + dy))
            if action == 'a':
                key = ['motion', 'intro'][self.settings_index]
                self.library.state[key] = not self.library.state[key]
                self.library.save()

    def path_for(self, game, background=False):
        key = (id(game), bool(background))
        entry = self._path_cache.get(key)
        if entry is not None and entry[0] is game:
            self._path_cache.move_to_end(key)
            return entry[1]
        result = None
        design_id = game.get('design_id')
        if design_id:
            refined = HERE / 'assets/collection' / (('scene-' if background else 'cover-') + design_id + '.png')
            candidate = HERE / 'assets' / (('scene-' if background else 'game-') + design_id + '.png')
            if refined.is_file():
                result = refined
            elif candidate.is_file():
                result = candidate
        replacement = override_path(HERE, self.artwork.get(game['id'], {}))
        if result is None and replacement and Path(replacement).is_file() and not (background and game.get('background')):
            result = replacement
        cached = HERE / 'assets' / ('device-' + game['id'] + '.png')
        if result is None and cached.is_file():
            result = cached
        if result is None and background and game.get('background'):
            result = game['background']
        if result is None:
            result = game.get('cover') or game.get('image')
        # 强引用避免对象 id 复用；限制缓存规模，遍历大型游戏库不会持续增长。
        self._path_cache[key] = (game, result)
        self._path_cache.move_to_end(key)
        while len(self._path_cache) > 512:
            self._path_cache.popitem(last=False)
        return result

    def theme_index(self):
        if self.page == 'home':
            return self.row
        if self.page in ('detail', 'description'):
            return self.detail_theme
        if self.page in ('grid', 'search'):
            return self.grid_theme
        return 1

    def section(self, index):
        """浅色主题使用更深的板块强调色，保证粉白底上的对比度。"""
        return (SECTIONS_LIGHT if is_light() else SECTIONS)[index]

    def accent(self):
        return self.section(self.theme_index())['color']

    def display_title(self, game):
        return clean_title(self.library.title(game))

    def icon(self, name, x, y, size, color, alpha=255):
        if name == 'study-book':
            for x1,y1,x2,y2 in ((.08,.15,.5,.23),(.5,.23,.92,.15),(.08,.15,.08,.8),(.92,.15,.92,.8),(.08,.8,.5,.88),(.5,.88,.92,.8),(.5,.23,.5,.88),(.2,.38,.39,.42),(.61,.42,.8,.38),(.2,.56,.39,.6),(.61,.6,.8,.56)):
                self.c.line(x+size*x1,y+size*y1,x+size*x2,y+size*y2,color,alpha)
            return True
        return self.c.image(HERE / 'assets/identity' / (name + '.png'), x, y, size, size,
                            alpha, mode='contain', tint=color)

    def designed_cover(self, game, x, y, w, h, rounded=None, show_title=True):
        c = self.c
        plate, color = designed_style(game)
        if is_light():
            # 浅色主题用柔和的同色系粉白卡片，避免没有封面的大片游戏发黑。
            base = background_color()
            fill = tuple(round(color[i] * .14 + base[i] * .86) for i in range(3))
            if rounded:
                c.round_rect(x, y, w, h, rounded[2], fill)
            else:
                c.rect(x, y, w, h, fill)
        else:
            c.image(HERE / 'assets/library' / plate, x, y, w, h, rounded=rounded)
        if show_title:
            c.text(game.get('platform') or self.library.platform_name(game), x+14, y+13, 20, color, width=w-28)
            c.line(x+14, y+43, x+w-14, y+43, color, 75)
            c.paragraph(self.display_title(game), x+14, y+128, w-28, 24, TEXT, lines=3, gap=6)
            c.text('设计封面', x+14, y+h-29, 17, color, width=w-28)

    def ease(self, key, target):
        current = self.effects.get(key, 0.0)
        amount = 1 - math.exp(-self.frame_delta * 19)
        current = current + (target - current) * amount if self.library.state['motion'] else float(target)
        self.effects[key] = current
        self.effects.move_to_end(key)
        while len(self.effects) > 160:
            self.effects.popitem(last=False)
        return current

    def backdrop(self):
        c = self.c
        if is_light():
            # 浅色主题使用粉白纹理背景，避免顶栏与边缘透出深灰。
            pink = HERE / 'assets/polish/background-pink.png'
            if pink.is_file():
                c.image(pink, 0, 0, c.width, 768)
            else:
                c.rect(0, 0, c.width, 768, BG)
            return
        c.image(HERE / 'assets/polish/background-charcoal.png', 0, 0, c.width, 768)
        selected = self.selected()
        design_id = selected.get('design_id') if selected else None
        path = HERE / 'assets/polish' / ('ambient-' + str(design_id) + '.png') if design_id else None
        path = path if path and path.is_file() and self.page != 'detail' else None
        if path != self.ambient:
            self.previous_ambient, self.ambient = self.ambient, path
            self.ambient_blend = 0.0
        self.ambient_blend = min(1, self.ambient_blend + self.frame_delta / .28) if self.library.state['motion'] else 1.0
        if self.previous_ambient and self.ambient_blend < 1:
            c.image(self.previous_ambient, 0, 0, c.width, 768, round(27 * (1 - self.ambient_blend)))
        if self.ambient:
            c.image(self.ambient, 0, 0, c.width, 768, round(27 * self.ambient_blend))

    def poster(self, game, x, y, w=CARD_W, h=CARD_H, selected=False, focus_id=None, accent=None, compact=False):
        c = self.c
        accent = accent or self.accent()
        # 游戏目录封面交给后台线程预解码，未就绪时先显示占位，杜绝同步解码卡顿。
        defer = self.page in ('grid', 'search')
        caption_x, caption_y, caption_width = x, y + h + 18, w
        focus = self.ease(focus_id or ('poster', self.page, game['id']), int(selected))
        y -= 3 * focus
        c.round_rect(x+1, y+7, w, h, 9, SHADOW, 100)
        c.round_rect(x-1, y-1, w+2, h+2, 9, (76, 83, 87), 160)
        if focus > .005:
            c.round_rect(x-3, y-3, w+6, h+6, 10, accent, round(255*focus))
        c.round_rect(x, y, w, h, 7, PANEL)
        shape = (int(w), int(h), 7)
        designed = False
        if compact:
            if not is_light():
                c.image(HERE / 'assets/identity/fallback-texture.png', x, y, w, h, rounded=shape)
            has_cover = c.image(self.path_for(game), x+10, y+10, 94, h-20, mode='contain', defer=defer)
            if not has_cover:
                self.designed_cover(game, x+10, y+10, 94, h-20, show_title=False)
            c.text(self.library.platform_name(game), x+119, y+38, 21, accent, width=w-130)
            c.text('最近玩过', x+119, y+78, 18, MUTED)
        elif not c.image(self.path_for(game), x, y, w, h, round(236+19*focus),
                         mode='contain' if w > CARD_W + 1 else 'cover',
                         rounded=None if w > CARD_W + 1 else shape, defer=defer):
            self.designed_cover(game, x, y, w, h, rounded=shape)
            designed = True
        if game.get('unavailable'):
            c.rect(x, y + h - 39, w, 39, BG, 230)
            c.text('尚未找到', x + 12, y + h - 34, 21, MUTED)
        if game['id'] in self.library.state['favorites']:
            c.round_rect(x + w - 42, y + 6, 34, 33, 6, BG, 230)
            c.heart(x + w - 37, y + 12, True, 1.3)
        title = edition_label(game) if designed else self.display_title(game)
        color = tuple(round(a + (b-a) * focus) for a, b in zip((211, 213, 207), accent))
        c.paragraph(title, caption_x, caption_y, caption_width, 24, color, lines=2, gap=7)
        if focus > .02:
            c.round_rect(caption_x, caption_y-9, 30, 3, 1, accent, round(255*focus))
        if c.measure(title, 24)[0] <= caption_width:
            platform = self.library.platform_name(game)
            year = self.library.metadata(game, 'year')
            if str(year) in ('0', '1970'):
                year = ''
            metadata = platform + ('  ·  ' + str(year) if year else '')
            c.text(metadata, caption_x, caption_y + 37, 20, (159, 164, 163), width=caption_width)

    def status(self):
        now = time.monotonic()
        if now - self.last_status < 1:
            return self.device_status
        self.last_status = now
        wifi = '--'
        for folder in Path('/sys/class/net').glob('wl*'):
            try:
                wifi = '已连接' if (folder / 'operstate').read_text().strip() == 'up' else '未连接'
            except OSError:
                pass
        power = read_power()
        if power != self.saved_power or now - self.last_power_write > 30:
            try:
                atomic_json(self.data / 'power.json', {'version': VERSION, 'timestamp': time.time(), **power})
                self.saved_power, self.last_power_write = power, now
            except OSError:
                pass
        self.device_status = wifi, power
        return self.device_status

    def poll_controls(self):
        """机身音量、亮度和静音键都由系统脚本写进设置，这里跟随变化给出屏幕提示。"""
        now = time.monotonic()
        if now - self.volume_probe_at < 0.3:
            return
        self.volume_probe_at = now
        try:
            text = Path('/storage/.config/system/configs/system.cfg').read_text()
        except OSError:
            return
        values = {}
        for line in text.splitlines():
            name, sep, value = line.partition('=')
            if sep and name.strip() in ('audio.volume', 'system.brightness', 'audio.mute'):
                values[name.strip()] = value.strip()

        def percent(key):
            try:
                return max(0, min(100, int(values[key])))
            except (KeyError, ValueError):
                return None

        level = percent('audio.volume')
        if level is not None and level != self.volume_level:
            if self.volume_level is not None:
                self.volume_osd = (level, now + 1.6)
            self.volume_level = level
        brightness = percent('system.brightness')
        if brightness is not None and brightness != self.brightness_level:
            if self.brightness_level is not None:
                self.brightness_osd = (brightness, now + 1.6)
            self.brightness_level = brightness
        mute = values.get('audio.mute')
        if mute in ('0', '1') and int(mute) != self.mute_level:
            if self.mute_level is not None:
                self.mute_osd = (int(mute), now + 1.6)
            self.mute_level = int(mute)

    def header(self):
        c = self.c
        c.rect(0, 0, c.width, 98, BG, 180)
        c.image(HERE / 'assets/collection/r50x-matte-220.png', 38, 33, 220, 32, mode='contain',
                tint=(156, 96, 116) if is_light() else None)
        c.line(284, 34, 284, 63, LINE, 135)
        c.text('FrabbitOS', 310, 30, 26, (94, 66, 74) if is_light() else (214, 215, 208))
        wifi, power = self.status()
        battery = power['percent']
        # Real hardware values; unknown readings are shown explicitly.
        wifi_icon = 'wifi-connected' if wifi == '已连接' else 'wifi-offline' if wifi == '未连接' else 'wifi-unknown'
        c.image(HERE / 'assets/collection' / (wifi_icon + '.png'), 667 + c.width - 1024, 37, 32, 24,
                mode='contain', tint=(126, 92, 100) if is_light() else None)
        c.text(wifi, 779 + c.width - 1024, 34, 20, MUTED, align='right')
        power_color, power_icon, power_label = power_visual(power, is_light())
        c.image(HERE / 'assets/collection/battery-shell.png', 805 + c.width - 1024, 31, 42, 24, mode='contain', tint=power_color)
        if battery is not None:
            c.round_rect(810 + c.width - 1024, 39, 27 * battery / 100, 9, 1, power_color)
        if power_icon:
            self.icon(power_icon, 855 + c.width - 1024, 29, 28, power_color)
        c.text('--%' if battery is None else str(battery) + '%', 982 + c.width - 1024, 24, 26, power_color, align='right')
        c.text(power_label, 982 + c.width - 1024, 61, 18, power_color, align='right')
        c.line(38, 97, c.width - 38, 97, LINE, 90)
        c.line(38, 97, 112, 97, self.accent(), 190)

    def footer(self):
        c = self.c
        c.rect(0, 704, c.width, 64, BG, 235)
        c.line(38, 704, c.width - 38, 704, LINE, 125)
        labels = [('A', '确定'), ('B', '返回'), ('X', '收藏'), ('SELECT', '搜索'), ('START', '菜单')]
        if self.page == 'home':
            card = self.card_state()
            if not card['ready'] or card['read_only']:
                labels = [('START', '系统菜单')]
        if self.page == 'game_transfer':
            labels = self.game_transfer.footer()
        if self.page == 'update_transfer':
            labels = self.update_transfer.footer()
        if self.page == 'gallery':
            labels = self.gallery.footer()
        if self.page == 'pocket':
            labels = self.pocket.footer()
        if self.page == 'detail':
            labels = [('A', '确定'), ('B', '返回'), ('X', '收藏'), ('Y', '简介'), ('START', '菜单')]
        elif self.page == 'description':
            labels = [('方向', '翻阅'), ('B', '返回'), ('X', '收藏'), ('SELECT', '搜索'), ('START', '菜单')]
        if self.page in ('detail','grid') and managed(self.selected()):
            # 保留详情页原有 Y 简介提示，仅将 SELECT 用作管理。
            labels = [('A','确定'),('B','返回'),('X','收藏'),('SELECT','管理'),('START','菜单')]
            if self.page == 'detail':
                labels.insert(3, ('Y','简介'))
        if self.page == 'game_manage':
            labels = self.game_manager.footer()
        if self.system_settings.active:
            labels = [('方向', '选择'), ('A', '确定'), ('B', '返回'), ('START', '关闭')]
            if self.system_settings.text_entry:
                labels = [('A', '输入'), ('X', '删除'), ('Y', '换页'), ('B', '取消'), ('START', '完成')]
            elif self.system_settings.confirm:
                labels = self.system_settings.confirm.get('footer_labels', [('A', '确认'), ('B', '取消')])
            elif self.system_settings.input_test:
                labels = [('方向', '查看'), ('B', '返回')]
        # 独立页面按自己的状态给出提示，不沿用首页的收藏和搜索按键。
        elif self.page == 'support':
            labels = self.support.footer()
        elif self.page == 'stardew_backups':
            labels = self.save_backups.footer()
        if self.save_backups.busy:
            labels = [('等待', '存档处理中，请勿关机')]
        x = (46 if len(labels) > 5 else 144) + (c.width - 1024) / 2
        for key, label in labels:
            kw = 33 if len(key) == 1 else 72
            c.round_rect(x, 719, kw, 34, 8 if len(key) == 1 else 6, (65, 69, 72))
            c.round_rect(x + 1, 720, kw - 2, 32, 7 if len(key) == 1 else 5, (35, 40, 45))
            c.text(key, x + kw / 2, 723, 17 if len(key) == 1 else 14, (222, 220, 210), align='center')
            c.text(label, x + kw + 11, 719, 23, (203, 206, 201))
            x += kw + max(92, len(label) * 24 + 26)

    def card_geometry(self):
        extra = (self.c.width - 1024) / GRID_COLUMNS
        return CARD_W + extra, CARD_STEP + extra

    def row_geometry(self):
        y = 118 if self.library.games else 184
        result = []
        for index, row in enumerate(self.rows):
            kind = row['kind']
            height = 0 if not row['items'] else (324 if index == 0 else 426 if kind == 'games' else 310)
            result.append((y, height))
            y += height
        return result

    def card_state(self):
        """低频只读获取游戏卡状态；真正读写操作另做实时核对。"""
        if self.args.desktop or self.args.capture:
            return {'ready': True, 'read_only': False, 'message': ''}
        now = time.monotonic()
        if self._card_state is None or now - self._card_checked >= 2:
            self._card_state = probe_card()
            self._card_checked = now
        return self._card_state

    def home(self):
        c = self.c
        # 无卡时保留系统菜单，首页不把旧缓存游戏显示成可进入的内容。
        card = self.card_state()
        if not card['ready'] or card['read_only']:
            c.text('请检查游戏卡', c.width / 2, 277, 36, TEXT, align='center')
            c.text(card['message'], c.width / 2, 349, 23, MUTED, align='center', width=c.width-80)
            c.text('系统设置和帮助仍可使用', c.width / 2, 405, 22, MUTED, align='center')
            return
        geometry = self.row_geometry()
        top, height = geometry[self.row]
        target = max(0, top - (118 if self.library.games else 184))
        self.scroll += (target - self.scroll) * (.25 if self.library.state['motion'] else 1)
        c.clip((24, 110, c.width - 48, 589))
        if not self.library.games and self.scroll < 12:
            c.text('暂无游戏，可在游戏设置中刷新游戏库或用手机传入。',40,125,22,MUTED)
        for index, (row, (origin, height)) in enumerate(zip(self.rows, geometry)):
            y = origin - self.scroll
            if not row['items'] or y > CONTENT_BOTTOM - 48 or y + height < 110:
                continue
            focused = index == self.row
            style = self.section(index)
            accent = style['color']
            if not row['items']:
                c.text(row['title'], 40, y + 5, 23, accent)
                c.line(156, y + 14, 156, y + 33, LINE)
                c.text('从一款喜欢的游戏开始', 176, y + 7, 21, MUTED)
                continue
            if focused:
                c.round_rect(28, y-4, c.width - 56, 50, 9, accent, 13)
            self.icon(style['icon'], 40, y+7, 32, accent)
            c.text(row['title'], 87, y, 32, accent, bold=True)
            subtitle_x = 87 + c.measure(row['title'], 32, True)[0] + 24
            c.text(row['subtitle'], subtitle_x, y + 12, 20, (161, 167, 165), width=c.width-182-subtitle_x)
            card_w, step = self.card_geometry()
            selection = self.columns[index]
            offset = self.row_offsets[index]
            first = (selection // GRID_COLUMNS) * GRID_COLUMNS
            last = min(first + GRID_COLUMNS, len(row['items']))
            c.text(f'{first + 1}–{last} / {len(row["items"])}', c.width - 40, y + 10, 22,
                   accent if focused else MUTED, align='right')
            desired = first * step
            self.row_offsets[index] += (desired - offset) * (.32 if self.library.state['motion'] else 1)
            offset = self.row_offsets[index]
            for col, item in enumerate(row['items']):
                x = 40 + col * step - offset
                if x + card_w < 25 or x > c.width - 25:
                    continue
                selected = focused and selection == col and not self.menu
                if row['kind'] == 'games':
                    self.poster(item, x, y + 64, card_w, RECENT_H if index == 0 else CARD_H,
                                selected, ('home', index, col), accent, index == 0)
                else:
                    self.category_card(item, row['kind'], x, y + 64, card_w, selected, accent)
        c.clip()

    def category_card(self, item, kind, x, y, width, selected, accent):
        """绘制分类卡片，内置精选沿用专辑样式及实际成员数量。"""
        c = self.c
        if item.get('field') in ('album', 'curated', 'pocket', 'game_transfer', 'gallery'):
            accent = item['color']
        height = 226
        c.round_rect(x-3 if selected else x-1, y-3 if selected else y-1,
                     width+6 if selected else width+2, height+6 if selected else height+2,
                     10, accent if selected else (66, 70, 73), 255 if selected else 170)
        c.round_rect(x, y, width, height, 8, (32, 38, 42))
        art_map = {'arcade8': 'mario', '16bit': 'chrono-trigger', 'nextgen': 'ff7', 'handheld': 'pokemon-firered',
                   '3d': 'mario64', 'pspnds': 'locoroco', 'pokemon': 'pokemon-firered', 'mario': 'mario',
                   'kof': 'kof97', 'metal-slug': 'metal-slug3', 'zelda': 'zelda-minish', 'harvest': 'harvest-moon'}
        if item.get('field') in ('album', 'curated', 'pocket', 'game_transfer', 'gallery'):
            c.text('游戏工具' if item['field']=='game_transfer' else '随身工具' if item['field'] in ('pocket', 'gallery') else '游戏专辑', x+width/2, y+12, 17, MUTED, align='center')
            self.icon(item['icon'], x+width/2-32, y+43, 64, accent)
            c.paragraph(item['name'], x+14, y+125, width-28, 27, accent, lines=2, gap=4)
        elif kind in ('eras', 'series'):
            design_id = art_map.get(item['id'], 'stardew')
            art = HERE / 'assets' / ('scene-' + design_id + '.png')
            if kind == 'series':
                cover = HERE / 'assets/collection' / ('cover-' + design_id + '.png')
                if cover.is_file():
                    art = cover
            c.image(art, x+8, y+8, width-16, 106, 242, rounded=(int(width)-16,106,5))
            if kind == 'eras':
                era_labels = {'arcade8': '街机 · FC', '16bit': 'SFC · MD', 'nextgen': 'PlayStation',
                              'handheld': 'GB · GBA', '3d': 'N64', 'pspnds': 'PSP · NDS'}
                c.round_rect(x+15, y+79, width-30, 27, 4, BG, 218)
                c.text(era_labels.get(item['id'], ''), x+25, y+80, 17, accent)
            name = '街机与红白机' if kind == 'eras' and item['id'] == 'arcade8' else item['name']
            c.paragraph(name, x+14, y+126, width-28, 25, accent, lines=2, gap=5)
        else:
            icon = platform_icon(item['id']) if kind == 'platforms' else ('shelf-genres' if item['id']=='unclassified' else 'genre-' + item['id'])
            self.icon(icon, x+width/2-39, y+28, 78, accent)
            name = item['name'] if kind != 'platforms' else item['id'].upper()
            c.text(name, x+width/2, y+128, 27, accent, width=width-20, align='center')
        c.text(item['hint'] if item.get('field') in ('pocket','game_transfer','gallery') else str(item['count']) + ' 款游戏', x+14, y+193, 20, MUTED)
        if selected:
            c.round_rect(x+width-34, y+203, 19, 3, 1, accent)

    def game_grid(self):
        c = self.c
        accent = self.accent()
        search = self.page == 'search'
        card_w, card_step = self.card_geometry()
        top = 191
        if search:
            c.text('搜索游戏', 40, 113, 32, accent, bold=True)
            c.text(self.query or '中文、英文或拼音首字母', 251, 118, 25,
                   TEXT if self.query else MUTED, width=c.width-300)
            c.line(251, 157, c.width-42, 157, accent)
            c.text(f'{len(self.grid)} 个结果', 40, 159, 21, MUTED)
            top = 209
            if self.search_keyboard:
                for index, key in enumerate(KEYS):
                    x, y = 40 + (c.width-1024)/2 + (index % 10) * 94, 207 + (index // 10) * 48
                    active = index == self.key_index
                    c.round_rect(x, y, 85, 41, 7, accent if active else (54, 60, 65))
                    c.round_rect(x+1, y+1, 83, 39, 6, (56, 51, 42) if active else PANEL)
                    c.text(key, x + 42, y + 7, 19 if len(key) > 2 else 23, TEXT, align='center')
                c.text('R 查看结果    Y 删除    支持外接键盘', 42, 408, 22, MUTED)
                if not self.grid:
                    c.text('输入游戏名或首字母开始搜索' if not self.query else '换个关键词试试',
                           c.width/2, 532, 27, TEXT, align='center')
                else:
                    for index, game in enumerate(self.grid[:4]):
                        c.text(self.display_title(game), 54, 468 + index * 52, 24, TEXT, width=780)
                        c.text('›', 955, 466 + index * 52, 27, accent)
                return
        else:
            self.icon(self.section(self.grid_theme)['icon'], 40, 124, 32, accent)
            c.text(self.grid_title, 87, 115, 34, accent, width=c.width-384, bold=True)
            c.text(f'{len(self.grid)} 款游戏', c.width-42, 127, 23, MUTED, align='right')
        if not self.grid:
            c.text('还没有游戏' if not search else '换个关键词试试', c.width/2, 361, 31, TEXT, align='center')
            c.text('收藏会出现在这里' if self.grid_title == '我的收藏' else '可以返回首页，从其他栏目继续寻找',
                   c.width/2, 420, 23, MUTED, align='center')
            return
        available = CONTENT_BOTTOM - top
        active_row = self.grid_index // GRID_COLUMNS
        desired = self.grid_scroll
        if (active_row * GRID_ROW_STEP < self.grid_scroll or
                active_row * GRID_ROW_STEP + CARD_EXTENT - self.grid_scroll > available):
            desired = active_row * GRID_ROW_STEP
        self.grid_scroll += (desired - self.grid_scroll) * (.3 if self.library.state['motion'] else 1)
        c.clip((24, top - 12, c.width-48, CONTENT_BOTTOM - top + 12))
        start_row = max(0, int(self.grid_scroll // GRID_ROW_STEP) - 1)
        end_row = int((self.grid_scroll + available) // GRID_ROW_STEP) + 2
        # 预热可视区前后几行的封面，滚动到之前就解码好，避免出现后才同步加载。
        warm_shape = None if card_w > CARD_W + 1 else (int(card_w), int(CARD_H), 7)
        for windex in range(max(0, start_row - 2) * GRID_COLUMNS,
                           min(len(self.grid), (end_row + 3) * GRID_COLUMNS)):
            self.c.warm_image(self.path_for(self.grid[windex]), warm_shape)
        for index in range(start_row * GRID_COLUMNS, min(len(self.grid), end_row * GRID_COLUMNS)):
            x = 40 + index % GRID_COLUMNS * card_step
            y = top + (index // GRID_COLUMNS) * GRID_ROW_STEP - self.grid_scroll
            # SDL clipping hides pixels, but does not prevent image decoding,
            # text rasterization or texture allocation. Skip fully hidden cards.
            # Keep extra room for selection lift, border and caption extents.
            if y - 8 > CONTENT_BOTTOM or y + CARD_EXTENT < top - 12:
                self.effects.pop(('grid', index), None)
                continue
            selected = index == self.grid_index and not self.menu
            self.poster(self.grid[index], x, y, card_w, CARD_H, selected, ('grid', index))
        c.clip()

    def detail_page(self):
        c, game = self.c, self.detail
        accent = self.accent()
        c.rect(0, 98, c.width, 606, BG)
        if (not c.image(self.path_for(game, True), 354, 98, c.width-354, 606, 245)
                and not c.image(self.path_for(game), 354, 98, c.width-354, 606, 245)):
            self.designed_cover(game, 354, 98, c.width-354, 606, show_title=False)
        c.rect(0, 98, 464, 606, BG)
        c.fade(462, 98, 244, 606, horizontal=True, reverse=True)
        c.fade(0, 604, c.width, 100)
        c.text(self.section(self.detail_theme)['name'], 42, 132, 21, accent)
        c.line(42, 174, 80, 174, accent, 190)
        title = self.display_title(game)
        height = c.paragraph(title, 40, 196, 452, 36, TEXT, lines=2, gap=8, bold=True)
        y = 211 + height
        platform = self.library.platform_name(game)
        year = self.library.metadata(game, 'year')
        if str(year) in ('0', '1970'):
            year = ''
        metadata = platform + ('  ·  ' + str(year) if year else '') + '  ·  ' + edition_label(game)
        c.text(metadata, 42, y, 20, accent, width=444)
        raw_title = str(game.get('source_title') or game.get('title') or self.library.title(game))
        c.text('原名：' + raw_title, 42, y+36, 18, MUTED, width=444)
        content = content_for(game, self.library, self.descriptions)
        label_y = max(352, y+75)
        c.text(content['label'], 42, label_y, 20, (204, 207, 202))
        c.paragraph(content['body'], 42, label_y+34, 444, 23, (186, 193, 190), lines=4, gap=9)
        c.text('Y  阅读完整简介', 42, 550, 20, accent)
        primary = self.detail_action == 0 and not self.menu
        c.round_rect(42, 592, 210, 60, 9, accent if primary else (83, 77, 64))
        c.text('开始游戏', 147, 604, 26, ON_ACCENT if primary else TEXT, align='center', bold=True)
        favorite = game['id'] in self.library.state['favorites']
        active = self.detail_action == 1 and not self.menu
        c.round_rect(276, 592, 191, 60, 9, accent if active else (47, 52, 54))
        c.round_rect(277, 593, 189, 58, 8, (43, 43, 39) if active else BG)
        c.heart(293, 611, favorite, 1.2)
        c.text('已收藏' if favorite else '加入收藏', 331, 607, 23, TEXT if active else MUTED)

        if self.enhanced_stardew(game):
            # 仅增强版显示按键卡片；与加载提醒合并，右侧随宽屏扩展。
            c.round_rect(514, 406, c.width-554, 270, 12, (51, 58, 65), 255)
            c.round_rect(515, 407, c.width-556, 268, 11, (22, 28, 34), 255)
            c.text('按键说明', 536, 423, 25, accent, bold=True)
            c.text('进入存档后可用', c.width-64, 429, 18, MUTED, align='right')
            # 明确提示按下摇杆，避免误以为拨动摇杆即可打开菜单。
            c.text('按下左摇杆', 536, 474, 26, TEXT)
            c.text('CJB 作弊菜单', c.width-66, 472, 28, TEXT, align='right')
            c.text('按下右摇杆', 536, 523, 26, TEXT)
            c.text('道具生成', c.width-66, 521, 28, TEXT, align='right')
            c.line(536, 571, c.width-62, 571, LINE, 130)
            c.text('加载 MOD 时可能黑屏，请耐心等待。', 536, 589, 20, (188, 194, 200), width=c.width-598)
            c.text('请勿重复启动或关机。', 536, 621, 20, (188, 194, 200))

    def description_page(self):
        c = self.c
        accent = self.accent()
        c.text('游戏介绍', 42, 121, 29, accent, bold=True)
        c.text(self.display_title(self.detail), 206, 126, 24, TEXT, width=760)
        c.round_rect(38, 181, 948, 502, 12, (26, 30, 34))
        start = self.description_scroll
        for index, row in enumerate(self.description_lines[start:start+13]):
            c.text(row, 66, 203+index*34, 24, TEXT, width=872)
        total = len(self.description_lines)
        if total > 13:
            c.round_rect(963, 207, 3, 440, 1, LINE)
            thumb = max(32, 440*13/total)
            position = (440-thumb)*start/(total-13)
            c.round_rect(963, 207+position, 3, thumb, 1, accent)

    def settings(self):
        c = self.c
        c.text('界面设置', 40, 117, 34)
        entries = [('柔和动效', '栏目切换与焦点移动', self.library.state['motion']),
                   ('进入时显示欢迎画面', '打开回忆，重返童年', self.library.state['intro'])]
        for index, (name, desc, on) in enumerate(entries):
            y = 195 + index * 127
            selected = self.settings_index == index and not self.menu
            c.round_rect(40, y, 944, 108, 9, PANEL, 238 if selected else 140)
            if selected:
                c.round_rect(40, y + 31, 3, 46, 1, GOLD)
            c.text(name, 65, y + 15, 28, TEXT)
            c.text(desc, 65, y + 62, 22, MUTED)
            if on is not None:
                c.text('开启' if on else '关闭', 948, y + 35, 26, GOLD if on else MUTED, align='right')
            else:
                c.text('进入  ›', 948, y + 35, 26, GOLD, align='right')

    def about(self):
        c = self.c
        c.image(HERE / 'assets/brand.png', 65, 137, 482, 106, mode='contain')
        c.text('打开回忆 · 重返童年', 65, 291, 27, TEXT)
        c.text('跟着兔子，回到握在手心里的童年。', 65, 355, 23, MUTED)
        c.text('熟悉的名字、像素与音乐，在这里重新相遇。', 65, 395, 23, MUTED)
        c.line(65, 485, 957, 485, LINE)
        c.text('FrabbitOS ' + VERSION.split('-')[0], 65, 517, 25, GOLD)
        # 客户可浏览数量与隐藏过滤后的首页、搜索和专辑保持一致。
        c.text(f'可浏览 {getattr(self, "about_visible_count", 0)} 款游戏 · 四列大字版', 65, 565, 23, MUTED)
        c.text('按 START 打开设置菜单', 65, 615, 22, MUTED)

    def sidebar(self):
        c = self.c
        c.rect(0, 0, 1024, 768, SCRIM, 150)
        c.fade(582, 0, 48, 768, SCRIM, horizontal=True, maximum=90)
        c.rect(630, 0, 394, 768, (28, 32, 37), 255)
        c.line(630, 0, 630, 768, (68, 72, 75), 180)
        c.image(HERE / 'assets/collection/r50x-matte-220.png', 664, 43, 220, 32, mode='contain')
        c.text('FrabbitOS', 664, 108, 23, MUTED)
        for index, label in enumerate(MENU):
            y = 168 + index * 65
            selected = index == self.menu_index
            if selected:
                c.round_rect(653, y, 349, 57, 8, (63, 60, 51), 185)
                c.round_rect(653, y+15, 3, 28, 1, GOLD)
            c.text(label, 678, y + 10, 28, TEXT if selected else MUTED)
            c.text('›', 971, y + 8, 30, GOLD if selected else MUTED)
        c.line(668, 678, 704, 678, GOLD, 150)
        c.text('打开回忆 · 重返童年', 668, 701, 22, MUTED)

    def render(self):
        c = self.c
        self.save_backups.poll()
        self.system_settings.poll()
        # 首次启用主动保护已有存档；等待设备初始化与其他后台任务结束再开始。
        self.save_backups.initialize_protection()
        self.library_runtime.poll()
        self.pocket.poll()
        self.gallery.poll()
        self.game_transfer.poll()
        self.update_transfer.poll()
        self.game_manager.poll()
        self.poll_controls()
        now = time.monotonic()
        self.frame_delta = min(1 / 15, max(1 / 60, now - self.frame_time))
        self.frame_time = now
        if c.update_layout():
            _, step = self.card_geometry()
            self.row_offsets = [(column // GRID_COLUMNS) * GRID_COLUMNS * step for column in self.columns]
        c.clear()
        self.backdrop()
        if self.page == 'home':
            self.home()
        elif self.page in ('grid', 'search'):
            self.game_grid()
        elif self.page == 'detail':
            self.detail_page()
        elif self.page == 'description':
            with c.centered():
                self.description_page()
        elif self.page == 'settings':
            with c.centered():
                self.settings()
        elif self.page == 'about':
            with c.centered():
                self.about()
        elif self.page == 'game_manage':
            with c.centered():
                self.game_manager.draw()
        elif self.page == 'game_transfer':
            with c.centered():
                self.game_transfer.draw()
        elif self.page == 'update_transfer':
            with c.centered():
                self.update_transfer.draw()
        elif self.page == 'gallery':
            with c.centered():
                self.gallery.draw()
        elif self.page == 'pocket':
            with c.centered():
                self.pocket.draw()
        elif self.page == 'support':
            with c.centered():
                self.support.draw()
        elif self.page == 'stardew_backups':
            with c.centered():
                self.save_backups.draw()
        if self.system_settings.active:
            with c.centered():
                self.system_settings.draw(c)
        # 看大图时隐藏首页栏位；打开设置后恢复菜单所需的栏位。
        if not (self.page == 'gallery' and self.gallery.viewing) or self.system_settings.active:
            self.header()
            self.footer()
        if self.menu:
            with c.centered(right=True):
                self.sidebar()
        if self.volume_osd and time.monotonic() < self.volume_osd[1]:
            level = self.volume_osd[0]
            vx = 372 + (c.width - 1024) / 2
            c.round_rect(vx, 96, 280, 86, 12, LINE, 210)
            c.round_rect(vx + 1, 97, 278, 84, 11, PANEL, 252)
            c.text('音量', vx + 22, 108, 20, MUTED)
            c.text(str(level) + '%', vx + 258, 106, 24, TEXT, align='right')
            c.round_rect(vx + 22, 146, 236, 12, 6, LINE, 120)
            c.round_rect(vx + 22, 146, max(6, 236 * level / 100), 12, 6, GOLD, 255)
        if self.brightness_osd and time.monotonic() < self.brightness_osd[1]:
            level = self.brightness_osd[0]
            vx = 372 + (c.width - 1024) / 2
            c.round_rect(vx, 196, 280, 86, 12, LINE, 210)
            c.round_rect(vx + 1, 197, 278, 84, 11, PANEL, 252)
            c.text('亮度', vx + 22, 208, 20, MUTED)
            c.text(str(level) + '%', vx + 258, 206, 24, TEXT, align='right')
            c.round_rect(vx + 22, 246, 236, 12, 6, LINE, 120)
            c.round_rect(vx + 22, 246, max(6, 236 * level / 100), 12, 6, TEXT, 255)
        if self.mute_osd and time.monotonic() < self.mute_osd[1]:
            muted = self.mute_osd[0] == 1
            vx = 372 + (c.width - 1024) / 2
            c.round_rect(vx, 296, 280, 56, 12, LINE, 210)
            c.round_rect(vx + 1, 297, 278, 54, 11, PANEL, 252)
            c.text('已静音' if muted else '取消静音', vx + 22, 310, 22,
                   GOLD if muted else TEXT)
        if self.toast and time.monotonic() < self.toast_until:
            c.round_rect(260+(c.width-1024)/2, 648, 704, 51, 9, (99, 89, 70), 250)
            c.round_rect(261+(c.width-1024)/2, 649, 702, 49, 8, (37, 41, 45), 252)
            c.text(self.toast, 280+(c.width-1024)/2, 658, 23, TEXT, width=664)
        elif self.page == 'home' and not self.system_settings.active and not self.save_backups.busy:
            # 刷新期间说明短暂卡顿与预计等待时间，完成后随状态提示消失。
            hint = self.library_runtime.status_hint()
            if hint:
                if self.library_runtime.phase in ('scan', 'prepare'):
                    # 向上扩展提示框，说明位于标题下方，底部留出按键栏。
                    c.round_rect(c.width - 574, 607, 538, 90, 7, (30, 34, 38), 242)
                    c.text(hint.replace(' · 可继续操作', ''), c.width - 52, 613,
                           18, TEXT, align='right')
                    c.text('更新游戏列表时可能出现画面卡顿，属正常现象。',
                           c.width - 52, 643, 18, MUTED, align='right')
                    c.text('建议耐心等待约 2 分钟，完成后即可正常操作。',
                           c.width - 52, 670, 18, MUTED, align='right')
                else:
                    c.round_rect(c.width - 470, 663, 434, 34, 7, (30, 34, 38), 230)
                    c.text(hint, c.width - 52, 667, 18, MUTED, align='right')
        with c.centered():
            self.save_backups.draw_progress()

    def input_event(self, event):
        # 删除在后台执行时关闭窗口也不能截断当前文件操作。
        now = time.monotonic()
        if event.type == s.SDL_QUIT:
            # 删除、存档和更新入队都在后台写存储，关闭窗口不能截断这些事务。
            transfer = self.update_transfer.transfer
            if (self.game_manager.worker is None and not self.save_backups.busy and
                    self.update_transfer.worker is None and
                    (transfer is None or transfer.idle())):
                self.running = False
        elif event.type == s.SDL_KEYUP:
            self.intro_skip_keys.discard(event.key.keysym.sym)
        elif event.type == s.SDL_KEYDOWN:
            key = event.key.keysym.sym
            if self.system_settings.active and self.system_settings.text_entry:
                editing_keys = {s.SDLK_BACKSPACE: 'x', s.SDLK_ESCAPE: 'b', s.SDLK_RETURN: 'start'}
                if key in editing_keys:
                    self.action(editing_keys[key])
                return
            if key in self.intro_skip_keys:
                if event.key.repeat:
                    return
                self.intro_skip_keys.discard(key)
            if self.page == 'search' and not self.system_settings.active and key == s.SDLK_BACKSPACE:
                self.query = self.query[:-1]
                self.update_query()
                return
            keymap = {s.SDLK_UP: 'up', s.SDLK_DOWN: 'down', s.SDLK_LEFT: 'left', s.SDLK_RIGHT: 'right',
                      s.SDLK_RETURN: 'a', s.SDLK_ESCAPE: 'b', s.SDLK_F1: 'start', s.SDLK_TAB: 'start',
                      s.SDLK_PAGEUP: 'leftshoulder', s.SDLK_PAGEDOWN: 'rightshoulder'}
            if self.page != 'search':
                keymap.update({s.SDLK_x: 'x', s.SDLK_s: 'select', s.SDLK_y: 'y'})
            action = keymap.get(key)
            if action:
                self.action(action)
        elif event.type == s.SDL_TEXTINPUT:
            text = bytes(event.text.text).split(b'\0')[0].decode('utf-8', 'ignore')
            if self.system_settings.active:
                if self.system_settings.text_entry:
                    self.system_settings.text_entry.feed_text(text)
            elif self.page == 'search' and not self.menu:
                self.query = (self.query + text)[:48]
                self.update_query()
        elif event.type in (s.SDL_JOYDEVICEADDED, s.SDL_JOYDEVICEREMOVED):
            self.close_inputs()
            self.open_inputs()
        elif event.type in (s.SDL_JOYBUTTONDOWN, s.SDL_JOYBUTTONUP, s.SDL_JOYAXISMOTION, s.SDL_JOYHATMOTION):
            for binding in list(self.bindings.values()):
                for action in binding.handle_event(event):
                    self.mapped_action(action)

    def mapped_action(self, action):
        mapping = {'confirm': 'a', 'back': 'b', 'favorite': 'x', 'search': 'y',
                   'menu': 'start', 'page_up': 'leftshoulder', 'page_down': 'rightshoulder'}
        self.action(mapping.get(action, action))

    def intro(self):
        if self.intro_done or not self.library.state['intro'] or self.args.capture:
            return
        boot_mark('intro_started')
        from transition import BrandClip
        clip = BrandClip(self.c, HERE / 'assets/transition')
        start = time.monotonic()
        event = s.SDL_Event()
        outcome = 'completed'
        try:
            while time.monotonic() - start < clip.duration and self.running:
                while s.SDL_PollEvent(ctypes.byref(event)):
                    if event.type == s.SDL_QUIT:
                        self.running = False
                        outcome = 'quit'
                        return
                    if event.type in (s.SDL_JOYBUTTONDOWN, s.SDL_KEYDOWN):
                        if event.type == s.SDL_KEYDOWN:
                            self.intro_skip_keys.add(event.key.keysym.sym)
                        outcome = 'skipped'
                        return
                with self.c.centered():
                    drawn = clip.draw(time.monotonic() - start)
                if not drawn:
                    outcome = 'missing-media'
                    return
                self.c.present()
                s.SDL_Delay(16)
        finally:
            clip.close()
            # Consume the skip press and re-arm held buttons for the home page.
            self.close_inputs()
            if self.running:
                self.open_inputs()
            self.log_event('intro', result=outcome, seconds=round(time.monotonic()-start, 3),
                           draws=clip.drawn, fallbacks=clip.fallbacks)

    def run(self):
        if self.args.capture:
            folder = Path(self.args.capture)
            folder.mkdir(parents=True, exist_ok=True)
            for _ in range(45):
                self.render()
            self.c.screenshot(folder / 'home.bmp')
            game = next((g for g in self.library.featured if not g.get('unavailable')), None)
            if game:
                self.show_detail(game)
                self.render()
                self.c.screenshot(folder / 'detail.bmp')
                self.back()
            self.system_settings.open()
            self.render()
            self.c.screenshot(folder / 'menu.bmp')
            self.system_settings.menu.close()
            self.menu_index = 0
            self.activate_menu()
            self.render()
            self.c.screenshot(folder / 'search.bmp')
            self.c.close()
            return
        self.intro()
        event = s.SDL_Event()
        while self.running:
            while s.SDL_PollEvent(ctypes.byref(event)):
                self.input_event(event)
            now = time.monotonic()
            for binding in list(self.bindings.values()):
                for action in binding.repeat(now):
                    self.mapped_action(action)
            self.render()
            if not self.initial_ready:
                try:
                    self.c.screenshot(self.data / 'first-frame.bmp')
                except (OSError, RuntimeError) as exc:
                    self.log_event('first_frame_capture_failed', error=str(exc)[:240])
            self.c.present()
            if not self.initial_ready:
                self.write_status('ready')
                self.log_event('ready')
                if self.boot_mode and self.bindings and not self.controller_error:
                    atomic_json(self.data / 'boot-ready.json', {
                        'session': os.environ.get('R50X_BOOT_SESSION', ''),
                        'pid': os.getpid(), 'ready': True, 'version': VERSION})
                self.initial_ready = True
                if not self.args.desktop: self.library_runtime.start_on_boot()
            # 硬件垂直同步已在 Present 等待；再次固定等待会把 60Hz 拖成约 30fps。
            if not self.c.vsync:
                s.SDL_Delay(16)
        self.save_backups.close()
        self.library_runtime.close()
        self.write_status('exited')
        self.log_event('exit')
        self.pocket.close()
        self.gallery.close()
        self.game_transfer.close()
        self.update_transfer.close()
        self.close_inputs()
        self.c.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--desktop', action='store_true')
    parser.add_argument('--boot', action='store_true')
    parser.add_argument('--capture')
    parser.add_argument('--data')
    parser.add_argument('--input-config')
    args, args.es_args = parser.parse_known_args()
    app = None
    try:
        app = App(args)
        app.run()
        return app.exit_code
    except Exception:
        traceback.print_exc()
        if app:
            try:
                app.save_backups.close()
                app.write_status('error', error=traceback.format_exc())
                app.pocket.close()
                app.gallery.close()
                app.game_transfer.close()
                app.update_transfer.close()
                app.close_inputs()
                app.c.close()
            except Exception:
                pass
        return 1


if __name__ == '__main__':
    sys.exit(main())
