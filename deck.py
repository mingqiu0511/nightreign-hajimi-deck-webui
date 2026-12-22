#!/usr/bin/env python3
"""Hajimi Deck launcher. The original account engine runs only on explicit commands."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'Data'
RECORDS = DATA / 'Runtime/Native/DamageMeter/Records'
ME3 = ROOT / 'me3/bin/me3'
PROFILE = ROOT / 'hajimi.me3'
CORE = ROOT / 'core.me3'
VIEW = ROOT / 'steam-view'
CORE_NAMES = ('nrsc.dll','NightreignDamageMeter.dll','NightreignHksGcBudget.dll',
              'NightreignHksMethodEdgeFix.dll','nrallinone.dll','unlock_wwise_states_nr.dll')
STEAM = Path.home()/'.local/share/Steam/steamapps'
VAULT = ROOT / 'account.enc'


def make_profile(root=ROOT, check=True):
    cfg = json.loads((root/'profile-v1.json').read_text('utf-8-sig'))
    def entries(key):
        return sorted((item for item in cfg[key] if item['enabled']), key=lambda i:i['order'])
    def location(item, directory=False):
        base = (root/'Data').resolve()
        f = (base/item['managedRelativePath']).resolve()
        if not f.is_relative_to(base):
            raise ValueError('模组路径超出目录')
        if check and not (f.is_dir() if directory else f.is_file()):
            raise FileNotFoundError(f.name)
        return json.dumps(str(f) + ('/' if directory else ''),ensure_ascii=False)
    packs = entries('contentMods')
    mods = entries('nativePlugins')
    if len(packs)!=1 or len(mods)!=24 or sum(m['loadEarly'] for m in mods)!=7:
        raise ValueError('仅适用 2.8.1 当前配置，请重新检查模组变更')
    lines = ['profileVersion = "v1"','[[supports]]','game = "nightreign"',
             '[[packages]]','id = '+json.dumps(packs[0]['id']),
             'source = '+location(packs[0],True),'load_after = []']
    for m in mods:
        lines.extend(['[[natives]]','path = '+location(m)])
        if m['loadEarly']:
            lines.append('load_early = true')
        if m['managedRelativePath'].endswith('/RevenantFix.dll'):
            lines.append('load_after = [{id = "nrsc.dll", optional = false}]')
    text = '\n'.join(lines)+'\n'
    names = [Path(m['path']).name for m in tomllib.loads(text)['natives']]
    if names[0]!='nrsc.dll' or 'NightreignDamageMeter.dll' not in names or len(set(names))!=24:
        raise ValueError('缺少无缝组件或战绩组件，或发现重复插件')
    return text


def core_profile(full):
    header,*chunks = full.split('[[natives]]')
    selected = {}
    for chunk in chunks:
        name = Path(tomllib.loads(chunk)['path']).name
        if name in CORE_NAMES:
            selected[name] = chunk
    if tuple(selected) != CORE_NAMES:
        raise ValueError('精简插件列表有变动')
    return '[[natives]]'.join([header,*selected.values()])


def readiness():
    missing=[]
    if not (ROOT/'assets.verified').is_file():
        missing.append('模组尚未校验')
    if not ME3.is_file() or not PROFILE.is_file():
        missing.append('缺少 ME3 或配置')
    manifest = STEAM/'appmanifest_2622380.acf'
    game = STEAM/'common/ELDEN RING NIGHTREIGN/Game/nightreign.exe'
    if not manifest.is_file():
        missing.append('内盘 Steam 库未找到《黑夜君临》')
    elif not re.search(r'"StateFlags"\s+"4"',manifest.read_text()) or not game.is_file():
        missing.append('等待 Steam 完成下载和安装')
    if not CORE.is_file() or not (VIEW/'config/config.vdf').is_file():
        missing.append('缺少精简配置或独立 Proton 映射')
    if not (STEAM/'common/Proton 11.0/proton').is_file():
        missing.append('缺少 Proton 11')
    if not (STEAM/'compatdata/2622380/pfx').is_dir():
        missing.append('尚未初始化 Proton')
    return missing


def names_for(full,choice):
    if choice=='V22':
        return tuple(n for n in names_for(full,'V24')
                     if n not in ('custom_drop_fxrs.dll','unlock_wwise_states_nr.dll'))
    if choice=='V24':
        return tuple(Path(n['path']).name for n in tomllib.loads(full)['natives'])
    if choice=='V15':
        return tuple(Path(n['path']).name for n in tomllib.loads(selected_file(choice).read_text())['natives'])
    names=tuple(Path(n['path']).name for n in tomllib.loads(full)['natives'])
    if choice=='core': return CORE_NAMES
    if choice=='G': return tuple(names[i] for i in (0,3,6,7,8,9,10,11,12,13,14,15,18))
    if choice in ('H','J'):
        tail=('custom_drop_fxrs.dll',) if choice=='J' else ()
        return tuple(n for n in names if n!='custom_drop_fxrs.dll')+tail
    raise ValueError('未验证的方案')


def variant(full,choice):
    if choice=='V22':
        head,*parts=variant(full,'V24').split('[[natives]]')
        omit={'drop_delay.dll','unlock_wwise_states_nr.dll'}
        keep=[p for p in parts if Path(tomllib.loads(p)['path']).name not in omit]
        if len(keep)!=22:raise RuntimeError('兼容方案与当前插件不匹配')
        return '[[natives]]'.join([head,*keep])
    if choice=='V24':
        import full_profile
        if full!=make_profile():raise RuntimeError('模组配置已变更')
        return full_profile.make()
    if choice=='V15':
        import relic_profile
        if full!=make_profile():raise RuntimeError('模组配置已变更')
        return relic_profile.make()
    names=names_for(full,choice)
    if choice=='core': return core_profile(full)
    header,*chunks=full.split('[[natives]]')
    by_name={Path(tomllib.loads(chunk)['path']).name:chunk for chunk in chunks}
    selected=[by_name[name] for name in names]
    if len(selected)!={'G':13,'H':23,'J':24}[choice] or not set(CORE_NAMES).issubset(names):
        raise ValueError('插件数量异常')
    return '[[natives]]'.join([header,*selected])


def selected_file(choice):
    if choice=='V22':return ROOT/'batches/V22.me3'
    if choice=='V24':return ROOT/'batches/V24.me3'
    if choice=='V15':return ROOT/'batches/V15.me3'
    if choice not in ('core','G','H','J'):raise ValueError('未知配置')
    return CORE if choice=='core' else ROOT/'batches'/(choice+'.me3')


def play_command(choice='core'):
    return [ME3,'--steam-dir',VIEW,'--windows-binaries-dir',ME3.parent/'win64',
            'launch','-g','nightreign','--online=false','-p',selected_file(choice)]


V24_STAGGER_DLL = 'v24_stagger.dll'
V24_STAGGER_SHA256 = '0e2687f2916d4bd192483ce33ae6d8dfbc2d5410848c539b9036d49c852d5132'
V24_STAGGER_TAIL = (
    ('EldenNR-Abyss.dll', 2000),
    ('WardrobePanel.dll', 18000),
    ('custom_drop_fxrs.dll', 17000),
    ('NightreignEmoteWheel.dll', 25000),
    # ChanceSetter installs a PAGE_GUARD hook on .text (0x140E7D000), which
    # causes singletons.cpp (.text scanner in custom_drop_fxrs.dll) to crash
    # if loaded earlier. Load ChanceSetter strictly last after all scanners finish.
    ('ChanceSetter.dll', 3000),
)


def _find_v24_stagger(root=ROOT):
    for cand in (root / V24_STAGGER_DLL, root / 'compat/delays' / V24_STAGGER_DLL):
        if cand.is_symlink() or not cand.is_file():
            continue
        if hashlib.sha256(cand.read_bytes()).hexdigest() == V24_STAGGER_SHA256:
            return cand
    return None


def prepare_v24_stagger(full_text, run_root, env, root=ROOT):
    if env.get('HAJIMI_V24_STAGGER', '1') == '0':
        return None
    helper = _find_v24_stagger(root)
    if helper is None or run_root.is_symlink():
        return None
    cfg = tomllib.loads(full_text)
    natives = cfg.get('natives') or []
    early = [n for n in natives if n.get('load_early')]
    late = [n for n in natives if not n.get('load_early')]
    if len(early) != 7 or len(late) != 17:
        return None
    by_name = {Path(n['path']).name: n['path'] for n in late}
    tail_names = {name for name, _ in V24_STAGGER_TAIL}
    if not tail_names.issubset(by_name):
        return None

    head, *parts = full_text.split('[[natives]]')
    kept = [p for p in parts if 'load_early = true' in p]
    if len(kept) != 7:
        return None
    stagger_entry = '\npath = ' + json.dumps(str(helper.resolve()), ensure_ascii=False) + '\n'
    profile_path = run_root / 'V24.me3'
    if profile_path.is_symlink():
        return None
    profile_path.write_text('[[natives]]'.join([head, *kept, stagger_entry]), encoding='utf-8')

    queue = []
    first = True
    for item in late:
        name = Path(item['path']).name
        if name in tail_names:
            continue
        delay = 6500 if first else 800
        first = False
        queue.append(f'{delay}|Z:' + str(item['path']).replace('/', '\\'))
    for name, delay in V24_STAGGER_TAIL:
        queue.append(f'{delay}|Z:' + str(by_name[name]).replace('/', '\\'))
    list_path = run_root / 'v24-stagger.txt'
    log_path = run_root / 'v24-stagger.log'
    if list_path.is_symlink() or log_path.is_symlink():
        return None
    list_path.write_text('\n'.join(queue) + '\n', encoding='utf-8')
    env['ELDENNR_V24_STAGGER_LIST'] = 'Z:' + str(list_path).replace('/', '\\')
    env['ELDENNR_V24_STAGGER_LOG'] = 'Z:' + str(log_path).replace('/', '\\')
    env.setdefault('HAJIMI_SERIAL_START', '0')
    return profile_path


def play(choice='V15', *, friends=False):
    import saves
    if choice not in ('V15','V22','V24'):
        raise RuntimeError('当前基米档仅允许使用 V15、V22 或 V24')
    if readiness() or PROFILE.read_text()!=make_profile():
        raise RuntimeError('启动条件未满足')
    if saves.running():raise RuntimeError('游戏或加载器已在运行')
    saves.read(saves.account()/saves.MOD)
    ini=(DATA/'Runtime/Native/SeamlessCoop/nrsc_settings.ini').read_text('utf-8-sig')
    if re.findall(r'(?mi)^\s*save_file_extension\s*=\s*(\w+)',ini)!=['sixp218']:
        raise RuntimeError('存档后缀不匹配')
    if CORE.read_text()!=core_profile(PROFILE.read_text()):
        raise RuntimeError('精简配置不匹配')
    if selected_file(choice).is_symlink() or selected_file(choice).read_text()!=variant(PROFILE.read_text(),choice):
        raise RuntimeError('方案校验未通过')
    import deck_performance
    cmd = play_command(choice)
    import deck_update, lowvram, deck_skins
    env=dict(os.environ,ELDENNR_UI_LANGUAGE='zh')
    env.setdefault('PROTON_NO_NTSYNC','1')
    run_root=ROOT/'run-profile'
    if not run_root.is_symlink():
        run_root.mkdir(mode=0o700,exist_ok=True)
        mod_win='Z:'+str((ROOT/deck_update.PACKAGE/'mod').resolve()).replace('\\','/')+'/'
        (run_root/'source-profile.me3').write_text(
            'profileVersion = "v1"\n\n[[supports]]\ngame = "nightreign"\n\n'
            '[[packages]]\nid = "d1874da9dbf5d910c45c906665239c00:content"\n'
            f'source = {json.dumps(mod_win,ensure_ascii=False)}\nload_after = []\n',
            encoding='utf-8',
        )
        win_run_root='Z:'+str(run_root).replace('/','\\')
        env['ELDENNR_RUN_ROOT']=win_run_root
        env['ELDENNR_LAN_RUN_ROOT']=win_run_root
        if choice=='V24':
            stagger_profile = prepare_v24_stagger(PROFILE.read_text(), run_root, env)
            if stagger_profile is not None:
                cmd[-1] = stagger_profile
    if choice in ('V22','V24'):
        import full_profile
        cmd = full_profile.wrap(cmd, native_pad=choice=='V24')
    if friends:
        import deck_friends
        deck_friends.check(choice)
        env=deck_friends.environment(env)
    cmd=deck_skins.wrap(cmd,env,choice)
    cmd = deck_performance.command(deck_update.wrap(lowvram.wrap(cmd)), saves.account().parent/'GraphicsConfig.xml', ROOT)
    import launch_diag
    return launch_diag.spawn(subprocess.Popen, cmd, ROOT, env)



def engine(mode, values=()):
    if mode not in ('login','sync','history','list','test','profile','refresh'):
        raise ValueError('未知操作')
    if mode in ('login','history','sync','profile','refresh'):
        from session_key import get
        if any('\r' in v or '\n' in v for v in values):raise RuntimeError('输入不能包含换行')
        values=(get(ROOT,create=mode=='login'),*values)
    runtime = Path('/run/user') / str(os.getuid())
    if runtime.stat().st_uid!=os.getuid():
        raise PermissionError('缺少独立运行目录')
    with tempfile.TemporaryDirectory(prefix='hajimi-',dir=runtime) as private:
        home = Path(private)
        release=home/'Data/Runtime/release-version.json'
        release.parent.mkdir(parents=True)
        import deck_update
        release.write_bytes(deck_update.release().read_bytes())
        if mode!='test':
            local=home/'Data/Runtime/Native/DamageMeter'
            local.mkdir(parents=True)
            (local/'Records').symlink_to(RECORDS,target_is_directory=True)
        env = dict(PATH='/usr/bin:/bin', HOME=private, XDG_CONFIG_HOME=str(home/'config'),
                   HAJIMI_SESSION=private, LANG='C.UTF-8', DOTNET_CLI_TELEMETRY_OPTOUT='1')
        result = subprocess.run([ROOT/'dotnet/dotnet',ROOT/'app/Deck.dll',mode],
                                input=''.join(v+'\n' for v in values),env=env,cwd=private,
                                capture_output=True,text=True,timeout=125)
        if result.returncode:
            if mode=='test':
                print(result.stdout,result.stderr)
            if 'AuthenticationTagMismatchException' in result.stderr:
                raise RuntimeError('SteamOS 凭据无法解密本机登录数据')
            raise RuntimeError({4:'已绑定账号，请用同步',6:'设备已满，没有替换其他设备',
                                8:'请先登录',10:'SteamOS 凭据不可用'}.get(result.returncode,
                                '操作未完成，请检查账号、网络和服务状态'))
        return result.stdout.strip()


def last_run_status():
    # Only read event names; never display identities, chat, or raw log lines.
    log=RECORDS.parent/'DamageMeter.log'
    if not log.is_file():return ''
    last=''
    tracking=returned=fought=False
    try:
        with log.open('rb') as f:
            f.seek(max(0,log.stat().st_size-2_000_000))
            for line in f:
                match=re.match(rb'^\d+ (RUN_BEGIN|RUN_FINISHED|RUN_RESUMED|RUN_SUSPENDED|RECORD_WRITE_FAILED|SESSION_START|FIGHT_FINISHED|MAP_STATE)\b',line)
                if not match:continue
                event=match[1]
                if event==b'SESSION_START':
                    tracking=False
                elif event==b'FIGHT_FINISHED':
                    if tracking:fought=True
                elif event==b'MAP_STATE':
                    if tracking and re.search(rb'\braw=0x0A000000 place=1\b',line):
                        returned=True
                        tracking=False
                else:
                    last=event.decode()
                    tracking=event in (b'RUN_BEGIN',b'RUN_RESUMED')
                    returned=fought=False
    except OSError:return ''
    if last=='RECORD_WRITE_FAILED':return '插件报告战绩写入失败。'
    if last=='RUN_SUSPENDED':return '上次出击已挂起，未结算。'
    if returned:
        if not fought and last=='RUN_BEGIN':
            return '已返回圆桌厅。伤害插件未记录完整战斗，也未报告战绩结算。'
        return '已返回圆桌厅，伤害插件未报告战绩结算。'
    if last in ('RUN_BEGIN','RUN_RESUMED'):return '最近一次出击有开局记录，尚未看到结算事件。'
    return ''


HEROES=('追踪者','守护者','铁之眼','女爵','无赖','复仇者','隐士','执行者','学者','送葬者')

def run_time(value):
    try:
        if str(value).isdigit():
            seconds=int(value)
            return datetime.fromtimestamp(seconds//1000 if seconds>=10**12 else seconds).strftime('%Y-%m-%d %H:%M:%S')
        return datetime.fromisoformat(str(value)).astimezone().strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError,OverflowError,OSError):
        return str(value)[:19]

def summary(text):
    rows=[]
    for line in text.splitlines():
        run=json.loads(line)
        me=next((p for p in run.get('players') or [] if p.get('local')), {})
        origin='云端' if run.get('cloud') else '掌机'
        stamp=run_time(run.get('startedAt') or run.get('file',''))
        minutes,seconds=divmod(int(run.get('durationMs') or 0)//1000,60)
        hero=me.get('hero')
        name=HEROES[hero] if type(hero) is int and 0<=hero<len(HEROES) else str(hero if hero is not None else '—')
        outcome=run.get('outcome') or '—'
        rows.append((origin,stamp,name,{'defeat':'战败','victory':'胜利'}.get(outcome,outcome),
                     f'{minutes} 分 {seconds} 秒',str(me.get('damage') or 0)))
    return rows


if __name__=='__main__':
    import fcntl
    os.umask(0o077)
    lock = (ROOT/'.deck.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if sys.argv[1:]==['--test']:
        print(engine('test'))
        print(' / '.join(readiness()) or '已就绪')
    elif sys.argv[1:]==['--prepare']:
        content=make_profile()
        if not PROFILE.exists():
            with PROFILE.open('x') as f:
                f.write(content)
        if PROFILE.read_text()!=content:
            raise RuntimeError('已有不同的配置，已保留')
        if not CORE.exists():
            with CORE.open('x') as f:
                f.write(core_profile(content))
        if CORE.read_text()!=core_profile(content):
            raise RuntimeError('已有不同的精简配置，已保留')
        subprocess.run([ME3,'profile','show','--file',PROFILE],check=True)
    elif sys.argv[1:]==['--check']:
        print(' / '.join(readiness()) or '已就绪')
        print('本地战绩',len(summary(engine('list'))))
    elif len(sys.argv)==1 or sys.argv[1:]==['--ui-test']:
        from launcher import start
        start(len(sys.argv)>1)
    else:
        sys.exit(2)
