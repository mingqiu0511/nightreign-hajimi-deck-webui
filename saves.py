"""Only write the dedicated mod slot, never the original Steam save."""
from pathlib import Path
import hashlib, os, json, fcntl, subprocess, uuid
from datetime import datetime

BASE=Path(__file__).resolve().parent
ROOT=Path.home()/'.local/share/Steam/steamapps/compatdata/2622380/pfx/drive_c/users/steamuser/AppData/Roaming/Nightreign'
MOD='NR0000.sixp218'
ORIGINAL='NR0000.sl2'
LENGTH=19531312

def running():
    return subprocess.run(['pgrep','-ix','nightreign.exe|me3|me3-launcher.exe'],stdout=subprocess.DEVNULL).returncode!=1

def account():
    found=[p for p in ROOT.iterdir() if p.name.isdigit() and not p.is_symlink() and p.is_dir() and
           ((p/ORIGINAL).is_file() or (p/MOD).is_file())]
    if len(found)!=1:
        raise RuntimeError('没有找到唯一的 Steam 存档目录，已停止写入')
    return found[0]

def read(file):
    if file.is_symlink() or not file.is_file() or file.stat().st_size!=LENGTH:
        raise RuntimeError('存档文件缺失或大小异常，已停止')
    data=file.read_bytes()
    if len(data)!=LENGTH or data[:4]!=b'BND4':
        raise RuntimeError('存档格式异常')
    return data

def digest(data):
    return hashlib.sha256(data).hexdigest()

def backups():
    return BASE/'snapshots'/'saves'/hashlib.sha256(account().name.encode()).hexdigest()[:16]

def write(path,data):
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(),0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if read(path)!=data:
        raise RuntimeError('存档回读失败')

def available():
    return sorted([p for p in backups().glob('*') if p.is_dir() and not p.is_symlink() and
                   (p/MOD).is_file() and (p/'verified.json').is_file()],reverse=True)

def snapshot(folder, current, label):
    dst=backups()/(datetime.now().strftime('%Y-%m-%d_%H-%M-%S')+'_'+label+'_'+uuid.uuid4().hex[:5])
    dst.mkdir(parents=True,mode=0o700)
    manifest={}
    for file,data in current.items():
        if data is not None:
            write(dst/file,data)
            manifest[file]=digest(data)
    (dst/'verified.json').write_text(json.dumps(manifest))
    return dst

def replace(file,data):
    temp=file.with_name('.hajimi-'+uuid.uuid4().hex)
    write(temp,data)
    os.replace(temp,file)
    if read(file)!=data:
        raise RuntimeError('写入校验失败')

def action(mode,restore=None):
    if mode not in ('backup','import','restore'):
        raise ValueError(mode)
    with (BASE/'.save.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if running(): raise RuntimeError('请正常退出游戏后再操作存档')
        folder=account()
        files=[MOD,MOD+'.bak']
        def state():
            return {n:read(folder/n) if (folder/n).exists() or (folder/n).is_symlink() else None for n in files}
        current=state()
        if mode=='backup' and current[MOD] is None: raise RuntimeError('还没有基米存档')
        if mode=='restore':
            if restore not in available(): raise RuntimeError('备份不存在')
            manifest=json.loads((restore/'verified.json').read_text())
            source=read(restore/MOD)
            if digest(source)!=manifest.get(MOD): raise RuntimeError('备份校验失败')
        elif mode=='import':
            source=read(folder/ORIGINAL)
            if all(x==source for x in current.values()): return '两份存档已经一致'
        dst=snapshot(folder,current,{'import':'导入前','restore':'恢复前','backup':'手动'}[mode])
        if mode=='backup': return '已备份并校验 '+dst.name[:19]
        if running() or state()!=current or (mode=='import' and source!=read(folder/ORIGINAL)):
            raise RuntimeError('存档或游戏状态有变化，已停止')
        try:
            for n in reversed(files): replace(folder/n,source)
            if any(x!=source for x in state().values()): raise RuntimeError('回读失败')
        except Exception:
            for n,data in current.items():
                if data is not None: replace(folder/n,data)
            raise
        return ('已导入原版进度' if mode=='import' else '已恢复备份')+'，已校验主档和备用档'

