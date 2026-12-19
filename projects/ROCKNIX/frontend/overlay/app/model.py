"""Device library and local user state. No ROM, save or ES configuration writes."""
from __future__ import annotations

import json
import hashlib
import os
import pickle
import time
import unicodedata
import warnings
from functools import lru_cache
from pathlib import Path
from curated_collections import build_groups, load_manifest, LEGACY_GIRLS_ALBUM
from game_preferences import GamePreferences


def normalize_search(value):
    """统一大小写和全半角，移除分隔符；只用于搜索，不修改游戏资料和路径。"""
    return ''.join(c for c in unicodedata.normalize('NFKC', str(value or '')).casefold() if c.isalnum())


@lru_cache(maxsize=1)
def load_search_initials():
    """首字母字库只加载一次；缺失时保留旧搜索，不导致整个前端无法启动。"""
    try:
        path = Path(__file__).with_name('search-initials.json')
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError('首字母字库超过大小限制')
        data = json.loads(path.read_text(encoding='utf-8'))
        chars = data['characters']
        if data.get('schema') != 1 or not isinstance(chars, dict) or not chars:
            raise ValueError('首字母字库格式不正确')
        if not all(isinstance(k, str) and len(k) == 1 and isinstance(v, str) and v
                   and v.isascii() and v.isalpha() and v.islower() for k, v in chars.items()):
            raise ValueError('首字母字库包含无效条目')
        return chars
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warnings.warn('首字母字库不可用，保留原有文字与别名搜索：' + str(exc), RuntimeWarning)
        return {}


def build_search_record(game):
    """启动、刷新重建、即时导入共用一个入口，保留旧别名并补齐标题首字母。"""
    fields = ('title', 'display_title', 'system', 'search', 'search_alias', 'searchAlias', 'pinyin', 'initials', 'rom')
    values = [str(game.get(key) or '') for key in fields]
    text = ' '.join(values).casefold()
    # 各字段分别规范化，避免把两个无关字段拼成一个可命中的词。
    parts = [text] + [normalize_search(value) for value in values]
    chars = load_search_initials()
    alternatives = []
    for title in dict.fromkeys(game.get(key) for key in ('title', 'display_title', 'source_title') if game.get(key)):
        # 汉字取各读音首字母，英文和数字按原样保留；未收录字符保留而非猜读音。
        slots = tuple(chars.get(c, c) for c in normalize_search(title))
        parts.append(''.join(slot[0] for slot in slots))
        if any(len(slot) > 1 for slot in slots):
            alternatives.append(slots)
    return ' '.join(parts), tuple(alternatives)


def matches_initials(alternatives, term):
    """按连续位置匹配多音字首字母，不展开指数增长的所有读音组合。"""
    if not term.isascii() or not term.isalnum():
        return False
    for slots in alternatives:
        for start in range(len(slots) - len(term) + 1):
            if term[0] in slots[start] and all(letter in slots[start + offset]
                                              for offset, letter in enumerate(term[1:], 1)):
                return True
    return False


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _cache_fingerprint(games, extra=''):
    """库内容指纹：标题、别名或内置名单变化时缓存自动失效并重建。"""
    digest = hashlib.sha1()
    for game in games:
        digest.update('\x1f'.join(str(game.get(key) or '') for key in
                                  ('id', 'title', 'display_title', 'source_title', 'search',
                                   'search_alias', 'searchAlias', 'system', 'rom')
                                  ).encode('utf-8', 'replace'))
        digest.update(b'\x1e')
    digest.update(extra.encode('utf-8', 'replace'))
    return digest.hexdigest()


def _cache_load(path, fingerprint):
    """读取索引缓存；文件损坏或指纹变化时返回 None，由调用方重建。"""
    try:
        with Path(path).open('rb') as stream:
            payload = pickle.load(stream)
        if payload.get('schema') == 1 and payload.get('fingerprint') == fingerprint:
            return payload
    except (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError, pickle.UnpicklingError):
        pass
    return None


def _cache_store(path, fingerprint, **extra):
    """原子写入索引缓存；缓存失败只影响下次启动速度，不影响界面。"""
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    try:
        with temporary.open('wb') as stream:
            pickle.dump(dict(schema=1, fingerprint=fingerprint, **extra),
                        stream, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temporary, path)
    except OSError:
        pass


