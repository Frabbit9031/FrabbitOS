"""删除日志只记录已授权操作；恢复阶段永远不删除任何文件。"""
import copy
import errno
import hashlib
import json
import os
from pathlib import Path
import stat
import time
import uuid

MAX_RECORD_BYTES = 1024 * 1024
MAX_RECORDS = 10000
MAX_FILES = 2048
DEFAULT_DATA = Path(__file__).parent / 'data'


def _directory_identity(path):
    """拒绝链接目录，记录父目录及其全部祖先以识别拔卡和换卡。"""
    path = Path(path)
    result = []
    for entry in (path, *path.parents):
        info = entry.lstat()
        if (not stat.S_ISDIR(info.st_mode) or entry.is_symlink() or
                getattr(info, 'st_file_attributes', 0) & 0x400):
            raise ValueError('删除日志所在目录或游戏目录异常。')
        result.append([str(entry), info.st_dev, info.st_ino])
    return result


def _fsync_directory(path):
    """Linux 提交目录项；Windows 不支持目录 fsync，保留文件级刷新。"""
    if os.name == 'nt':
        return
    handle = os.open(str(path), os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def _encoded(record):
    """为日志生成稳定字节和校验摘要，用于拒绝截断或意外损坏。"""
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _write(path, record):
    """先落盘内容再原子替换并刷新父目录，任何失败都传给删除调用者。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _directory_identity(path.parent)
    _fsync_directory(path.parent.parent)
    payload = _encoded(dict(record=record, sha256=hashlib.sha256(_encoded(record)).hexdigest()))
    if len(payload) > MAX_RECORD_BYTES:
        raise ValueError('删除清单过大，请分次处理。')
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def begin_operation(plan, clear_saves, journal_dir=None):
    """持久记录确认范围后返回句柄；失败时不得开始实际删除。"""
    game = plan['game']
    rom = Path(plan.get('rom') or game.get('rom') or game.get('path') or '')
    chosen = [Path(p) for p in plan['files'] + (plan['saves'] if clear_saves else [])]
    if (not rom.is_absolute() or rom not in chosen or not chosen or
            len(chosen) > MAX_FILES or len(set(chosen)) != len(chosen) or
            any(not p.is_absolute() for p in chosen)):
        raise ValueError('删除确认清单无效。')
    if not isinstance(game.get('id'), str) or not game['id']:
        raise ValueError('删除游戏身份无效。')
    fingerprints = {str(p): list(plan['fingerprints'][str(p)]) for p in chosen}
    record = dict(schema=1, operation=uuid.uuid4().hex, created=time.time(),
                  gameId=game['id'], rom=str(rom), parentIdentity=_directory_identity(rom.parent),
                  clearSaves=bool(clear_saves), chosen=[str(p) for p in chosen],
                  fingerprints=fingerprints, removed=[], error=None, status='prepared')
    folder = Path(journal_dir) if journal_dir is not None else DEFAULT_DATA / 'game-delete'
    path = folder / (record['operation'] + '.json')
    _write(path, record)
    return dict(path=path, record=record)


def record_progress(operation, removed, error=None):
    """仅接受确认范围内的累积进度；写入失败不会假称日志已完成。"""
    record = copy.deepcopy(operation['record'])
    removed = [str(p) for p in removed]
    if (len(set(removed)) != len(removed) or not set(removed).issubset(record['chosen']) or
            not set(record['removed']).issubset(removed)):
        raise ValueError('删除进度不属于已确认清单。')
    record.update(removed=removed, error=str(error)[:1000] if error is not None else None,
                  status='error' if error is not None else ('complete' if set(removed) == set(record['chosen']) else 'partial'))
    _write(operation['path'], record)
    operation['record'] = record


def _read(path):
    """有界解析并验证日志结构；日志不会成为新的文件删除指令。"""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECORD_BYTES or info.st_nlink != 1:
        raise ValueError('日志类型或大小无效')
    with path.open('rb') as stream:
        raw = stream.read(MAX_RECORD_BYTES + 1)
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError('日志过大')
    envelope = json.loads(raw)
    record = envelope['record']
    if envelope['sha256'] != hashlib.sha256(_encoded(record)).hexdigest():
        raise ValueError('日志校验失败')
    if (record['schema'] != 1 or not isinstance(record['gameId'], str) or not record['gameId'] or
            not isinstance(record['rom'], str) or not Path(record['rom']).is_absolute() or
            not isinstance(record['chosen'], list) or not 1 <= len(record['chosen']) <= MAX_FILES or
            not all(isinstance(p, str) for p in record['chosen']) or record['rom'] not in record['chosen'] or
            not isinstance(record['removed'], list) or not all(isinstance(p, str) for p in record['removed']) or
            not set(record['removed']).issubset(record['chosen']) or
            not isinstance(record['parentIdentity'], list) or not record['parentIdentity'] or
            len(record['parentIdentity']) > 256):
        raise ValueError('日志结构无效')
    return record


def completed_removals(data_dir):
    """只返回同卡同父目录下明确 ENOENT 的原游戏；断电不触发重删。"""
    folder = Path(data_dir) / 'game-delete'
    removed = []
    try:
        _directory_identity(folder)
        # 目录条目和日志内容均设置上限，异常输入不会耗尽启动内存。
        with os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_RECORDS:
                    break
                if not entry.name.endswith('.json'):
                    continue
                try:
                    record = _read(Path(entry.path))
                    rom = Path(record['rom'])
                    if _directory_identity(rom.parent) != record['parentIdentity']:
                        continue
                    try:
                        rom.lstat()
                    except OSError as exc:
                        if exc.errno != errno.ENOENT:
                            continue
                        # 再核对父目录，避免 ENOENT 实际来自拔卡或目录被替换。
                        if _directory_identity(rom.parent) == record['parentIdentity']:
                            removed.append(record)
                except (OSError, ValueError, TypeError, KeyError, RecursionError):
                    continue
    except (OSError, ValueError):
        pass
    return removed


def reconcile_catalog(catalog, data_dir):
    """过滤已确认缺失的精确 ID 与路径组合，不永久屏蔽重新拷回的游戏。"""
    removed = {(r['gameId'], r['rom']) for r in completed_removals(data_dir)}
    if not removed:
        # 没有删除记录时目录本身就是要用的结果，避免每次启动深拷贝数万条游戏。
        return catalog
    result = copy.deepcopy(catalog)
    games = result.get('games', [])
    dropped = {g['id'] for g in games if (g.get('id'), g.get('rom') or g.get('path')) in removed}
    result['games'] = [g for g in games if g.get('id') not in dropped]
    for key in ('featured_ids', 'featuredIds', 'recentIds'):
        if isinstance(result.get(key), list):
            result[key] = [value for value in result[key] if value not in dropped]
    return result
