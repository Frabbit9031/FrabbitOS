"""Connect the controller menu to bounded background device operations."""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time
from pathlib import Path

import graphics
from collection_store import CollectionStore
from device_controls import DeviceControls, DeviceControlError, LED_MODES, POWER_LIGHTS, GAME_KEYS
from system_menu import SystemMenu
from text_entry import TextEntry
from model import atomic_json
from cheat_sync import synchronize, cleanup_legacy

LIGHT_NAMES = ('关闭', '彩色旋转', '呼吸', '红色呼吸', '绿色呼吸', '蓝色呼吸',
               '蓝红呼吸', '绿蓝呼吸', '红绿呼吸', '三色呼吸', '三色常亮',
               '蓝红常亮', '蓝色常亮', '绿蓝常亮', '绿色常亮', '红绿常亮', '红色常亮')
POWER_LIGHT_NAMES = {'off': '关闭', 'red': '红色', 'blue': '蓝色', 'purple': '紫色'}
RATIOS = (22, 0, 1, 24)
RATIO_NAMES = ('游戏原比例', '4:3', '16:9', '铺满屏幕')


def cycle(values, current, delta=1):
    index = values.index(current) if current in values else 0
    return values[(index + delta) % len(values)]


def onoff(value):
    return '未读取' if value is None else ('开启' if value else '关闭')