def build_search_index(games, folder, fingerprint):
    """搜索索引计算最耗时，按内容指纹缓存为二进制，命中时直接反序列化。"""
    path = Path(folder) / 'search-index.bin'
    payload = _cache_load(path, fingerprint)
    if payload is not None:
        values, initials = payload['values'], payload['initials']
        if len(values) == len(games) and len(initials) == len(games):
            return values, initials
    records = {game['id']: build_search_record(game) for game in games}
    values = {key: record[0] for key, record in records.items()}
    initials = {key: record[1] for key, record in records.items()}
    _cache_store(path, fingerprint, values=values, initials=initials)
    return values, initials


def build_groups_cached(games, manifest, folder, fingerprint):
    """内置精选分组按名单与库内容指纹缓存，避免每次启动重新匹配全部游戏。"""
    path = Path(folder) / 'curated-groups.bin'
    payload = _cache_load(path, fingerprint)
    if payload is not None:
        try:
            groups = []
            for group in payload['groups']:
                items = [games[key] for key in group['items'] if key in games]
                if len(items) != len(group['items']):
                    raise ValueError('缓存成员缺失')
                groups.append({'id': group['id'], 'name': group['name'], 'items': items})
            return groups
        except (ValueError, KeyError, TypeError):
            pass
    groups = build_groups(games, manifest)
    _cache_store(path, fingerprint,
                 groups=[{'id': group['id'], 'name': group['name'],
                          'items': [item['id'] for item in group['items']]}
                         for group in groups])
    return groups


