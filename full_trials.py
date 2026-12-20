"""Deck full-release trials. Always use a verified copy of the game prefix."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

MANIFEST = 'fa31c9c429c2bddfe7ee744afbd7ddb0294ce00984d4b45e8928899e853adebf'
EXTRA = ('RevenantFix.dll', 'LilyHook.dll', 'unlock_wwise_states_nr.dll', 'custom_drop_fxrs.dll')
DELAY = {
    'EldenNR-Abyss.dll': ('abyss_delay.dll', '8598e121e0258a26dcbd91058c085bca2145783bb4901731b93f48f15a1e6295'),
    'custom_drop_fxrs.dll': ('drop_delay.dll', 'de336f7df061f130f8cd1313cb2347c68f7c06238471a3dfacd04f2f46a19280'),
}
PANELS = {'NightreignEmoteWheel.dll':'wheel_delay.dll', 'WardrobePanel.dll':'wardrobe_delay.dll'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(data, full, native):
    manifest = data/'Release/official-files.json'
    if digest(manifest) != MANIFEST:
        raise RuntimeError('发行包版本不符')
    hashes = {x['path']:x['sha256'] for x in json.loads(manifest.read_text('utf-8-sig'))['files']}
    files = {}
    for item in tomllib.loads(full)['natives']:
        rel = Path(item['path']).relative_to(data)
        base = native if rel.parts[:2] == ('Runtime','Native') else data
        path = base.joinpath(*rel.parts[2:]) if base == native else data/rel
        if (not path.resolve().is_relative_to(base.resolve()) or path.is_symlink()
                or digest(path) != hashes.get('Data/'+rel.as_posix())):
            raise RuntimeError('插件原件不符 '+path.name)
        files[path.name] = path
    if len(files) != 24:
        raise RuntimeError('插件数量异常')
    return files


def compose(full, base, count):
    if count not in range(20,25):
        raise ValueError('仅允许 20 至 24')
    header, *parts = full.split('[[natives]]')
    items = [(Path(tomllib.loads(p)['path']).name,p) for p in parts]
    def subset(omit):
        return '[[natives]]'.join([header]+[p for n,p in items if n not in omit])
    if subset(EXTRA) != base or len(set(n for n,p in items)) != 24 or len(items)!=24:
        raise RuntimeError('X20 基准不符')
    result = subset(EXTRA[count-20:])
    if len(tomllib.loads(result)['natives']) != count:
        raise RuntimeError('插件数量不符')
    for original, proxy in {**PANELS, **{k:v[0] for k,v in DELAY.items()}}.items():
        result = result.replace('/'+original+'"','/'+proxy+'"')
    return result


def start(count):
    import deck
    import plugin_trials as trials
    import saves
    import cloud
    import deck_performance
    os.umask(0o077)
    full = deck.make_profile()
    content = compose(full, trials.compose('V20'), count)
    cmd = trials.prepare(extended=True)
    root = cmd[-1].parent
    files = verify(deck.DATA, full, root/'native')
    for original, (proxy, pin) in DELAY.items():
        if proxy not in content:
            continue
        src = deck.ROOT/proxy
        dest = files[original].with_name(proxy)
        if not dest.parent.resolve().is_relative_to(root/'native') or digest(src) != pin:
            raise RuntimeError('兼容组件错误')
        trials.install_helper(dest, src.read_bytes())
        if digest(dest) != pin:
            raise RuntimeError('兼容组件写入失败')
    profile = root/f'full{count}.me3'
    with profile.open('x') as stream:
        stream.write(content)
    cmd[-1] = profile
    a = saves.account()
    refs = [a/saves.ORIGINAL, a/(saves.MOD+'.bak'), *cloud.targets(a).values()]
    (root/'before.json').write_text(json.dumps([digest(f) for f in refs]))
    if saves.running() or profile.read_text()!=content:
        raise RuntimeError('游戏或配置状态已变化')
    i = cmd.index(deck.ME3)
    launch = deck_performance.command(cmd[i:], a.parent/'GraphicsConfig.xml', deck.ROOT)
    unit = 'hajimi-'+root.name
    subprocess.run(['systemd-run','--user','--collect','--unit='+unit,
                    '--working-directory='+str(deck.ROOT),'--setenv=ELDENNR_UI_LANGUAGE=zh',
                    '-p','StandardOutput=file:'+str(root/'startup.log'),'-p','StandardError=inherit',
                    *cmd[:i],*launch],check=True)
    print(root.name)


if __name__ == '__main__':
    start(int(sys.argv[1]))