class SettingsController:
    def __init__(self, app, version):
        self.app = app
        self.version = version
        self.menu = SystemMenu()
        self.device = DeviceControls(app.data, desktop=app.args.desktop or bool(app.args.capture))
        self.snapshot = {}
        self.games = {}
        self.boot_choice = None
        self.worker = None
        self.refresh_pending = False
        self.results = queue.Queue()
        self.text_entry = None
        self.text_callback = None
        self.confirm = None
        self.theme_picker = None
        self.reset_available = False
        self.input_test = False
        self.last_input = '按方向键、摇杆或任意按键'
        self.unmute_volume = 60
        self.collection_error = ''
        self.collection_mode = 'view'
        self.startup_ready = False
        self.startup_warnings = []
        self.cheat_cleanup_started = False
        self.selected_game = None
        try:
            self.collections = CollectionStore(app.data / 'collections.json', app.library.games)
            self.original_collections = self.collections.original_collections()
        except (OSError, ValueError, TypeError):
            self.collections = None
            self.original_collections = []
            self.collection_error = '专辑资料暂不可读，原文件已保留。'
        self.populate()

    def initialize_device(self):
        """后台恢复设备与金手指设置，完成前沿用现有游戏启动屏障。"""
        def report(stage, warnings, failure=None):
            if not self.device.desktop:
                try:
                    atomic_json(self.app.data / 'startup-settings.json', {
                        'version': self.version, 'timestamp': time.time(),
                        'stage': stage, 'warnings': warnings, 'failure': failure})
                except OSError:
                    pass
        def initialize():
            report('restoring_game_settings', [])
            try:
                self.device.restore_game_settings()
            except Exception as exc:
                # Game preference recovery remains mandatory; do not bypass it.
                report('blocked', [], {'component': 'game_settings', 'type': type(exc).__name__})
                raise
            warnings = []
            for component, operation in [('audio', self.device.ensure_audio)] + (
                    [('lights', self.device.ensure_lights)] if self.app.boot_mode else []):
                try:
                    operation()
                except Exception as exc:
                    # Optional peripherals must not lock all game launchers.
                    warnings.append({'component': component, 'type': type(exc).__name__})
            # 金手指只设置单个配置字段；不读取庞大库、不阻塞网络或游戏。
            if not self.device.desktop:
                try:
                    result = synchronize(self.app.data)
                    if result.get('warnings'):
                        warnings.append({'component': 'cheats', 'type': 'PartialSync'})
                    self.start_legacy_cheat_cleanup()
                except Exception as exc:
                    warnings.append({'component': 'cheats', 'type': type(exc).__name__})
            report('ready', warnings)
            return warnings
        def done(warnings):
            self.startup_warnings = warnings
            self.startup_ready = True
            if any(row['component'] == 'audio' for row in warnings):
                self.app.notify('声音暂未就绪，可先进入游戏；可在系统设置刷新。')
        if self.job(initialize, done, '正在恢复设备设置…'):
            self.startup_ready = False

    def start_legacy_cheat_cleanup(self):
        """在独立低优先级线程清理r1缓存，失败仅写警告状态。"""
        if self.cheat_cleanup_started:
            return
        self.cheat_cleanup_started = True

        def cleanup():
            """执行按hash核对的迁移清理，不与设置worker或游戏启动互斥。"""
            try:
                try:
                    import os
                    os.nice(15)
                    if hasattr(threading, 'get_native_id'):
                        subprocess.run(['/usr/bin/ionice', '-c', '3', '-p',
                                        str(threading.get_native_id())],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       timeout=1, check=False)
                except (AttributeError, OSError, subprocess.SubprocessError):
                    pass
                result = cleanup_legacy(self.app.data)
                atomic_json(self.app.data / 'cheat-cleanup-status.json',
                            {'stage': 'complete', 'result': result, 'timestamp': time.time()})
            except Exception as exc:
                try:
                    atomic_json(self.app.data / 'cheat-cleanup-status.json',
                                {'stage': 'warning', 'failure': type(exc).__name__, 'timestamp': time.time()})
                except OSError:
                    pass

        threading.Thread(target=cleanup, name='cheat-cache-cleanup', daemon=True).start()

    @property
    def active(self):
        return self.menu.active

    def open(self, category='interface'):
        # 游戏核对或删除进行中，不允许设置菜单绕过互斥。
        if self.app.game_manager.worker is not None:
            self.app.notify('游戏管理正在处理，请稍后再试。')
            return
        self.selected_game = self.app.selected()
        self.collection_mode = 'view'
        self.menu.open(category)
        self.refresh()

    def job(self, operation, callback=None, message='正在读取设备设置…'):
        if self.worker is not None:
            return False
        self.menu.busy = True
        self.menu.message = message
        def work():
            try:
                result = operation()
                self.results.put((True, result, callback))
            except DeviceControlError as exc:
                self.results.put((False, str(exc), None))
            except Exception:
                # Do not expose command output, config contents or passwords.
                self.results.put((False, '操作未完成，请稍后重试；原资料已保留。', None))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        return True

    def poll(self):
        try:
            ok, value, callback = self.results.get_nowait()
        except queue.Empty:
            return
        self.worker = None
        self.menu.busy = False
        self.menu.message = '' if ok else value
        if ok and callback:
            callback(value)
        self.populate()
        if self.refresh_pending:
            self.refresh_pending = False
            self.refresh()

    def read_values(self):
        """后台读取设置；只有灯光页显式修复灯光，其他页面和快照保持只读。"""
        lights_error = ''
        if self.menu.active and self.menu.category == 'lights':
            try:
                self.device.ensure_lights()
            except (DeviceControlError, OSError):
                lights_error = '灯光恢复未完成，请重新打开灯光设置；仍失败请联系客服。'
        result = {'snapshot': self.device.snapshot()}
        if lights_error:
            # 配置可读不代表进程已启动成功，保留明确错误，不能显示为恢复完成。
            result['snapshot'].setdefault('errors', {})['lights'] = lights_error
            result['lights_error'] = lights_error
        try:
            result['games'] = self.device.game_settings()
        except (DeviceControlError, OSError):
            result['games'] = {}
        try:
            result['boot'] = self.device.boot_choice()
        except (DeviceControlError, OSError):
            result['boot'] = None
        return result

    def accept_values(self, values):
        self.snapshot = values['snapshot']
        self.games = values['games']
        self.boot_choice = values['boot']
        if self.menu.active and self.menu.category == 'lights':
            self.menu.message = values.get('lights_error', '')
        if not self.device.desktop:
            try:
                atomic_json(self.app.data / 'settings-status.json', {
                    'version': self.version, 'timestamp': time.time(),
                    'categories': len(self.menu.categories), 'device': self.snapshot,
                    'game_settings': self.games, 'boot_choice': self.boot_choice})
            except OSError:
                # 记录写入失败不能掩盖灯光恢复失败，否则用户会误以为设备已经恢复。
                lights_error = values.get('lights_error')
                self.menu.message = (lights_error + '运行记录也暂未保存。' if lights_error
                                     else '设置已读取，运行记录暂未保存。')

    def refresh(self):
        if not self.job(self.read_values, self.accept_values):
            self.refresh_pending = True

    def change(self, operation, message='正在保存设置…'):
        def work():
            operation()
            return self.read_values()
        def finish(values):
            self.accept_values(values)
            self.menu.message = values.get('lights_error') or ('已保存' + ('（电脑演示）' if self.device.desktop else ''))
        self.job(work, finish, message)

    def ask(self, title, text, callback):
        self.confirm = {'title': title, 'text': text, 'callback': callback}

    def clear_play_history(self):
        if self.worker is not None:
            self.menu.message = '设置正在处理，请稍后再试。'
            return
        self.confirm = {
            'title': '清除游玩记录',
            'text': '清空新界面的最近游玩列表和游玩统计。\n游戏存档、收藏、专辑和授权均保留。\n清除后，下一次游玩会开始记录新的历史。',
            'action': 'x', 'callback': self.commit_clear_play_history,
            'footer': 'X  确认清除      B  取消',
            'footer_labels': [('X', '确认清除'), ('B', '取消')],
        }

    def commit_clear_play_history(self):
        if self.worker is not None:
            self.menu.message = '设置正在处理，请稍后再试。'
            return
        try:
            self.app.library.clear_play_history()
        except (OSError, ValueError, TypeError):
            self.menu.message = '清除未完成，游玩记录已保留，请稍后重试。'
            return
        self.app.rows = self.app.library.rows()
        self.app.row = next((i for i,r in enumerate(self.app.rows) if r['items']), 0)
        self.app.columns = [0] * len(self.app.rows)
        self.app.row_offsets = [0.0] * len(self.app.rows)
        self.app.scroll = 0.0
        self.app.stack = []
        self.app.grid = []
        self.app.grid_index = 0
        self.app.grid_scroll = 0.0
        self.app.detail = None
        self.app.page = 'home'
        self.menu.message = '游玩记录已清除，游戏存档和收藏已保留。'
        self.populate()




    def exit_original(self):
        # 售后维护入口也要等存档事务结束，不允许从快捷键绕过互斥。
        if self.app.save_backups.busy:
            self.app.notify('存档正在处理中，请稍后再试。')
            return
        # Called only by the app's deliberate maintenance key sequence.
        self.app.exit_code = 64 if self.app.boot_mode else 0
        self.app.running = False

    def power(self, operation):
        # 返回是否真正发起了电源任务；更新入队后要据此判断重启有没有开始。
        # 禁止菜单重启切断恢复事务；正常完成后才允许关机。
        if self.app.save_backups.busy:
            self.app.notify('存档正在处理中，请稍后再试。')
            return False
        if self.app.game_manager.worker is not None:
            self.app.notify('正在删除游戏，请稍后再试。')
            return False
        transfer = self.app.update_transfer.transfer
        if self.app.update_transfer.worker is not None or (transfer and not transfer.idle()):
            self.app.notify('更新包正在接收或核对，请完成后再重启或关机。')
            return False
        if self.device.desktop:
            self.menu.message = '电脑预览不会重启或关机。'
            return False
        self.app.pocket.close()
        self.app.game_transfer.close()
        self.app.update_transfer.close()
        def execute():
            subprocess.run(['/usr/bin/systemctl', operation], check=True, timeout=10,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return self.job(execute, message='正在重启…' if operation == 'reboot' else '正在关机…')

    def check_system_update(self):
        """后台查询 TongNianOS 仓库；只取版本号，不向界面暴露命令输出。"""
        def check():
            result = subprocess.run(
                ['/usr/bin/rocknix-update', 'check'],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, timeout=90)
            return (result.returncode, (result.stdout or '').strip(),
                    (result.stderr or '').strip())

        def done(values):
            code, output, error = values
            tag = output.splitlines()[-1].strip() if output else ''
            if code == 0 and tag:
                self.ask('发现系统更新',
                         '新版本 ' + tag + ' 可用。\n下载完成后会重启并自动安装。\n确认下载并安装？',
                         self.install_system_update)
            elif 'No update available' in error:
                self.menu.message = '当前已经是最新版本。'
            else:
                self.menu.message = '暂时无法连接更新服务器，请检查网络后重试。'
        self.job(check, done, '正在检查系统更新…')

    def install_system_update(self):
        def download():
            result = subprocess.run(
                ['/usr/bin/rocknix-update', 'update'],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=3600)
            if result.returncode != 0:
                raise DeviceControlError('系统更新下载失败，请检查网络或存储空间后重试。')
            return True

        def done(_):
            self.menu.message = '系统更新已下载，正在重启安装…'
            self.power('reboot')
        self.job(download, done, '正在下载系统更新，请勿断电…')

    def entry(self, title, value, callback, secret=False, limit=63):
        self.text_entry = TextEntry(title, value, secret=secret, max_length=limit)
        self.text_callback = callback

    def populate(self):
        snap = self.snapshot
        def item(key, label, value='', description='', kind='action', enabled=True):
            return dict(id=key, label=label, value=value, description=description, kind=kind, enabled=enabled)
        mode = snap.get('led_mode')
        power_light = snap.get('power_light')
        self.menu.set_items('lights', [
            item('led_mode', '摇杆灯模式', LIGHT_NAMES[LED_MODES.index(mode)] if mode in LED_MODES else '未读取', '左右切换摇杆灯模式；关闭时会清空全部灯珠。', 'choice', mode is not None),
            item('power_light', '电源灯光', POWER_LIGHT_NAMES.get(power_light, '未读取'), '左右切换电源灯：蓝色、红色、紫色或关闭。', 'choice', power_light is not None)])
        game_rows = []
        for key, label, desc in (
            ('video_smooth', '画面平滑', '适用于使用 RetroArch 的模拟器，下次启动游戏生效。'),
            ('video_scale_integer', '整数倍缩放', '减少像素比例变形；部分游戏会留下黑边。'),
            ('aspect_ratio_index', '画面比例', '适用于 RetroArch；游戏单独保存的设置可能优先。'),
            ('fps_show', '显示帧率', '在游戏画面中显示运行帧率。'),
            ('savestate_auto_save', '退出时自动存档', '适用于支持即时存档的 RetroArch 核心。不会清理现有存档。'),
            ('savestate_auto_load', '进入时自动读档', '从已保存的自动存档继续；部分核心不支持。')):
            value = self.games.get(key)
            display = RATIO_NAMES[RATIOS.index(value)] if key == 'aspect_ratio_index' and value in RATIOS else onoff(value)
            if value is None:
                display = '跟随模拟器'
            game_rows.append(item(key, label, display, desc, 'choice' if key == 'aspect_ratio_index' else 'toggle', bool(self.games)))
        # 隐藏恢复独立于当前选择，管理入口只对选中的游戏提供操作。
        self.menu.set_items('games', [item('stardew_backups', '星露谷存档保护与找回', '保护状态 / 找回', '增强版：启动前、保存后自动保护；可找回已删除农场及每日备份。'), item('refresh_library', '刷新游戏库', '读取游戏卡', '换游戏库或从电脑拷入游戏后使用；不改游戏和存档。'), item('manage_game', '管理当前游戏', '隐藏 / 删除 / 核心', '在游戏列表选中游戏后使用；删除默认保留存档。', enabled=bool(self.selected_game)), item('hidden_games', '已隐藏游戏', str(len(self.app.library.hidden_games())) + ' 款', '恢复当前游戏卡上的隐藏游戏，文件和原有收藏均保留。'), item('phone_upload', '手机传游戏', '扫码', '与手机连接同一 Wi-Fi，传入自己的游戏文件。'), item('phone_games', '我传的游戏', str(len(self.app.library.phone_games())) + ' 款')] + game_rows)
        self.menu.set_items('interface', [
            item('pocket', '随身看与听', '打开', 'TXT 小说、本地音乐和手机扫码传文件。'),
            item('theme', '主题更换', graphics.theme_name(), '更换界面配色；手机传游戏页面同步使用。'),
            item('motion', '柔和动效', onoff(self.app.library.state['motion']), '栏目切换与焦点移动。', 'toggle'),
            item('intro', '开场欢迎画面', onoff(self.app.library.state['intro']), '进入新界面时播放品牌画面，可按任意键跳过。', 'toggle'),
            item('layout', '游戏展示', '四列 · 大字', '保留适合 4:3 屏幕的四列布局。', 'info'),
            item('about', '关于 FrabbitOS', self.version.split('-')[0])])
        pads = self.app.input_info
        self.menu.set_items('controls', [
            item('pad', '已连接手柄', str(len(pads)) + ' 个', ' / '.join(pad['name'] for pad in pads) or '尚未发现手柄', 'info'),
            item('input_test', '查看按键与摇杆', '进入', '查看新界面识别到的按键和摇杆动作，按 B 返回。'),
            item('pad_test', '手柄测试', '启动', '打开系统手柄测试工具，可测试按键、摇杆与震动；同时按 START + BACK 两次退出。')])
        volume = snap.get('volume')
        self.menu.set_items('audio', [
            item('volume', '音量', str(volume) + '%' if volume is not None else '未读取', '左右每次调整 5%，也可使用机身音量键。', 'choice', volume is not None),
            item('mute', '静音', onoff(volume == 0) if volume is not None else '未读取', '关闭静音后恢复本次静音前的音量。', 'toggle', volume is not None)])
        networks = snap.get('networks', [])
        current = next((n['name'] for n in networks if n['connected']), '未连接')
        network_rows = [
            item('wifi', '无线网络', onoff(snap.get('wifi_powered')), '关闭网络会断开与电脑的连接。', 'toggle', snap.get('wifi_powered') is not None),
            item('connection', '当前网络', current, kind='info'),
            item('ip', '网络地址', snap.get('ip') or '未取得地址', kind='info'),
            item('scan', '搜索附近网络', '搜索', '连接加密网络时，可用方向键和 A 输入密码。')]
        for network in networks:
            supported = network['security'] in ('open', 'psk')
            network_rows.append(item('wifi:' + network['id'], network['name'], '已连接' if network['connected'] else '连接', '暂不支持企业网络和 WEP。' if not supported else '选择后连接此网络。', enabled=supported))
        self.menu.set_items('network', network_rows)
        collection_rows = [item('favorites', '我的收藏', str(len(self.app.library.favorites())) + ' 款'),
                           item('recent', '最近游玩', str(len(self.app.library.recent())) + ' 款'),
                           item('clear_history', '一键清除游玩记录', '清除', '清空新界面最近游玩和统计，保留游戏存档与收藏。'),
                           item('platforms', '全部平台', '查看')]
        if self.collections:
            collection_rows += [item('new_collection', '新建游戏专辑', '创建', '名称可直接使用默认值，也可输入字母或数字。'),
                                item('collection_mode', '选择专辑时', '加入／移出当前游戏' if self.collection_mode == 'edit' else '查看专辑', '先在游戏列表选中一款游戏，再打开本菜单即可加入或移出专辑。', 'choice', bool(self.selected_game))]
            for row in self.collections.collections:
                edit = self.collection_mode == 'edit' and self.selected_game
                value = ('移出' if self.selected_game['id'] in row['games'] else '加入') if edit else str(len(self.app.library.visible_games(self.collections.items(row['id'])))) + ' 款'
                description = ('当前游戏：' + self.app.library.title(self.selected_game)) if edit else '按 A 查看此专辑中的游戏。'
                collection_rows.append(item('collection:' + row['id'], row['name'], value, description))
        else:
            collection_rows.append(item('collection_error', '专辑资料', '暂不可用', self.collection_error, 'info'))
        for row in self.original_collections:
            collection_rows.append(item(row['id'], row['name'], '原系统专辑', '查看已有专辑中的游戏，保留原专辑内容。'))
        self.menu.set_items('collections', collection_rows)
        brightness = snap.get('brightness')
        storage = snap.get('storage')
        free = f"{storage['free'] / (1024**3):.1f} GB 可用" if storage else '未读取'
        self.menu.set_items('system', [
            item('usage_help', '使用帮助', '离线查看', '按键、保存退出、美化、手机上传与存档备份。'),
            item('support_info', '售后信息', '查看', '集中显示发布版本、设备编号和网络地址，方便拍照反馈。'),
            item('phone_update', '功能更新', '扫码 / 确认', '手机上传 ZIP 功能包并查看说明；掌机核对并确认后才重启安装。'),
            item('system_update', '系统更新', '检查 / 下载', '从 TongNianOS 仓库检查在线更新；下载完成后重启安装。'),
            item('brightness', '屏幕亮度', str(brightness) + '%' if brightness is not None else '未读取', '左右每次调整 5%，最低保持 5%。', 'choice', brightness is not None),
            item('storage', '游戏存储空间', free, '此数值对应游戏目录所在分区。', 'info'),
            item('refresh', '刷新设备状态', '刷新'),
            item('about', '版本与关于', self.version.split('-')[0])])
        self.menu.set_items('power', [item('home', '返回游戏首页', '返回'),
            item('reboot', '重新启动', '重启'), item('shutdown', '关闭游戏机', '关机')])

    def handle(self, action):
        if self.text_entry:
            event = self.text_entry.handle(action)
            if event:
                callback = self.text_callback
                self.text_entry = self.text_callback = None
                if event['type'] == 'submit':
                    callback(event['value'])
            return
        if self.theme_picker:
            picker = self.theme_picker
            if action == 'up':
                picker['index'] = (picker['index'] - 1) % len(graphics.THEMES)
            elif action == 'down':
                picker['index'] = (picker['index'] + 1) % len(graphics.THEMES)
            elif action == 'a':
                self.apply_theme(graphics.THEMES[picker['index']]['id'])
            elif action in ('b', 'start'):
                self.theme_picker = None
            return
        if self.confirm:
            if action == 'b':
                self.confirm = None
            elif action == self.confirm.get('action', 'a') and self.confirm.get('callback'):
                callback = self.confirm['callback']
                self.confirm = None
                callback()
            return
        if self.input_test:
            self.last_input = {'a': 'A · 确定', 'b': 'B · 返回', 'x': 'X · 收藏', 'y': 'Y', 'start': 'START', 'select': 'SELECT', 'up': '上', 'down': '下', 'left': '左', 'right': '右', 'leftshoulder': 'L', 'rightshoulder': 'R'}.get(action, action)
            if action == 'b':
                self.input_test = False
            return
        if action == 'start':
            self.menu.close()
            return
        event = self.menu.handle(action)
        # 从其他分类移动到灯光页也必须走后台恢复，不能只覆盖直接 open('lights')。
        if event and event['type'] == 'category' and event['category'] == 'lights':
            self.refresh()
            return
        if not event or event['type'] not in ('activate', 'adjust'):
            return
        key, delta = event['item'], event.get('delta', 1)
        try:
            self.activate(key, delta)
        except (ValueError, OSError, StopIteration):
            self.menu.message = '操作未完成，原资料已保留。'
        self.populate()

    def activate(self, key, delta):
        # 即使被其他内部路径调用，也不能在存档写入中触发系统操作。
        if self.app.save_backups.busy:
            self.menu.message = '存档正在处理中，请稍后再试。'
            return
        # 即使菜单因其他路径保持打开，也禁止启动扫描、传输和重启。
        if self.app.game_manager.worker is not None:
            self.menu.message = '游戏管理正在处理，请稍后再试。'
            return
        snap = self.snapshot
        if key == 'theme':
            self.theme_picker = {'index': self.theme_index()}
            return
        if key in ('usage_help', 'support_info'):
            self.menu.close()
            self.app.support.open('help' if key == 'usage_help' else 'info')
        elif key == 'stardew_backups':
            self.menu.close()
            self.app.save_backups.open()
        elif key in ('motion', 'intro'):
            self.app.library.state[key] = not self.app.library.state[key]
            self.app.library.save()
        elif key == 'led_mode':
            self.change(lambda: self.device.set_lights(cycle(LED_MODES, snap['led_mode'], delta)))
        elif key == 'power_light':
            self.change(lambda: self.device.set_power_light(cycle(POWER_LIGHTS, snap['power_light'], delta)))
        elif key in GAME_KEYS:
            current = self.games.get(key)
            value = (RATIOS[0] if current is None else cycle(RATIOS, current, delta)) if key == 'aspect_ratio_index' else not current
            self.change(lambda: self.device.set_game_setting(key, value))
        elif key == 'volume':
            value = max(0, min(100, snap['volume'] + 5 * delta))
            self.change(lambda: self.device.set_volume(value))
        elif key == 'mute':
            if snap['volume']:
                self.unmute_volume = snap['volume']
            value = 0 if snap['volume'] else self.unmute_volume
            self.change(lambda: self.device.set_volume(value))
        elif key == 'brightness':
            value = max(5, min(100, snap['brightness'] + 5 * delta))
            self.change(lambda: self.device.set_brightness(value))
        elif key == 'refresh':
            if not self.startup_ready or self.startup_warnings:
                self.initialize_device()
                self.refresh_pending = True
            else:
                self.refresh()
        elif key == 'refresh_library':
            self.menu.close()
            self.app.page = 'home'
            self.app.library_runtime.start()
        elif key == 'clear_history':
            self.clear_play_history()
        elif key == 'wifi':
            value = not snap['wifi_powered']
            operation = lambda: self.change(lambda: self.device.set_wifi_enabled(value))
            if not value:
                self.ask('关闭无线网络', '电脑与游戏机的网络连接将中断。确认关闭无线网络？', operation)
            else:
                operation()
        elif key == 'scan':
            self.change(self.device.scan_networks, '正在搜索附近网络…')
        elif key.startswith('wifi:'):
            network = next(n for n in snap['networks'] if n['id'] == key[5:])
            if network['connected']:
                self.menu.message = '已连接此网络。'
            elif network['security'] == 'open':
                self.ask('连接无线网络', '连接至 ' + network['name'], lambda: self.change(lambda: self.device.connect_wifi(network['id']), '正在连接网络…'))
            else:
                self.entry('输入网络密码', '', lambda password: self.change(lambda: self.device.connect_wifi(network['id'], password), '正在连接网络…'), secret=True, limit=64)
        elif key == 'input_test':
            self.input_test = True
        elif key == 'pad_test':
            self.menu.close()
            self.app.pad_test()
        elif key == 'about':
            self.menu.close()
            self.app.stack.append(self.app.snapshot_navigation())
            # 在页面入口计算一次可浏览数量，关于页每帧仅绘制已缓存数值。
            self.app.about_visible_count = len(self.app.library.visible_games(self.app.library.ordered_games))
            self.app.page = 'about'
        elif key == 'phone_update':
            self.menu.close()
            self.app.update_transfer.open()
        elif key == 'system_update':
            self.check_system_update()
        elif key in ('phone_upload', 'phone_games'):
            self.menu.close()
            if key == 'phone_upload': self.app.game_transfer.open()
            else: self.app.game_transfer.show_games()
        elif key == 'manage_game':
            game=self.selected_game
            self.menu.close()
            self.app.game_manager.open(game)
        elif key == 'hidden_games':
            self.menu.close()
            self.app.game_manager.open_hidden()
        elif key == 'pocket':
            self.menu.close()
            self.app.pocket.open()
        elif key in ('favorites', 'recent'):
            self.menu.close()
            self.app.show_grid('我的收藏' if key == 'favorites' else '最近游玩', self.app.library.favorites() if key == 'favorites' else self.app.library.recent(), 1)
        elif key in ('home', 'platforms'):
            self.menu.close()
            self.app.page = 'home'
            self.app.stack = []
            if key == 'platforms':
                self.app.row = 5
        elif key == 'new_collection':
            def create(name):
                try:
                    self.collections.create(name)
                    self.app.refresh_home_rows()
                    self.menu.message = '专辑已创建；切换为加入游戏后，选择该专辑。'
                except (ValueError, OSError) as exc:
                    self.menu.message = str(exc) if isinstance(exc, ValueError) else '专辑保存失败。'
                self.populate()
            count = len(self.collections.collections) + 1
            self.entry('新建游戏专辑', '专辑 ' + str(count), create, limit=20)
        elif key == 'collection_mode':
            self.collection_mode = 'edit' if self.collection_mode == 'view' else 'view'
        elif key.startswith('collection:'):
            collection_id = key.split(':', 1)[1]
            if self.collection_mode == 'edit' and self.selected_game:
                added = self.collections.toggle(collection_id, self.selected_game['id'])
                self.app.refresh_home_rows()
                self.menu.message = '已加入专辑' if added else '已移出专辑'
            else:
                row = self.collections.find(collection_id)
                self.menu.close()
                self.app.show_grid(row['name'], self.collections.items(collection_id), 1)
        elif key.startswith('original:'):
            row = next(row for row in self.original_collections if row['id'] == key)
            self.menu.close()
            self.app.show_grid(row['name'], row['items'], 1)
        elif key in ('reboot', 'shutdown'):
            self.ask('重新启动' if key == 'reboot' else '关闭游戏机', '确认重启游戏机？' if key == 'reboot' else '确认关闭游戏机？', lambda: self.power('reboot' if key == 'reboot' else 'poweroff'))

    def theme_index(self):
        return next((index for index, theme in enumerate(graphics.THEMES)
                     if theme['id'] == graphics.current_theme()), 0)

    def apply_theme(self, theme_id):
        graphics.set_theme(theme_id)
        self.theme_picker = None
        try:
            atomic_json(self.app.data / 'theme.json',
                        {'id': theme_id, 'timestamp': time.time()})
            self.menu.message = '已切换主题：' + graphics.theme_name(theme_id)
        except OSError:
            self.menu.message = '主题已切换，但保存失败；重启后会恢复原主题。'
        self.populate()

    def draw_theme_picker(self, canvas):
        canvas.rect(0, 0, 1024, 768, (18, 21, 25), 245)
        top = 74
        canvas.round_rect(196, top, 632, 620, 18, (31, 35, 40))
        canvas.text('主题更换', 240, top + 30, 32, (232, 232, 226), bold=True)
        canvas.text('A  使用      B  返回', 240, top + 76, 20, (190, 169, 135))
        # 主题数量增加后自动压缩行距，保证 6 套以上仍完整显示在面板内。
        step = min(104, 474 // max(1, len(graphics.THEMES)))
        for index, theme in enumerate(graphics.THEMES):
            y = top + 126 + index * step
            selected = index == self.theme_picker['index']
            if selected:
                canvas.round_rect(224, y - 10, 576, step - 6, 14, theme['accent'], 48)
            # 预览块同时显示主题底色、文字色和强调色，避免深色主题看起来只是一块黑。
            canvas.round_rect(248, y, 62, 62, 12, theme['bg'])
            canvas.rect(248, y + 42, 62, 20, theme['accent'])
            canvas.rect(256, y + 11, 34, 5, theme['text'], 230)
            canvas.rect(256, y + 21, 24, 4, theme['text2'], 200)
            canvas.rect(248, y, 62, 62, theme['accent'], 255, border=True)
            canvas.text(theme['name'], 332, y + 2, 28,
                        (232, 232, 226) if selected else (202, 205, 202), bold=selected)
            canvas.text(theme['description'], 332, y + 40, 18, (178, 181, 179))
            if theme['id'] == graphics.current_theme():
                canvas.text('使用中', 748, y + 20, 18, (190, 169, 135))

    def draw(self, canvas):
        self.menu.draw(canvas)
        if self.text_entry:
            self.text_entry.draw(canvas)
        elif self.confirm or self.input_test:
            canvas.rect(0, 98, 1024, 606, (18, 21, 25), 245)
            canvas.round_rect(116, 196, 792, 388, 16, (31, 35, 40))
            title = self.confirm['title'] if self.confirm else '按键与摇杆'
            text = self.confirm['text'] if self.confirm else self.last_input
            canvas.text(title, 160, 236, 32, (232, 232, 226), bold=True)
            canvas.paragraph(text, 160, 308, 698, 26, (202, 205, 202), lines=5, gap=12)
            footer = self.confirm.get('footer', 'A  确认      B  取消') if self.confirm else 'B  返回菜单'
            canvas.text(footer, 160, 517, 24, (190, 169, 135))
        if self.theme_picker:
            self.draw_theme_picker(canvas)
