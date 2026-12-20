"""Rebuild Deck trials. Test launches always use private Proton and plugin copies."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib

import cloud
import deck
import relic_profile
import saves

WARDROBE = 'WardrobePanel.dll'
BOX = 'NightreignDeathBox.dll'
WHEEL = 'NightreignEmoteWheel.dll'
TRIALS = {'V16': {WHEEL}, 'V16D': {BOX}, 'V17': {WHEEL, BOX},
          'V17W': {WARDROBE, BOX}, 'V18': {WARDROBE, BOX, WHEEL}}
PIN = 'a4045c31806ac49287aa81b1311e699e81ac403fa8395a4984a703491bcebcfe'
EXTRA20 = {
    'DamageStats/NightreignCrashWitness.dll': 'ceaeed92b3e8242c6f4afed7c21f4273620ecb52a87ca1178f97e6b7fac6805a',
    'SponsorPose/NR-PoseRetarget.dll': '381bb8391d3832574cf329a75cf9f42700db01073704b0f1b772e0129df4090b',
}
TRIALS['V20'] = TRIALS['V18'] | {Path(p).name for p in EXTRA20}


def compose(key):
    base = relic_profile.make()
    if base != relic_profile.PROFILE.read_text():
        raise RuntimeError('V15 基准已变化')
    expected = tomllib.loads(base)
    extra = TRIALS[key]
    name = lambda item: Path(item['path']).name
    keep = {name(item) for item in expected['natives']} | extra
    head, *parts = deck.make_profile().split('[[natives]]')
    text = '[[natives]]'.join([head] + [p for p in parts if name(tomllib.loads(p)) in keep])
    cfg = tomllib.loads(text)
    added = [n for n in cfg['natives'] if name(n) in extra]
    cfg['natives'] = [n for n in cfg['natives'] if name(n) not in extra]
    if cfg != expected or {name(n) for n in added} != extra or len(added) != len(extra):
        raise RuntimeError('插件组合不符')
    if key == 'V17W' and hashlib.sha256(text.encode()).hexdigest() != PIN:
        raise RuntimeError('V17W 与掌机实测配置不同')
    return text


def install_helper(path, dll):
    if not os.path.lexists(path):
        with path.open('xb') as stream:
            stream.write(dll)
    if path.is_symlink() or not path.is_file() or path.read_bytes()!=dll:
        raise RuntimeError('兼容组件不匹配 '+path.name)


def install_wheel(root):
    folder = root/'native/EmoteWheel'
    fonts = root/'prefix/pfx/drive_c/windows/Fonts'
    for directory in (folder, fonts):
        if not directory.resolve().is_relative_to(root.resolve()):
            raise RuntimeError('测试路径未隔离')
    dll = (deck.ROOT/'wheel_delay.dll').read_bytes()
    if hashlib.sha256(dll).hexdigest() != '8fae80d14801d9052561785dfa319395ce32dff76539a7334c8632356229fd29':
        raise RuntimeError('轮盘延迟组件版本不符')
    if hashlib.sha256((folder/WHEEL).read_bytes()).hexdigest() != '1070cc1a94263227a17ee9c3bafddee7cbe2214f3d257db0f82506862e1db40d':
        raise RuntimeError('表情轮盘版本不符')
    install_helper(folder/'wheel_delay.dll', dll)
    for name in ('msyh','msyhbd'):
        dest = fonts/(name+'.ttc')
        src = fonts/(name+'.ttf')
        if not dest.is_file() and src.is_file():
            dest.symlink_to(src.name)


def install_wardrobe(root):
    folder = root/'native/WardrobePanel'
    if not folder.resolve().is_relative_to(root.resolve()):
        raise RuntimeError('衣柜目录未隔离')
    dll = (deck.ROOT/'wardrobe_delay.dll').read_bytes()
    if hashlib.sha256(dll).hexdigest() != 'ab2e00b291ca6c767e49c729f88560b4933aef22aae2a0dad2d6894a3ae8b252':
        raise RuntimeError('衣柜延迟组件版本不符')
    if hashlib.sha256((folder/WARDROBE).read_bytes()).hexdigest() != 'c7a0959ca31e34290dc54cf59cbb8e908a34f9a4d47bae6bf992c34d56244990':
        raise RuntimeError('衣柜版本不符')
    install_helper(folder/'wardrobe_delay.dll', dll)


def prepare(wheel=False, combined=False, extended=False):
    if saves.running():
        raise RuntimeError('请先退出游戏')
    if sum((wheel,combined,extended)) > 1:
        raise ValueError('一次只测试一个组合')
    combined = combined or extended
    if combined:
        key = 'X20' if extended else 'X18'
        content = compose('V20' if extended else 'V18').replace(WHEEL,'wheel_delay.dll').replace(WARDROBE,'wardrobe_delay.dll')
    else:
        key = 'W16F' if wheel else 'V17W'
        content = compose('V16').replace(WHEEL,'wheel_delay.dll') if wheel else compose(key)
    prefix = deck.STEAM.resolve() / 'compatdata/2622380'
    native = deck.DATA / 'Runtime/Native'
    root = Path(tempfile.mkdtemp(prefix=key.lower()+'-', dir=deck.ROOT/'snapshots'))
    if not root.resolve().is_relative_to(deck.ROOT.resolve()):
        raise RuntimeError('备份目录异常')
    profile = root / (key+'.me3')
    profile.write_text(content)
    wrap = ['bwrap', '--dev-bind', '/', '/']
    for src, dst in [(prefix, root/'prefix'), (native, root/'native')]:
        subprocess.run(['cp', '-a', '--reflink=auto', src, dst], check=True)
        wrap.extend(['--bind', dst, src])
    if wheel or combined:
        install_wheel(root)
    if combined:
        install_wardrobe(root)
    if extended:
        for rel, expected in EXTRA20.items():
            path = root/'native'/rel
            if not path.resolve().is_relative_to(root.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
                raise RuntimeError('新增插件校验失败 '+path.name)
    wrap.extend(['--chdir', deck.ROOT, '--'])
    folder = saves.account()
    paths = [folder/saves.ORIGINAL, folder/(saves.MOD+'.bak'), *cloud.targets(folder).values()]
    for path in paths:
        copy = root/'prefix'/path.resolve().relative_to(prefix)
        mounted = subprocess.check_output(wrap+['stat', '-Lc', '%d:%i', path], text=True).strip()
        if (copy.samefile(path) or copy.read_bytes()!=path.read_bytes() or
                mounted != f'{copy.stat().st_dev}:{copy.stat().st_ino}'):
            raise RuntimeError('隔离存档核对失败')
    if saves.running() or profile.read_text()!=content:
        raise RuntimeError('测试环境变化，已停止')
    return ['kde-inhibit', '--power', '--screenSaver', *wrap, *deck.play_command('V15')[:-1], profile]


if __name__ == '__main__':
    os.umask(0o077)
    if sys.argv[1:] in (['--isolated'], ['--wheel-isolated'], ['--combined-isolated'], ['--x20-isolated']):
        command = prepare(wheel=sys.argv[1]=='--wheel-isolated', combined=sys.argv[1]=='--combined-isolated',
                          extended=sys.argv[1]=='--x20-isolated')
        os.execvpe(command[0], command, dict(os.environ, ELDENNR_UI_LANGUAGE='zh'))
    elif len(sys.argv) == 1:
        for key in TRIALS:
            print(key, len(tomllib.loads(compose(key))['natives']))
    else:
        sys.exit('不带参数仅校验，--isolated 测 V17W，--wheel-isolated 测 W16F，--combined-isolated 测 X18，--x20-isolated 测 X20')
