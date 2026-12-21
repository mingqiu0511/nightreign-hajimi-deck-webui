"""Optional, bounded V24 startup telemetry. Never persist arbitrary subprocess text."""
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import subprocess
import threading
import time
import uuid


UNIT = re.compile(r'hajimi-perf-[0-9a-f]{32}\.scope')
MARKERS = (
    'fsync: up and running', 'ntsync: up and running', 'esync: up and running',
    'Proton: Error while copying', 'Proton: Error: unable to use parent',
    'Loaded lsfg-vk layer', 'identified via Steam App ID', 'identified via wine executable',
    'Performance mode: true', 'Performance mode: false', 'Hooked new Vulkan instance',
    'Host successfully attached', 'Deferred me3 attach', 'assets:wwise:', 'device_manager:',
    'Deck CPU scope unavailable', 'Deck CPU game not found', 'Deck warmup skipped',
    'Unhandled exception', 'Unhandled page fault', 'Segmentation fault', 'Aborted',
    'out of memory', 'stack overflow', 'err:module:', 'err:seh:', 'panicked at',
)
CPU = re.compile(r'Deck (?:CPU startup \d+ \d+ [\d.]+|warmup small_pages=(?:True|False) batches=\d+)')
WINE_IDS = re.compile(r'^(?:\d+\.\d+:)?((?:[0-9a-fA-F]{4,8}:){1,2})(?:trace|warn|err|fixme):')
ADDRESS = re.compile(r'(?i)\b(code|flags|addr|ip|rip|rsp|rbp|pc|frame|handler|at|in|address)'
                     r'[= :]+((?:0x)?[0-9a-f]{1,16})\b')
FRAME = re.compile(r'^\s*(?:=>)?\s*\d+\s+(0x[\da-fA-F]{4,16})\b')
MODULE = re.compile(r'(?i)\b(nightreign\.exe|(?:me3_mod_host|ChanceSetter|RevenantFix|'
                    r'nrsc|nrallinone|unlock_wwise_states_nr|kernelbase|ntdll|winevulkan|'
                    r'dxgi|d3d12|LilyHook|NightreignHksGcBudget|NightreignHksMethodEdgeFix|'
                    r'Nightreign(?:CrashWitness|DamageMeter|RoguelikeCore|GameplayFixes|IndependentAffinity|'
                    r'TerrainFavor|RelicLoadoutCapacity|RelicWeaponTypeFilter|WylderGrapple|DeathBox|EmoteWheel)|'
                    r'RestoredLegendaryStones|NR-PoseRetarget|(?:drop|wardrobe|abyss|wheel)_delay|'
                    r'custom_drop_fxrs|EldenNR-Abyss|WardrobePanel)\.dll)\b')


def event(line):
    # Wine lines may contain paths, arguments and arbitrary exception strings.
    line = re.split(r'(?i)\b(?:authorization|bearer|password|token|secret|cookie|api[_-]?key)\b', line, 1)[0]
    frame = FRAME.match(line)
    if frame:
        return 'frame ' + frame[1]
    if ':seh:' in line or ':loaddll:' in line or 'Unhandled ' in line:
        tag = next((s for s in ('dispatch_exception', 'raise_exception', 'unwind',
                    'loaddll', 'Unhandled', 'handler', 'seh') if s in line), 'seh')
        mod, ids = MODULE.search(line), WINE_IDS.match(line)
        fields = [f'{key}={value}' for key, value in ADDRESS.findall(line)[:8]]
        return ' '.join([*([ids[1]] if ids else []), tag, *([mod[0]] if mod else []), *fields])
    if line.startswith('Deck ') and CPU.fullmatch(line):
        return line
    return next((s for s in MARKERS if s in line), None)


def logger(root):
    directory = root/'launch-logs'
    directory.mkdir(mode=0o700 if os.name == 'posix' else 0o777, exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():
        raise OSError('invalid launch log directory')
    if os.name == 'posix' and (directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077):
        raise OSError('launch log directory must be private')
    target = directory/'startup.log'
    for path in (target, *(directory/f'startup.log.{n}' for n in range(1, 5))):
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise OSError('invalid launch log')
    handler = RotatingFileHandler(target, maxBytes=2*1024*1024, backupCount=4, encoding='utf8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    return handler


def spawn(popen, cmd, root, env):
    # cmd is the actual outer command, before the optional LAN adapter adds bwrap.
    unit = None
    if cmd[0] == '/usr/bin/systemd-run':
        unit = next((x[7:] for x in cmd if isinstance(x, str) and x.startswith('--unit=')
                     and UNIT.fullmatch(x[7:])), None)
    if env.get('HAJIMI_NO_LSFG') == '1':
        key = 'VK_LOADER_LAYERS_DISABLE'
        env[key] = ','.join(filter(None, (env.get(key), '*lsfg*', '*LSFG*')))
    seh = env.get('HAJIMI_SEH') == '1'
    handler = None
    if seh or env.get('HAJIMI_DIAG') == '1':
        handler = logger(root)
        if seh:
            # Keep Wine on the captured pipe. Native PROTON_LOG redirects it to a raw file.
            env.pop('PROTON_LOG', None)
            env['WINEDEBUG'] = '-all,+timestamp,+pid,+tid,+seh,+loaddll'
    streams = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT) if handler else {}
    try:
        proc = popen(cmd, cwd=root, env=env, **streams)
    except Exception:
        if handler:
            handler.close()
        raise
    proc.hajimi_scope = unit
    if handler:
        log = logging.Logger('launch')
        log.addHandler(handler)
        run = uuid.uuid4().hex[:12]
        start = time.monotonic()
        def record(msg):
            log.info('%s +%.3f %s', run, time.monotonic()-start, msg)
        proc.hajimi_note_stop = lambda cancelled: record('stop_requested=' + ('user' if cancelled else 'watchdog'))
        record(f'pid={proc.pid} scope={unit} seh={seh} no_lsfg={env.get("HAJIMI_NO_LSFG") == "1"} '
               f'no_ntsync={env.get("PROTON_NO_NTSYNC") == "1"} serial='
               + {'0':'off', '1':'on'}.get(env.get('HAJIMI_SERIAL_START'), 'auto'))

        def drain():
            with proc.stdout as pipe:
                for raw in iter(lambda: pipe.readline(8192), b''):
                    msg = event(raw.decode('utf8', 'replace').rstrip())
                    if msg:
                        record(msg)

        def collect():
            reader = threading.Thread(target=drain, daemon=True)
            reader.start()
            code = proc.wait()
            # A descendant can keep the pipe open past wrapper exit. Never block a retry.
            record(f'wrapper_exit={code}')
            reader.join()
            log.removeHandler(handler)
            handler.close()

        proc.hajimi_collector = threading.Thread(target=collect, daemon=True)
        proc.hajimi_collector.start()
    return proc
