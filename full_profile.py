"""Validate Deck-specific compatibility helpers without modifying Proton."""
from pathlib import Path
import os
import deck
import full_trials as trial
import plugin_trials

HELPERS = {
    **trial.DELAY,
    plugin_trials.WHEEL: ('wheel_delay.dll','8fae80d14801d9052561785dfa319395ce32dff76539a7334c8632356229fd29'),
    plugin_trials.WARDROBE: ('wardrobe_delay.dll','ab2e00b291ca6c767e49c729f88560b4933aef22aae2a0dad2d6894a3ae8b252'),
}
FONTS = deck.STEAM.resolve()/'compatdata/2622380/pfx/drive_c/windows/Fonts'
PRIVATE = deck.ROOT/'fonts-v24'


def font_map(source, target, install=False):
    if source.is_symlink() or target.is_symlink():
        raise RuntimeError('字体目录异常')
    links = {p.name:p.resolve(strict=True) for p in source.iterdir() if p.is_file()}
    for name in ('msyh','msyhbd'):
        if name+'.ttc' not in links:
            if name+'.ttf' not in links:
                raise RuntimeError('缺少 Proton 中文字体')
            links[name+'.ttc'] = links[name+'.ttf']
    if install:
        target.mkdir(mode=0o700,exist_ok=True)
        for name,path in links.items():
            if not os.path.lexists(target/name):
                (target/name).symlink_to(path)
    if (not target.is_dir() or {p.name for p in target.iterdir()}!=links.keys() or
        any(not (target/n).is_symlink() or (target/n).resolve()!=p for n,p in links.items())):
        raise RuntimeError('Proton 字体发生变化，请重建 V24 字体映射')


def make(install=False):
    full = deck.make_profile()
    result = trial.compose(full,plugin_trials.compose('V20'),24)
    native = deck.DATA/'Runtime/Native'
    files = trial.verify(deck.DATA, full, native)
    for name,(proxy,pin) in HELPERS.items():
        dest = files[name].with_name(proxy)
        if install and not os.path.lexists(dest):
            src = deck.ROOT/proxy
            if src.is_symlink() or trial.digest(src)!=pin:
                raise RuntimeError('安装源不符 '+proxy)
            with dest.open('xb') as f:
                f.write(src.read_bytes())
        if dest.is_symlink() or not dest.is_file() or trial.digest(dest)!=pin:
            raise RuntimeError('兼容组件不符 '+proxy)
    font_map(FONTS, PRIVATE, install)
    return result


def wrap(cmd, *, native_pad=False):
    import deck_gamescope
    mounts = deck_gamescope.steam_pad_mounts() if native_pad else []
    return ['/usr/bin/bwrap','--dev-bind','/','/','--bind',PRIVATE,FONTS,*mounts,'--',*cmd]


if __name__=='__main__':
    import saves,sys
    os.umask(0o077)
    install = sys.argv[1:]==['--prepare']
    if install and saves.running():
        sys.exit('游戏运行中')
    text = make(install)
    path = deck.selected_file('V24')
    if install and not os.path.lexists(path):
        with path.open('x') as f:
            f.write(text)
    if path.is_symlink() or path.read_text()!=text:
        sys.exit('V24 配置不匹配')
    print('V24 OK')
