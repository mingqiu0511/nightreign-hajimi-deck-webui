"""Steam friend parties use the mod's own Steam session, independent of public rooms."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tomllib

import deck
import deck_update

NRSC_SHA='a7416a7f27c46fc06141341b72cac781f3a4f45261099c25671c30b08d50c46a'


def require_steam():
    try:
        pid=(Path.home()/'.steam/steam.pid').read_text().strip()
        if pid.isdecimal() and (Path('/proc')/pid/'comm').read_text().strip()=='steam':
            return
    except OSError:
        pass
    raise RuntimeError('未检测到 Steam 客户端，请先启动并登录 Steam')


def check(choice):
    require_steam()
    missing=deck.readiness()
    if missing:raise RuntimeError(missing[0])
    if not (deck.VIEW/'linux64/steamclient.so').is_file():
        raise RuntimeError('Steam 客户端映射缺失')
    game=deck.STEAM/'common/ELDEN RING NIGHTREIGN/Game'
    if not (game/'steam_api64.dll').is_file():
        raise RuntimeError('缺少游戏 Steam 组件')
    profile=deck.selected_file(choice).read_text()
    if profile!=deck.variant(deck.make_profile(),choice):
        raise RuntimeError('插件方案与掌机配置不一致')
    dll=deck.DATA/'Runtime/Native/SeamlessCoop/nrsc.dll'
    native=tomllib.loads(profile)['natives']
    if (not native or native[0]['path']!=str(dll) or not native[0].get('load_early')
            or dll.is_symlink() or hashlib.sha256(dll.read_bytes()).hexdigest()!=NRSC_SHA):
        raise RuntimeError('无缝组件版本或加载顺序不匹配')
    build=re.search(r'"buildid"\s+"(\d+)"',(deck.STEAM/'appmanifest_2622380.acf').read_text())
    if not build:raise RuntimeError('游戏版本无法识别')
    return f'本机检查通过  ·  游戏 {build[1]}  ·  基米 {deck_update.current()}  ·  无缝 {NRSC_SHA[:8]}  ·  {choice}'


def environment(env):
    # A Steam party must never inherit an EasyTier session from another launcher.
    return {k:v for k,v in env.items() if not k.startswith('ELDENNR_LAN_')}


def open_friends():
    require_steam()
    subprocess.Popen(['/usr/bin/steam','steam://open/friends'],env=dict(os.environ,DISPLAY=':0'),
                     stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def loaded(native):
    """Only report observed modules for a game using this installation."""
    for proc in Path('/proc').glob('[0-9]*'):
        try:
            if (proc/'comm').read_text().strip()!='nightreign.exe':continue
            if not (proc/'root'/native.relative_to('/')).samefile(native):continue
            with (proc/'maps').open(errors='replace') as maps:
                modules={line.rsplit('/',1)[-1].strip().lower() for line in maps if '/' in line}
            return 'nrsc.dll' in modules and 'steamclient.so' in modules
        except OSError:
            continue
    return False
