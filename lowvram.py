"""Use the bundled 2.8.1 texture service in a private Wine prefix."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import deck
import deck_update
import saves

BASE = deck.ROOT / 'lowvram'
WORK = BASE / 'work'
MODE = BASE / 'mode'
TARGET = deck.ROOT / deck_update.PACKAGE / 'mod'
DEFAULT = '8209012603de5718a2a7252bf6ae709b656e2e2b0f76685a6f4a592d5eeee0f5'


def enabled():
    return MODE.is_file() and not MODE.is_symlink() and MODE.read_bytes() == b'on'


def locations():
    slot = deck_update.active()
    source = TARGET if slot is None else slot / 'payload/mod'
    version = hashlib.sha256(deck_update.release().read_bytes()).hexdigest()
    folder = 'Cache' if slot is None and version == DEFAULT else 'Cache-' + version
    cache = WORK / 'prefix/drive_c' / folder / 'LowVram'
    return source, cache


def atomic(path, data):
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError('低显存配置路径异常')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def inventory(source, cache):
    files = cache / 'files'
    index = cache / 'index-v1.json'
    if files.is_symlink() or cache.is_symlink() or index.is_symlink():
        raise RuntimeError('低显存目录异常')
    entries = json.loads(index.read_bytes())['entries']
    digest = hashlib.sha256(index.read_bytes())
    count = total = original = 0
    for path in sorted(files.rglob('*')):
        if path.is_symlink():
            raise RuntimeError('低显存目录含链接')
        if path.is_dir():
            continue
        name = path.relative_to(files).as_posix()
        item = entries.get(name)
        base = source / name
        if (not item or not path.is_file() or not base.is_file() or base.is_symlink()
                or not name.endswith('.dcx')):
            raise RuntimeError('低显存贴图清单异常')
        src, dst = base.stat(), path.stat()
        if (src.st_size != item['length'] or dst.st_size != item['output'] or not dst.st_size
                or src.st_mtime_ns // 100 + 621355968000000000 != item['writeTicks']):
            raise RuntimeError('低显存贴图已变化，请关闭后重新生成')
        digest.update(f'{name}:{src.st_ctime_ns}:{dst.st_ctime_ns}'.encode())
        count += 1
        total += dst.st_size
        original += src.st_size
    if not count or count != sum(v['output'] > 0 for v in entries.values()):
        raise RuntimeError('低显存贴图不完整')
    return dict(count=count, total=total, original=original, stamp=digest.hexdigest())


def generate(source, cache, report):
    game = deck.STEAM / 'common/ELDEN RING NIGHTREIGN/Game'
    wine = deck.STEAM / 'common/Proton 11.0/files/bin/wine'
    if not (game / 'oo2core_9_win64.dll').is_file():
        raise RuntimeError('游戏目录缺少贴图压缩库')
    if shutil.disk_usage(WORK).free < 12 * 1024**3:
        raise RuntimeError('首次生成请预留 12 GiB 空间')
    env = dict(PATH='/usr/bin:/bin', HOME=str(WORK), WINEPREFIX=str(WORK/'prefix'),
               WINEDEBUG='-all', WINEDLLOVERRIDES='mshtml=', DOTNET_PROCESSOR_COUNT='3',
               DOTNET_SYSTEM_GLOBALIZATION_INVARIANT='1', DOTNET_CLI_TELEMETRY_OPTOUT='1')
    cmd = ['/usr/bin/bwrap', '--die-with-parent', '--unshare-net', '--ro-bind', '/', '/',
           '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--bind', WORK, WORK,
           '--chdir', WORK, '--', wine, BASE/'runtime/dotnet.exe', BASE/'tool/TexturePrep.dll',
           'C:\\' + cache.parent.name, source, game]
    result = None
    with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            progress = re.search(rb'(\d+)/(\d+)\s*$', line)
            if progress:
                report('正在生成低显存贴图  ' + progress[0].strip().decode())
            if line.startswith(b'{"MountRoot"'):
                result = json.loads(line)
        if proc.wait() or not result or result['Failed'] or not result['MountRoot']:
            raise RuntimeError('低显存生成未完成，保留已有缓存，未开启')
    return result


def configure(on, report=lambda msg: None):
    if BASE.is_symlink() or WORK.is_symlink() or (WORK/'prefix').is_symlink():
        raise RuntimeError('低显存工作目录异常')
    WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE/'prepare.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if saves.running():
            raise RuntimeError('请先退出游戏')
        if not on:
            atomic(MODE, b'off')
            return '低显存模式已关闭，缓存保留'
        source, cache = locations()
        report('正在检查低显存贴图，首次生成需要数分钟')
        result = generate(source, cache, report)
        data = inventory(source, cache)
        if result['Files'] != data['count'] or saves.running() or (source, cache) != locations():
            raise RuntimeError('贴图或版本发生变化，未启用')
        atomic(cache/'deck-ready.json', json.dumps(data).encode())
        atomic(MODE, b'on')
        return f"低显存模式已开启  ·  {data['count']} 个资源文件"


def wrap(cmd):
    if not enabled():
        return cmd
    source, cache = locations()
    try:
        expected = json.loads((cache/'deck-ready.json').read_bytes())
        if inventory(source, cache) != expected:
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError('请关闭低显存模式后重新开启，以匹配当前整合包') from exc
    if (len(cmd) >= 8 and cmd[:5] == ['/usr/bin/bwrap', '--dev-bind', '/', '/', '--overlay-src']
            and cmd[5] == TARGET and '--ro-overlay' in cmd):
        return [*cmd[:5], source, '--overlay-src', cache/'files', *cmd[6:]]
    return ['/usr/bin/bwrap', '--dev-bind', '/', '/', '--overlay-src', source,
            '--overlay-src', cache/'files', '--ro-overlay', TARGET, '--', *cmd]
