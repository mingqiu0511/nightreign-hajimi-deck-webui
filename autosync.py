"""Opt-in Deck autosync. Only upload from a verified common starting point."""
import hashlib
import json
from functools import lru_cache
import os
from datetime import datetime
import tempfile

import cloud
import deck
import saves

SETTING = deck.ROOT/'auto-sync.mode'


def enabled():
    try:
        return (not SETTING.is_symlink() and SETTING.is_file()
                and SETTING.read_bytes()==b'v1-on')
    except OSError:
        return False


def configure(on):
    if SETTING.is_symlink() or (SETTING.exists() and SETTING.read_bytes() not in (b'v1-off', b'v1-on')):
        raise RuntimeError('同步设置异常，未更改')
    with tempfile.NamedTemporaryFile(dir=SETTING.parent, delete=False) as f:
        f.write(b'v1-on' if on else b'v1-off')
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, SETTING)
    if enabled()!=on:
        raise RuntimeError('同步设置未保存')


@lru_cache(maxsize=1)
def _account_key(vault_hash, steam_slot):
    # Upload rewrites the encrypted vault with a fresh salt and nonce. Use
    # ciphertext only to invalidate this cache. Profile is an offline read.
    profile = json.loads(deck.engine('profile'))
    fields = [profile.get('Username'), profile.get('CreatedAt'), steam_slot]
    if profile.get('SignedIn') is not True or not all(
            isinstance(v, str) and v.strip() for v in fields):
        raise RuntimeError('无法确认同步账号')
    return hashlib.sha256(json.dumps(fields).encode()).digest()


def identity():
    stamp = hashlib.sha256(deck.VAULT.read_bytes()).digest()
    key = _account_key(stamp, saves.account().name)
    if hashlib.sha256(deck.VAULT.read_bytes()).digest() != stamp:
        raise RuntimeError('核对期间账号发生变化')
    return key


def ready(info):
    return bool(info.get('exists') and info.get('Same') and info.get('verifiedSame')
                and info.get('remoteRevision') and info.get('revision')
                and info.get('localTime') and info.get('remoteTime')
                and info.get('localCount') and info['localCount']==info.get('remoteCount'))


def before_play():
    try:
        account = identity()
        state = cloud.operate('cloud-status')
        if identity()!=account:
            return None
        return account, state
    except Exception:
        return None


def upload_if_safe(account,start):
    now = cloud.operate('cloud-status')
    if ready(now):
        return '存档一致'
    if (not ready(start) or not now.get('exists') or not now.get('revision')
            or now.get('remoteRevision')!=start['remoteRevision'] or now.get('Same')):
        return '云档有变化，请手动核对'
    if (not now.get('localTime') or datetime.fromisoformat(now['localTime']) < datetime.fromisoformat(start['localTime'])
            or (now.get('localCount') or 0)<start['localCount']
            or not set(start.get('extras') or ()).issubset(now.get('extras') or ())):
        return '进度回退或文件缺失，未上传'
    if saves.running() or not enabled() or account!=identity():
        return '已停止自动上传'
    result = cloud.operate('cloud-upload',now['revision'])
    return '存档已上传' if result=='已上传基米存档' else '本机有新变化，请复查'


def finish(session):
    account,start = session
    def valid():
        return enabled() and not saves.running() and identity()==account
    try:
        if not valid() or not ready(start):
            return '同步条件已变化，请手动检查'
        save_status = upload_if_safe(account,start)
    except Exception:
        save_status = '云档未确认，请刷新'
    try:
        if not valid():
            return save_status+' · 战绩未同步'
        deck.engine('sync')
        records = '战绩已同步'
    except Exception:
        records = '战绩未确认，请手动检查'
    return save_status+' · '+records
