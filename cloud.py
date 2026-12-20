"""Explicit cloud operations, with isolated staging and revision checks."""
import fcntl
import json
import os
import shutil
import tempfile
import subprocess
import uuid
from pathlib import Path
import saves
import deck

def targets(folder):
    return {'save':folder/saves.MOD,'relics':folder/'EldenNR-Relics-sixp218.txt',
            'abyss':folder.parent/'EldenNR-Abyss/progress-sixp218.ini'}

def capture(paths):
    data={}
    for name,path in paths.items():
        if path.is_symlink() or path.parent.is_symlink():
            raise RuntimeError('不能使用链接存档')
        if not path.exists():continue
        if name=='save': data[name]=saves.read(path)
        elif path.is_file() and path.stat().st_size<=16777216:data[name]=path.read_bytes()
        else:raise RuntimeError('附加文件大小异常')
    return data

def read_backup(folder):
    bak=folder/(saves.MOD+'.bak')
    if bak.is_symlink():raise RuntimeError('备用档为链接')
    return saves.read(bak) if bak.exists() else None

def install(folder,before,downloaded,previous_backup):
    files=targets(folder)
    if 'save' not in downloaded:raise RuntimeError('云端没有可恢复的主档')
    if set(before)-set(downloaded):
        raise RuntimeError('云端缺少本机已有附加文件，已停止以免混用进度')
    if saves.running() or saves.account()!=folder or capture(files)!=before:
        raise RuntimeError('游戏或本机存档状态变化，未恢复')
    current={saves.MOD:before.get('save')}
    bak=folder/(saves.MOD+'.bak')
    if read_backup(folder)!=previous_backup:raise RuntimeError('备用档已变化，未恢复')
    current[bak.name]=previous_backup
    backup=saves.snapshot(folder,current,'云端恢复前')
    for key in ('relics','abyss'):
        if key in before:
            f=backup/files[key].name
            f.write_bytes(before[key])
            if f.read_bytes()!=before[key]:raise RuntimeError('附加文件备份失败')
    replacements=[(files[k],v) for k,v in downloaded.items() if k!='save']
    replacements.extend([(bak,downloaded['save']),(files['save'],downloaded['save'])])
    staged=[]
    for path,value in replacements:
        path.parent.mkdir(exist_ok=True)
        tmp=path.with_name('.cloud-'+uuid.uuid4().hex)
        with tmp.open('xb') as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        if tmp.read_bytes()!=value:raise RuntimeError('写入校验失败')
        staged.append((tmp,path,value))
    if saves.running() or saves.account()!=folder or capture(files)!=before or read_backup(folder)!=previous_backup:
        raise RuntimeError('保存期间状态发生变化，已停止')
    committed=[]
    try:
        for tmp,path,value in staged:
            prev=tmp.with_suffix('.previous')
            if path.exists():os.link(path,prev)
            os.replace(tmp,path)
            committed.append((path,prev))
            if path.read_bytes()!=value:raise RuntimeError('目标文件校验失败')
    except Exception:
        for path,prev in reversed(committed):
            if prev.exists():os.replace(prev,path)
            else:os.rename(path,prev.with_suffix('.failed'))
        raise
    # Private hard links created by this transaction. Verified backups are retained.
    for _,prev in committed:
        if prev.exists():prev.unlink()

def operate(mode,revision=''):
    if mode not in ('cloud-test','cloud-status','cloud-restore','cloud-upload'):raise ValueError(mode)
    test=mode=='cloud-test'
    if not test and not deck.VAULT.exists():raise RuntimeError('请先登录基米账号')
    from session_key import get
    secret='' if test else get(deck.ROOT)
    if any(c in revision for c in '\r\n'):raise RuntimeError('版本格式错误')
    with (deck.ROOT/'.save.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if not test and saves.running():raise RuntimeError('请退出游戏后再访问云存档')
        folder=saves.account()
        source=targets(folder)
        previous_backup=read_backup(folder) if mode=='cloud-restore' else None
        before=capture(source) if not test else {'save':saves.read(deck.ROOT/'snapshots/prelaunch.sl2'),
                                               'relics':b'test relics','abyss':b'test abyss'}
        if mode=='cloud-upload' and 'save' not in before:raise RuntimeError('缺少基米存档')
        with tempfile.TemporaryDirectory(prefix='hajimi-cloud-',dir=f'/run/user/{os.getuid()}') as tmp:
            home=Path(tmp)
            staged=targets(home/'cloud'/folder.name)
            for key,value in before.items():
                f=staged[key]
                f.parent.mkdir(parents=True,exist_ok=True)
                f.write_bytes(value)
                if not test:shutil.copystat(source[key],f)
            staged['save'].parent.mkdir(parents=True,exist_ok=True)
            (home/'Data/Runtime').mkdir(parents=True)
            import deck_update
            shutil.copyfile(deck_update.release(),home/'Data/Runtime/release-version.json')
            (home/'coop.ini').write_text('save_file_extension = sixp218\n')
            env=dict(PATH='/usr/bin:/bin',HOME=tmp,XDG_CONFIG_HOME=tmp+'/config',HAJIMI_SESSION=tmp,LANG='C.UTF-8')
            result=subprocess.run([deck.ROOT/'dotnet/dotnet',deck.ROOT/'app/Deck.dll',mode],
                input=secret+'\n'+revision+'\n',capture_output=True,text=True,cwd=tmp,env=env,timeout=130)
            if result.returncode:
                if test:print(result.stderr[:500])
                raise RuntimeError({8:'账号已失效',18:'云端不可用，请稍后再试',19:'存档已变化，请重新检查',
                    20:'找不到要传输的存档',21:'上传结果未确认，请刷新云端状态'}.get(result.returncode,
                    '操作未完成，请核对网络或账号状态'))
            if test:return result.stdout.splitlines()[-1]
            if mode=='cloud-status':return json.loads(result.stdout)
            if mode=='cloud-restore':
                received=targets(home/'restored'/folder.name)
                install(folder,before,capture(received),previous_backup)
                return '已恢复并校验基米存档，原版未改动'
            if capture(source)!=before: return '已上传操作开始时的副本，本地随后有变化'
            return '已上传基米存档'

