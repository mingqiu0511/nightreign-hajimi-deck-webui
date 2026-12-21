"""Private graphics settings for the Deck game process. Never edit the Steam XML."""
from pathlib import Path
import hashlib
import ctypes
import errno
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET


def tuned_xml(data):
    # The game writes UTF-16LE, sometimes without a BOM.
    if len(data) > 65536 or not data.startswith((b'<\x00', b'\xff\xfe')):
        raise ValueError('画质配置编码不匹配')
    text = data.decode('utf-16-le')
    cfg = ET.fromstring(text)
    if cfg.tag != 'config':
        raise ValueError('画质配置格式不匹配')
    values = {'Auto-detectBestRenderingSettings': 'OFF', 'QualitySetting': 'LOW'}
    for name in ('TextureQuality', 'Antialiasing', 'SSAO', 'DepthOfField', 'MotionBlur',
                 'ShadowQuality', 'LightingQuality', 'EffectsQuality', 'ReflectionQuality',
                 'WaterSurfaceQuality', 'ShadeQuality', 'VolumetricEffectQuality',
                 'GIDataQuality', 'GrassQuality'):
        values[name] = 'LOW'
    values.update(SSAO='OFF', MotionBlur='OFF', DepthOfField='OFF')
    for name, value in values.items():
        if len(cfg.findall(name)) != 1:
            raise ValueError('画质配置缺项或重复')
        if cfg.findtext(name) == 'OFF':
            continue
        text, count = re.subn(f'<{name}>[^<]*</{name}>', f'<{name}>{value}</{name}>', text)
        if count != 1:
            raise ValueError('无法识别画质配置')
    return text.encode('utf-16-le')


def graphics_command(cmd, source, root):
    source = Path(source)
    private = Path(root)/'graphics'
    if source.is_symlink() or private.is_symlink() or not source.is_file():
        raise RuntimeError('掌机画质配置路径异常')
    tool = shutil.which('bwrap', path='/usr/bin')
    if not tool:
        raise RuntimeError('缺少独立画质配置所需的 bwrap')
    output = tuned_xml(source.read_bytes())
    private.mkdir(mode=0o700, exist_ok=True)
    target = private/(hashlib.sha256(output).hexdigest() + '.xml')
    if not target.exists():
        with target.open('xb') as stream:
            stream.write(output)
    if target.is_symlink() or target.samefile(source) or target.read_bytes() != output:
        raise RuntimeError('独立画质配置已变化')
    return [tool, '--dev-bind', '/', '/', '--ro-bind', target, source.resolve(), '--', *cmd]


def command(cmd, source, root):
    if os.environ.get('HAJIMI_PERFORMANCE') == '0' or (Path(root)/'performance.off').is_file():
        return cmd
    try:
        scoped = graphics_command(cmd, source, root)
    except (ValueError, OSError, RuntimeError, ET.ParseError) as exc:
        raise RuntimeError('画质副本准备失败，可用 performance.off 恢复原设置') from exc
    unit = 'hajimi-perf-' + uuid.uuid4().hex + '.scope'
    return ['/usr/bin/systemd-run', '--user', '--quiet', '--scope', '--unit='+unit,
            sys.executable, Path(__file__).resolve(), unit, *scoped]


def read_mib(path, key):
    for line in path.read_text().splitlines():
        if line.startswith(key+':'):
            return int(line.split()[1]) // 1024
    return 0


def scope_for(unit):
    try:
        path = Path('/proc/self/cgroup').read_text().strip()
    except OSError:
        return None
    if (not re.fullmatch(r'hajimi-perf-[a-f0-9]{32}\.scope', unit)
            or not path.startswith('0::/') or not path.endswith('/'+unit)):
        return None
    return Path('/sys/fs/cgroup')/path[4:]


def find_game(group):
    for pid in (group/'cgroup.procs').read_text().split():
        proc = Path('/proc')/pid
        try:
            if (proc/'comm').read_text().strip().lower() == 'nightreign.exe':
                return proc
        except OSError:
            continue
    return None


def can_reclaim(rss, swap, available, free_swap):
    return rss >= 3700 and swap < 2450 and available < 5100 and free_swap >= 3400


