"""Local wardrobe imports through the shipped SkinService. Never access the account."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import deck
import deck_update
import saves

BASE = deck.ROOT/'wardrobe'
INBOX = BASE/'inbox'
NATIVE = deck.DATA/'Runtime/Native'
PANEL = NATIVE/'WardrobePanel/WardrobePanel'
TOOL = deck.ROOT/'skin-app/DeckSkin.dll'
ERRORS = {3:'皮肤包与当前衣柜不匹配',4:'许可无效或已过期',5:'没有找到支持的角色部件',
          6:'自制槽位不足，请拆分皮肤包',7:'赞助外观请使用原版皮肤包和许可',
          8:'部件读取失败，请检查压缩格式和游戏文件'}


def catalog():
    rows=[]
    for path in sorted((PANEL/'outfits').glob('*.json')):
        try:
            item=json.loads(path.read_bytes())
            model=item['model']
            if item['schema']!='EldenNR.Outfit.v1' or str(model)!=path.stem or type(model)!=int:
                continue
            icon=PANEL/'icons'/f"{int(item['panelIconId'])}.png"
            art=PANEL/'art'/f'{model}.webp'
            rows.append((model, str(item['name']), art if art.is_file() else icon,
                         '、'.join(str(s['name']) for s in item['slots'] if s.get('name'))))
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
    if not rows:raise RuntimeError('衣柜目录缺失，请检查安装')
    return rows


def inbox():
    if BASE.is_symlink() or INBOX.is_symlink():raise RuntimeError('皮肤目录异常')
    if not INBOX.exists():return []
    return sorted(p for p in INBOX.iterdir() if not p.is_symlink() and not p.name.startswith('.')
                  and (p.is_dir() or (p.is_file() and p.suffix.lower() in ('.zip','.dcx','.nrskin','.nrkey'))))


def active():
    mark=BASE/'active'
    if BASE.is_symlink() or mark.is_symlink():raise RuntimeError('皮肤目录异常')
    if not mark.exists():return None
    name=mark.read_text().strip()
    if name=='base':return None
    if not re.fullmatch('slot-[a-z0-9_]{8}',name):raise RuntimeError('皮肤版本标记异常')
    path=BASE/name
    if path.is_symlink() or (path/'Skins').is_symlink() or not (path/'Skins').is_dir():
        raise RuntimeError('皮肤文件夹异常')
    return path


def run(slot, op, *args):
    custom=op=='custom'
    cmd=['/usr/bin/bwrap','--die-with-parent','--unshare-net','--ro-bind','/','/',
         '--dev','/dev','--proc','/proc','--tmpfs','/tmp']
    env=dict(PATH='/usr/bin:/bin',HOME='/tmp',LANG='C.UTF-8',DOTNET_CLI_TELEMETRY_OPTOUT='1')
    if op!='list':cmd+=['--bind',slot,slot]
    cmd+=['--ro-bind',NATIVE,slot/'Runtime/Native','--ro-bind',deck_update.release(),
          slot/'Runtime/release-version.json','--chdir',slot]
    if custom:
        wine=deck.STEAM/'common/Proton 11.0/files/bin/wine'
        game=deck.STEAM/'common/ELDEN RING NIGHTREIGN/Game'
        work=BASE/'wine'
        if work.is_symlink() or (work/'prefix').is_symlink():raise RuntimeError('皮肤转换目录异常')
        work.mkdir(exist_ok=True,mode=0o700)
        env.update(HOME=str(work),WINEPREFIX=str(work/'prefix'),WINEDEBUG='-all',
                   WINEDLLOVERRIDES='mshtml=',DOTNET_PROCESSOR_COUNT='3',
                   DOTNET_SYSTEM_GLOBALIZATION_INVARIANT='1')
        def win(path):return 'Z:'+str(path).replace('/','\\')
        cmd+=['--bind',work,work,'--',wine,deck.ROOT/'lowvram/runtime/dotnet.exe',
              win(TOOL),op,win(slot),win(args[0]),win(game)]
    else:
        cmd+=['--',deck.ROOT/'dotnet/dotnet',TOOL,op,slot,*args]
    try:
        p=subprocess.run(cmd,env=env,capture_output=True,timeout=30 if op=='list' else 600)
        if p.returncode:
            raise RuntimeError(ERRORS.get(p.returncode,'皮肤处理失败，请检查安装及文件格式'))
        return json.loads(p.stdout)
    except (ValueError,subprocess.TimeoutExpired) as e:
        raise RuntimeError('皮肤组件未正常返回') from e


def inventory():
    slot=active()
    return run(slot,'list') if slot else dict(users=[],packs=[],sources=[],skipped=0)


def change(source=None, toggle=None, rollback=False):
    if saves.running():raise RuntimeError('请先退出游戏')
    prev=active()
    BASE.mkdir(mode=0o700,exist_ok=True)
    if rollback:
        if not prev or not (prev/'previous').is_file():raise RuntimeError('没有可回退的皮肤版本')
        name=(prev/'previous').read_text().strip()
        if name!='base':
            if not re.fullmatch('slot-[a-z0-9_]{8}',name) or (BASE/name).is_symlink():
                raise RuntimeError('回退目录异常')
            layers_for(BASE/name)
        note='已切回上次的皮肤配置'
    else:
        if not toggle and source not in inbox():raise RuntimeError('请重新选择导入文件')
        slot=Path(tempfile.mkdtemp(dir=BASE,prefix='slot-'))
        name=slot.name
        (slot/'Runtime/Native').mkdir(parents=True)
        (slot/'Runtime/release-version.json').touch()
        if prev:
            if any(p.is_symlink() for p in (prev/'Skins').rglob('*')):
                raise RuntimeError('皮肤目录不支持符号链接')
            if subprocess.run(['/usr/bin/cp','-a','--reflink=auto',prev/'Skins',slot/'Skins']).returncode:
                raise RuntimeError('无法准备皮肤副本，请检查可用空间')
        else:
            (slot/'Skins').mkdir()
        (slot/'previous').write_text(prev.name if prev else 'base')
        if toggle:
            run(slot,'toggle',toggle[0],str(toggle[1]))
            note='已更新启用状态'
        else:
            op={'.nrskin':'install','.nrkey':'license'}.get(source.suffix.lower(),'custom') if source.is_file() else 'custom'
            result=run(slot,op,source)
            note=f"已导入 {result['added']} 套自制皮肤" if op=='custom' else '已导入，请查看已安装列表'
        layers_for(slot)
    if saves.running() or active()!=prev:raise RuntimeError('游戏或配置已变化，保留之前的皮肤')
    with tempfile.NamedTemporaryFile(dir=BASE,delete=False) as mark:mark.write(name.encode())
    os.replace(mark.name,BASE/'active')
    return note


def _installed_sources(root):
    sources=[]
    seen=set()
    manifest=root/'installed.json'
    if manifest.is_file() and not manifest.is_symlink():
        data=json.loads(manifest.read_bytes())
        for pack in data.get('packs',[]):
            if not isinstance(pack,dict) or pack.get('enabled') is False:
                continue
            name=str(pack.get('dir') or pack.get('packageId') or '').strip()
            if name and name not in seen and (root/name/'content'/'parts').is_dir():
                seen.add(name)
                sources.append(name)
    for extra in ('_user','_portable'):
        if extra not in seen and (root/extra/'content'/'parts').is_dir():
            seen.add(extra)
            sources.append(extra)
    return sources


def layers_for(slot):
    root=slot/'Skins'
    if root.resolve()!=root or not root.is_dir():raise RuntimeError('皮肤路径异常')
    sources=_installed_sources(root)
    if not sources:
        try:
            info=run(slot,'list')
            sources=list(info.get('sources',[]))
        except Exception:
            sources=[]
    layers=[]
    for package in sources:
        if not re.fullmatch(r'[a-z0-9_-]+',package):raise RuntimeError('皮肤包名称异常')
        source=root/package/'content'
        parts=source/'parts'
        if source.resolve()!=source or not parts.is_dir() or parts.is_symlink() or set(source.iterdir())!={parts}:
            raise RuntimeError('皮肤内容路径异常')
        for file in parts.iterdir():
            if file.is_symlink() or not file.is_file() or not re.fullmatch(r'[a-z]{2}_[mfa]_\d{4,5}(_l)?\.partsbnd\.dcx',file.name):
                raise RuntimeError('皮肤包包含不支持的文件')
        layers+=['--overlay-src',source]
    return layers


def wrap(cmd,env,choice):
    if choice=='V15':return cmd
    slot=active()
    if not slot:return cmd
    root=slot/'Skins'
    layers=layers_for(slot)
    env['ELDENNR_SKINS_ROOT']='Z:'+str(root).replace('/','\\')
    if not layers:return cmd
    target=deck.ROOT/deck_update.PACKAGE/'mod'
    return ['/usr/bin/bwrap','--dev-bind','/','/','--overlay-src',target,*layers,
            '--ro-overlay',target,'--',*cmd]