class Library:
    def __init__(self, catalog, design, state_path):
        """从当前目录构建游戏、搜索和内置精选索引，个人状态独立恢复。"""
        # 直接构建和缓存启动共用恢复规则，且不会因卡不可读而清掉条目。
        from game_delete_state import completed_removals, reconcile_catalog
        catalog = reconcile_catalog(catalog, Path(state_path).parent)
        self.catalog = catalog
        self.design = design
        self.state_path = Path(state_path)
        # 隐藏与核心记录独立于扫描缓存，缺卡或换卡不清除这些偏好。
        self.preferences = GamePreferences(self.state_path.parent / 'game-preferences.json')
        self.user_collections = None
        self.games = {game['id']: dict(game) for game in catalog['games']}
        from game_imports import load_imported
        for game in load_imported():
            self.games[game['id']] = game
        restored_removals = completed_removals(self.state_path.parent)
        for record in restored_removals:
            current = self.games.get(record['gameId'])
            if current and (current.get('rom') or current.get('path')) == record['rom']:
                self.games.pop(record['gameId'], None)
        self.systems = catalog.get('systems', [])
        if isinstance(self.systems, dict):
            self.systems = [dict(info, id=key) for key, info in self.systems.items()]
        aliases = {p['id']: p['name'] for p in design['platforms']}
        self.platform_names = {
            p.get('id', p.get('name')): aliases.get(p.get('platform'), p.get('display_name', p.get('fullname', p.get('name', p.get('id')))))
            for p in self.systems
        }
        self.state = {'version': 1, 'favorites': [], 'recent': [], 'motion': True, 'intro': True, 'history_cleared': False}
        if not self.state_path.exists():
            self.state['recent'] = [
                {'id': key, 'last_played': self.games[key].get('lastplayed', ''), 'source': 'device_gamelist'}
                for key in catalog.get('recentIds', []) if key in self.games and self.games[key].get('playcount', 0) > 0
            ][:6]
        if self.state_path.exists():
            try:
                existing = json.loads(self.state_path.read_text(encoding='utf-8'))
                if not isinstance(existing, dict):
                    raise ValueError('State is not an object')
                for key in self.state:
                    if key in existing and type(existing[key]) is type(self.state[key]):
                        self.state[key] = existing[key]
            except (OSError, ValueError, TypeError):
                backup = self.state_path.with_name('state.unreadable-' + str(int(time.time())) + '.json')
                try:
                    backup.write_bytes(self.state_path.read_bytes())
                except OSError:
                    pass
        self.state['favorites'] = list(dict.fromkeys(
            key for key in self.state['favorites'] if isinstance(key, str)))
        self.state['recent'] = [r for r in self.state['recent']
                                if isinstance(r, dict) and isinstance(r.get('id'), str)
                                ][:30]
        # 只清理有操作证据且未重新出现的游戏，保留暂时缺卡的个人记录。
        deleted_ids = {r['gameId'] for r in restored_removals if r['gameId'] not in self.games}
        self.state['favorites'] = [key for key in self.state['favorites'] if key not in deleted_ids]
        self.state['recent'] = [row for row in self.state['recent'] if row['id'] not in deleted_ids]
        if self.state['history_cleared']:
            self._clear_imported_statistics()
        self.design_games = {g['id']: g for g in design['games']}
        self.featured = []
        for design_id in design['featuredIds']:
            matches = [g for g in self.games.values() if g.get('featured_id') == design_id]
            ordered = catalog.get('featured_ids', catalog.get('featuredIds', []))
            matches.sort(key=lambda g: ordered.index(g['id']) if g['id'] in ordered else 999)
            if matches:
                game = matches[0]
                game['design_id'] = design_id
                self.featured.append(game)
            else:
                continue
        self.ordered_games = list(self.games.values())
        # 内置分组独立于个人专辑，仅在游戏库建立或成员变化时重新匹配。
        self.curated_manifest = load_manifest()
        # 首字母索引与精选分组都按内容指纹缓存，启动只做一次线性哈希即可复用。
        fingerprint = _cache_fingerprint(
            self.ordered_games,
            json.dumps(self.curated_manifest, sort_keys=True, ensure_ascii=False))
        self.curated_groups = build_groups_cached(self.games, self.curated_manifest,
                                                  self.state_path.parent, fingerprint)
        # 统一索引只在游戏库建立时计算，查询时不读取文件或调用网络服务。
        self.search_values, self.search_initials = build_search_index(
            self.ordered_games, self.state_path.parent, fingerprint)

    def save(self):
        atomic_json(self.state_path, self.state)

    def visible_games(self, games):
        """统一过滤所有普通展示入口，完整游戏表仍用于归属和删除核对。"""
        return [game for game in games if not self.preferences.is_hidden(game)]

    def hidden_games(self):
        """仅列出当前目录中可恢复的隐藏游戏，不制造缺卡游戏条目。"""
        return sorted((game for game in self.ordered_games
                       if not game.get('unavailable') and game.get('rom_exists') is not False
                       and self.preferences.is_hidden(game)),
                      key=lambda game: self.title(game).casefold())

    def reload_preferences(self):
        """管理操作或后台重建后刷新偏好快照，绘图路径不读取文件。"""
        self.preferences.reload()

    def add_games(self, games):
        """接收已写入游戏卡的游戏记录，同步搜索和内置精选，不改个人专辑。"""
        # 保留游戏字典对象供收藏使用；新导入与启动时使用同一套搜索字段。
        for game in games:
            key = game.get('id')
            if not key:
                continue
            self.games[key] = dict(game)
            text, alternatives = build_search_record(game)
            self.search_values[key] = text
            self.search_initials[key] = alternatives
        self.ordered_games = list(self.games.values())
        self.curated_groups = build_groups(self.games, self.curated_manifest)

    def add_phone_games(self, games):
        """接收已登记的导入游戏；只接受带来源标记的导入记录。"""
        self.add_games([game for game in games
                        if ((game.get('phone_import') and game['id'].startswith('phone-')) or
                            (game.get('download_import') and game['id'].startswith('download-')))])


    def remove_game(self, key):
        """游戏本体已删除后同步全部内存索引；存盘失败仍移除失效入口。"""
        state = dict(self.state, favorites=[g for g in self.state['favorites'] if g != key],
                     recent=[g for g in self.state['recent'] if g['id'] != key])
        try:
            atomic_json(self.state_path, state)
        finally:
            # 日志负责下次启动恢复，当前界面不因个人记录保存失败留下失效游戏。
            self.state = state
            self.games.pop(key, None)
            self.search_values.pop(key, None)
            self.search_initials.pop(key, None)
            self.ordered_games = list(self.games.values())
            self.curated_groups = build_groups(self.games, self.curated_manifest)
            self.featured = [game for game in self.featured if game['id'] != key]
            self.catalog['games'] = [game for game in self.catalog['games'] if game['id'] != key]
            for field in ('featured_ids', 'featuredIds', 'recentIds'):
                if isinstance(self.catalog.get(field), list):
                    self.catalog[field] = [value for value in self.catalog[field] if value != key]

    def remove_imported(self, key):
        """兼容旧导入入口，保留旧入口只接受导入游戏的约束。"""
        game = self.games.get(key)
        if not game or not (game.get('phone_import') or game.get('download_import')):
            raise ValueError('Only managed games can be removed')
        self.remove_game(key)


    def phone_games(self):
        """导入游戏入口同样遵守隐藏设置，底层导入记录继续保留。"""
        return sorted(self.visible_games(g for g in self.ordered_games if g.get('phone_import')),
                      key=lambda g: g['title'].casefold())

    def _clear_imported_statistics(self):
        # Imported catalogue statistics are immutable installation data. Suppress
        # them in this frontend after explicit clearing, including after restart.
        for game in self.games.values():
            game['playcount'] = 0
            game['lastplayed'] = ''

    def clear_play_history(self):
        # One atomic user-state commit: failed writes leave the visible state
        # unchanged. Keep favorites, interface choices, saves and catalog intact.
        cleared = dict(self.state, recent=[], history_cleared=True)
        atomic_json(self.state_path, cleared)
        self.state = cleared
        self._clear_imported_statistics()

    def toggle_favorite(self, game):
        if game['id'] not in self.games:
            return False
        favorites = self.state['favorites']
        if game['id'] in favorites:
            favorites.remove(game['id'])
        else:
            favorites.append(game['id'])
        self.save()
        return game['id'] in favorites

    def record_return(self, game, returncode, elapsed):
        # An unsuccessful launcher is not a game played. Never seed example history.
        if returncode != 0 or elapsed < 2 or game['id'] not in self.games:
            return
        recent = [r for r in self.state['recent'] if r['id'] != game['id']]
        recent.insert(0, {'id': game['id'], 'last_played': time.time(), 'seconds': round(elapsed)})
        self.state['recent'] = recent[:30]
        self.save()

    def recent(self):
        """隐藏最近记录只影响显示，恢复时仍可回到原来的顺序。"""
        return self.visible_games(self.games[r['id']] for r in self.state['recent']
                                  if r['id'] in self.games)[:6]

    def favorites(self):
        """收藏记录不因隐藏而删除，只过滤当前展示的成员。"""
        return self.visible_games(self.games[key] for key in self.state['favorites'] if key in self.games)

    def collection(self, field, value):
        """统一返回分类成员，内置精选不依赖个人专辑文件可用性。"""
        if field == 'curated':
            return self.visible_games(next((group['items'] for group in self.curated_groups
                                           if group['id'] == value), []))
        if field == 'album':
            return self.visible_games(self.user_collections.items(value)) if self.user_collections else []
        return self.visible_games(g for g in self.ordered_games if g.get(field) == value)

    def search(self, query):
        """同一查询中的词仍需全部命中，兼容旧文字搜索与新增首字母搜索。"""
        terms = [normalize_search(term) for term in str(query or '').split()]
        terms = [term for term in terms if term]
        if not terms:
            return []
        return [g for g in self.visible_games(self.ordered_games)
                if all(term in self.search_values[g['id']]
                       or matches_initials(self.search_initials[g['id']], term) for term in terms)]

    def title(self, game):
        design = self.design_games.get(game.get('design_id', ''), {})
        return game.get('display_title') or design.get('title', game.get('title', '未命名游戏'))

    def metadata(self, game, key):
        design = self.design_games.get(game.get('design_id', ''), {})
        return design.get(key) or game.get(key) or ''

    def platform_name(self, game):
        return self.platform_names.get(game.get('system'), game.get('system', '').upper())

    def rows(self):
        """首页依次显示女生精选和卡内金手指组，其他分类及个人专辑保持原序。"""
        rows = [
            {'title': '最近游玩', 'subtitle': '快速找到最近玩过的游戏', 'kind': 'games', 'items': self.recent()},
            {'title': '小秋精选', 'subtitle': '总有一个世界，让你愿意多待一会儿', 'kind': 'games', 'items': self.visible_games(self.featured)},
        ]
        for key, field, title, subtitle in [
            ('eras', 'era', '童年回忆', '沿着时光，找回熟悉的快乐'),
            ('series', 'series', '经典系列', '那些名字，一直都在'),
            ('genres', 'genre', '按类型找游戏', '今天，想玩点什么'),
        ]:
            items = []
            if key == 'genres':
                for group in self.curated_groups:
                    members = self.visible_games(group['items'])
                    if not members:
                        continue
                    items.append({'id': group['id'], 'name': group['name'], 'field': 'curated',
                                  'kind': 'category', 'count': len(members),
                                  'icon': 'shelf-featured', 'color': (231, 169, 185)})
            if key == 'genres' and self.user_collections:
                styles = {
                    '女生向精选': ('shelf-featured', (231, 169, 185)),
                    '田园与养成': ('genre-simulation', (135, 201, 169)),
                    '萌宠与冒险': ('genre-adventure', (232, 185, 120)),
                    '故事与解谜': ('genre-rpg', (174, 180, 235)),
                    '节奏与休闲': ('genre-puzzle', (125, 202, 212)),
                }
                for album in self.user_collections.collections:
                    # 只收起已知旧官方入口；不按名称吞并客户自建的同名专辑。
                    if (album['id'] == LEGACY_GIRLS_ALBUM
                            and any(group['id'] == 'girls-zh' for group in self.curated_groups)):
                        continue
                    icon, color = styles.get(album['name'], ('shelf-featured', (186, 166, 224)))
                    members = self.collection('album', album['id'])
                    if not members: continue
                    items.append({'id': album['id'], 'name': album['name'], 'field': 'album',
                                  'kind': 'category', 'count': len(members),
                                  'icon': icon, 'color': color})
            for entry in self.design[key]:
                item = dict(entry, field=field, kind='category')
                item['count'] = len(self.collection(field, item['id']))
                if item['count']: items.append(item)
            rows.append({'title': title, 'subtitle': subtitle, 'kind': key, 'items': items})
        systems = []
        for system in self.systems:
            key = system.get('id', system.get('name'))
            count = len(self.collection('system', key))
            if count:
                systems.append({'id': key, 'name': self.platform_names.get(key, key),
                                'count': count, 'field': 'system', 'kind': 'category'})
        rows.append({'title': '全部平台', 'subtitle': '每一段记忆，都有自己的来处',
                     'kind': 'platforms', 'items': systems})
        rows.append({'title': '随身看与听', 'subtitle': '把喜欢的，装进口袋', 'kind': 'tools', 'items': [
            # 图库独立入口直接读取已有截图，避免依赖音乐或传文件初始化。
            {'id':'screenshots','name':'截图图库','field':'gallery','icon':'shelf-featured','color':(147,205,179),'hint':'留住游戏瞬间'},
            {'id':'books','name':'我的书架','field':'pocket','icon':'shelf-series','color':(194,206,164),'hint':'TXT 小说'},
            {'id':'music','name':'口袋音乐','field':'pocket','icon':'shelf-featured','color':(153,189,223),'hint':'本地音乐'},
            {'id':'transfer','name':'手机传文件','field':'pocket','icon':'device-handheld','color':(147,205,179),'hint':'同 Wi-Fi 扫码'},
        ]})
        rows.append({'title': '我的游戏库', 'subtitle': '手机扫码传入，自动归类', 'kind': 'tools', 'items': [
            {'id':'upload','name':'手机传游戏','field':'game_transfer','icon':'device-handheld','color':(149,204,169),'hint':'扫码 · 自动归类'},
            {'id':'imported','name':'我传的游戏','field':'game_transfer','icon':'shelf-featured','color':(226,190,134),'hint':str(len(self.phone_games()))+' 款已传入'},
        ]})
        return rows


def move_grid(index, dx, dy, length, columns=6):
    if not length:
        return 0
    return max(0, min(length - 1, index + dx + dy * columns))