def warmup(child, unit, group):
    # Bound to this launch only. No changes to swap, global THP, or other applications.
    if group is None or not os.access(group/'memory.reclaim',os.W_OK):
        return 0
    deadline = time.monotonic()+105
    calls = 0
    proc = None
    while child.poll() is None and time.monotonic() < deadline:
        if proc is None:
            proc = find_game(group)
        if proc is None:
            time.sleep(0.5)
            continue
        status = proc/'status'
        rss = read_mib(status,'VmRSS')
        if calls == 0 and rss < 6900:
            time.sleep(0.4)
            continue
        mem = Path('/proc/meminfo')
        if not can_reclaim(rss, read_mib(status,'VmSwap'), read_mib(mem,'MemAvailable'),
                           read_mib(mem,'SwapFree')):
            break
        if not (proc/'cgroup').read_text().strip().endswith('/'+unit):
            break
        try:
            (group/'memory.reclaim').write_text('64M swappiness=200')
        except OSError as exc:
            if exc.errno != errno.EAGAIN:
                break
        calls += 1
        if calls >= 64:
            break
        time.sleep(0.075)
    return calls


def startup_cpus(args, group):
    game_mode = (os.environ.get('XDG_CURRENT_DESKTOP') == 'gamescope'
                 and os.environ.get('SteamGamepadUI') == '1')
    if (group is None or not args or Path(args[-1]).name not in ('V22.me3', 'V24.me3')
            or os.environ.get('HAJIMI_SERIAL_START', '1' if game_mode else '0') != '1'
            or Path(__file__).with_name('startup-cpu.off').exists()
            or not (group/'cgroup.threads').is_file()):
        return None
    try:
        allowed = os.sched_getaffinity(0)
    except OSError:
        return None
    return allowed if len(allowed) > 1 else None


def game_cpus(proc, unit, old, new, *, preserve=None):
    changed = 0
    try:
        for task in (proc/'task').iterdir():
            try:
                tid = int(task.name)
                if preserve is not None and tid in preserve:
                    continue
                if (os.sched_getaffinity(tid) == old
                        and (task/'cgroup').read_text().strip().endswith('/'+unit)):
                    os.sched_setaffinity(tid, new)
                    changed += 1
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return changed


def start_child(args, unit, group):
    allowed = startup_cpus(args, group)
    child = subprocess.Popen(args)
    if not allowed:
        return child
    # Leave Wine's CPU topology intact. Only constrain the game.
    deadline = time.monotonic()+30
    proc = None
    while child.poll() is None and time.monotonic() < deadline:
        try:
            proc = find_game(group)
        except OSError:
            # The child already exists. Keep its wait/exit status even if the scope disappears.
            print('Deck CPU scope unavailable', flush=True)
            return child
        if proc:
            break
        time.sleep(.04)
    if not proc:
        print('Deck CPU game not found', flush=True)
        return child
    start = time.monotonic()
    limited = {min(allowed)}
    # Do not widen threads already pinned before our first change. Newly born
    # threads can inherit the temporary mask and still need restoring.
    preserve = set()
    try:
        for task in (proc/'task').iterdir():
            try:
                tid = int(task.name)
                if os.sched_getaffinity(tid) == limited:
                    preserve.add(tid)
            except (OSError, ValueError):
                continue
    except OSError:
        return child
    count = 0
    try:
        while child.poll() is None and time.monotonic()-start < 14:
            count += game_cpus(proc, unit, allowed, limited, preserve=preserve)
            if time.monotonic()-start > 2 and subprocess.run(
                    ['/usr/bin/xdotool','search','--all','--onlyvisible','--pid',proc.name,
                     '--class','^steam_app_2622380$'], stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,timeout=.6).returncode == 0:
                break
            time.sleep(.04)
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        restored = 0
        for _ in range(3):
            restored += game_cpus(proc, unit, limited, allowed, preserve=preserve)
            time.sleep(.08)
        print('Deck CPU startup', count, restored, round(time.monotonic()-start,1), flush=True)
    return child


def launch(unit, args):
    group = scope_for(unit)
    # PR_SET_THP_DISABLE is inherited by this process's children only.
    thp_off = (os.environ.get('HAJIMI_DISABLE_THP', '1') == '1'
               and ctypes.CDLL(None).prctl(41,1,0,0,0) == 0)
    child = start_child(args, unit, group)
    try:
        count = warmup(child,unit,group)
        print('Deck warmup', 'small_pages='+str(thp_off), 'batches='+str(count),flush=True)
    except (OSError,ValueError):
        print('Deck warmup skipped',flush=True)
    return child.wait()


if __name__=='__main__':
    sys.exit(launch(sys.argv[1], sys.argv[2:]))
