"""Signed stable release feed and content-only overlays for Hajimi Deck."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent
UPDATES = ROOT/'updates'
PACKAGE = 'Data/Mods/d1874da9dbf5d910c45c906665239c00/payload/'
RELEASE = 'Data/Runtime/release-version.json'
KEY_HASH = 'fdfbdeaeb080a592abc6f75ba0b8f8241ac603da776452172fd65d852ca27afe'
FEEDS = ('https://cn.hajiminr.fun:58024/feed/feed.json',
         'https://dl.hajiminr.fun/feed/feed.json','https://lobby.hajiminr.fun/feed/feed.json')
LIMIT = 24*1024*1024


def require(ok, msg='更新数据校验失败'):
    if not ok:
        raise RuntimeError(msg)


def version(s):
    require(isinstance(s,str) and re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}',s),'版本格式不支持')
    return tuple(map(int,s.split('.')))


def sha(p):
    with p.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def signed(raw):
    outer=json.loads(raw)
    data=base64.b64decode(outer['payload'],validate=True)
    sig=base64.b64decode(outer['signature'],validate=True)
    key=ROOT/'feed-public.der'
    require(len(sig)==64 and sha(key)==KEY_HASH,'缺少可信更新签名')
    def number(s):
        val=s.lstrip(b'\x00') or b'\x00'
        if val[0]&128:val=b'\x00'+val
        return bytes((2,len(val)))+val
    pair=number(sig[:32])+number(sig[32:])
    with tempfile.NamedTemporaryFile() as f:
        f.write(bytes((48,len(pair)))+pair)
        f.flush()
        result=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-keyform','DER',
                               '-verify',key,'-signature',f.name],input=data,capture_output=True,timeout=5)
    require(result.returncode==0,'更新源签名无效')
    body=json.loads(data)
    latest=body['latest']
    v=latest['contentVersion']
    version(v)
    require(body['schemaVersion']==1 and latest['channel']=='stable' and latest['previewSequence']==0
            and latest['releaseId']==v+'-stable-0','只接受正式版')
    return body


def fetch(urls,limit,expected=None,dest=None):
    def priority(url):
        return {'dl.hajiminr.fun':0, 'cn.hajiminr.fun':1}.get(urlsplit(url).hostname,2)
    for url in sorted(urls,key=priority):
        origin=urlsplit(url)
        if (origin.scheme!='https' or not origin.hostname or not origin.hostname.endswith('.hajiminr.fun')
                or origin.username or origin.password or origin.port not in (None,443,58024)):
            continue
        timeout=10+limit//(256*1024)
        with tempfile.TemporaryFile(dir=dest.parent if dest else None) as temp:
            cmd=['/usr/bin/curl','-q','--silent','--fail','--globoff','--proto','=https',
                 '--connect-timeout','4','--max-time',str(timeout),'--max-filesize',str(limit or 1),
                 '--user-agent','NightreignModLauncher/1.1.9','--',url]
            if subprocess.run(cmd,stdout=temp,timeout=timeout+4).returncode:continue
            if temp.tell()>limit:continue
            if expected:
                if temp.tell()!=limit:continue
                temp.seek(0)
                if hashlib.file_digest(temp,'sha256').hexdigest()!=expected:continue
            temp.seek(0)
            if dest is None:return temp.read()
            with dest.open('xb') as out:
                shutil.copyfileobj(temp,out)
            return
    raise RuntimeError('官方源不可用或下载校验失败，当前版本未变')


def check():
    for url in FEEDS:
        try:
            raw=fetch([url],1024*1024)
            return raw,signed(raw)
        except Exception:
            continue
    raise RuntimeError('未取得有效签名，仍可离线游玩')


def safe(name):
    require(isinstance(name,str) and all(x not in ('','.','..') for x in name.split('/'))
            and not re.search(r'[\\:\x00-\x1f]',name),'发行文件路径不安全')
    return name


def table(doc):
    result={}
    for x in doc['files']:
        name=safe(x['path'])
        require(name not in result and re.fullmatch('[a-f0-9]{64}',x['sha256'])
                and type(x['length']) is int and 0<=x['length']<=4*1024**3)
        result[name]=(x['sha256'],x['length'],x['owner'])
    return result


def plan(base,inventory,index,latest):
    v=latest['contentVersion']
    require(index['releaseId']==latest['releaseId'] and index['channel']=='stable'
            and index['contentVersion']==inventory['contentVersion']==v
            and inventory['flavor']==base['flavor']=='friend'
            and index['manifest']['appearancePolicy']=='friend','版本或发行渠道不一致')
    require(index['launcherVersion']==inventory['launcherVersion']==base['launcherVersion']==latest['launcherVersion'],
            '原版启动器接口有变化，需先适配')
    old=table(base)
    new=table(inventory)
    diff=table(index)
    def fixed(d):
        return {n:t for n,t in d.items() if n.startswith(('Data/Runtime/Native/','Data/Profiles/'))
                or (n.startswith('Data/Mods/') and not n.startswith(PACKAGE))
                or n.endswith(('.dll','.exe','.so'))}
    require(fixed(old)==fixed(new),'插件或配置有变化，保留当前版，需隔离适配')
    items={}
    for n,t in new.items():
        if (n.startswith(PACKAGE) and t[2]!='appearance') or n==RELEASE:
            require(t==diff.get(n),'发行清单和差分索引不一致')
            require(n==RELEASE or t[2]=='content')
            items[n]=t
    require(RELEASE in items and len(items)>1)
    return items


def original():
    import full_trials
    f=ROOT/'Data/Release/official-files.json'
    require(sha(f)==full_trials.MANIFEST,'掌机基准清单已改变')
    return json.loads(f.read_bytes())


def verified_index(raw,body,key):
    info=body['latest'][key]
    require(0<len(raw)<=LIMIT and len(raw)==info['bytes'] and hashlib.sha256(raw).hexdigest()==info['sha256'])
    return json.loads(raw)


def active():
    marker=UPDATES/'active'
    require(not marker.is_symlink() and not UPDATES.is_symlink())
    if not marker.exists():return None
    name=marker.read_text().strip()
    if name=='base':return None
    require(re.fullmatch('slot-[a-z0-9_]{8}',name))
    slot=UPDATES/name
    require(slot.is_dir() and not slot.is_symlink() and (slot/'ready').is_file(),'更新目录不可用，请回退')
    return slot


def release():
    slot=active()
    if slot is None:return ROOT/'release-version.json'
    f=slot/'release-version.json'
    require(not f.is_symlink() and sha(f)==(slot/'ready').read_text(),'版本校验失败，请回退')
    return f


def current():
    return json.loads(release().read_bytes())['contentVersion']


def enabled():
    setting=UPDATES/'auto'
    return not setting.is_symlink() and setting.is_file() and setting.read_bytes()==b'on'


def configure(on):
    from saves import running
    require(not running() and not UPDATES.is_symlink(),'请先退出游戏')
    UPDATES.mkdir(mode=0o700,exist_ok=True)
    setting=UPDATES/'auto'
    require(not setting.is_symlink() and (not setting.exists() or setting.read_bytes() in (b'on',b'off')))
    with tempfile.NamedTemporaryFile(dir=UPDATES,delete=False) as f:
        f.write(b'on' if on else b'off')
    os.replace(f.name,setting)
    require(enabled()==on)


def payload(slot,name):
    return slot/'release-version.json' if name==RELEASE else slot/'payload'/name[len(PACKAGE):]


def verify(slot):
    body=signed((slot/'feed.json').read_bytes())
    items=plan(original(),*(verified_index((slot/k).read_bytes(),body,k) for k in ('inventory','diff')),body['latest'])
    require(not (slot/'payload').is_symlink())
    actual=set()
    for p in (slot/'payload').rglob('*'):
        require(not p.is_symlink())
        if p.is_file():actual.add(PACKAGE+p.relative_to(slot/'payload').as_posix())
    require(actual==set(items)-{RELEASE},'资源包文件列表有变化')
    for n,(digest,size,_) in items.items():
        f=payload(slot,n)
        require(not f.is_symlink() and f.is_file() and f.stat().st_size==size and sha(f)==digest,'资源包校验失败')
    release_file=slot/'release-version.json'
    r=json.loads(release_file.read_bytes())
    require(r['releaseId']==body['latest']['releaseId'] and r['contentVersion']==body['latest']['contentVersion']
            and r['appearanceFlavor']=='friend' and r['saveExtension']=='sixp218' and r['channel']=='stable',
            '存档格式或版本不兼容')
    return items[RELEASE][0]


def stage(raw,exercise=False):
    import saves
    require(not saves.running(),'请先退出游戏')
    body=signed(raw)
    latest=body['latest']
    v=version(latest['contentVersion'])
    require(v>version(current()) or (exercise and v==version(current())),'没有更新的正式版')
    docs={}
    for key in ('inventory','diff'):
        info=latest[key]
        require(0<info['bytes']<=LIMIT)
        docs[key]=fetch(info['urls'],info['bytes'],info['sha256'])
    items=plan(original(),*(verified_index(docs[k],body,k) for k in ('inventory','diff')),latest)
    UPDATES.mkdir(mode=0o700,exist_ok=True)
    require(not UPDATES.is_symlink())
    slot=Path(tempfile.mkdtemp(prefix='slot-',dir=UPDATES))
    (slot/'feed.json').write_bytes(raw)
    for k,data in docs.items():(slot/k).write_bytes(data)
    urls=body['fileBaseUrls']+[u.rsplit('/',2)[0] for u in latest['diff']['urls']]
    bases=list(dict.fromkeys(urls))
    previous=active()
    downloaded=0
    for n,(digest,size,_) in items.items():
        dst=payload(slot,n)
        dst.parent.mkdir(exist_ok=True,parents=True)
        src=ROOT/('release-version.json' if n==RELEASE else n)
        options=([payload(previous,n)] if previous else [])+[src]
        for candidate in options:
            if (candidate.is_file() and not candidate.is_symlink() and candidate.resolve().is_relative_to(ROOT)
                    and candidate.stat().st_size==size and sha(candidate)==digest and not (exercise and n==RELEASE)):
                os.link(candidate,dst)
                break
        else:
            require(shutil.disk_usage(slot).free>2*size+1024**3,'磁盘剩余空间不足')
            fetch([u.rstrip('/')+'/'+digest+'/'+quote(Path(n).name) for u in bases],size,digest,dst)
            downloaded+=1
    (slot/'ready').write_text(verify(slot))
    return slot,downloaded


def switch(slot,exercise=False):
    import saves
    require(not saves.running(),'游戏正在运行，未切换')
    if slot is not None:
        require(slot.parent==UPDATES and not slot.is_symlink() and re.fullmatch('slot-[a-z0-9_]{8}',slot.name))
        require(verify(slot)==(slot/'ready').read_text())
        target=version(json.loads((slot/'release-version.json').read_bytes())['contentVersion'])
        require(target>version(current()) or (exercise and target==version(current())),'拒绝过期更新')
    require(not UPDATES.is_symlink() and not (UPDATES/'active').is_symlink())
    with tempfile.NamedTemporaryFile('w',dir=UPDATES,delete=False) as f:
        f.write(slot.name if slot else 'base')
        f.flush()
        os.fsync(f.fileno())
    require(not saves.running(),'游戏已启动，未切换')
    os.replace(f.name,UPDATES/'active')
    require(active()==slot)


def install(raw):
    import fcntl
    with (ROOT/'.update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        slot,count=stage(raw)
        switch(slot)
        return f'已切换到 {current()}，下载 {count} 个差分文件'


def rollback():
    import fcntl
    with (ROOT/'.update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        configure(False)
        switch(None)
        return '已回退到内置版，自动安装已关闭'


def wrap(cmd):
    slot=active()
    if slot is None:return cmd
    release()
    return ['/usr/bin/bwrap','--dev-bind','/','/','--ro-bind',slot/'payload',ROOT/PACKAGE,'--',*cmd]

