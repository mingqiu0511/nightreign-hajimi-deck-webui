"""Keep the vault key sealed to the current SteamOS user, outside the login form."""
import os
import secrets
import subprocess
import fcntl

def crypt(verb,data):
    p=subprocess.run(['/usr/bin/systemd-creds','--user','--name=hajimi-deck-v1',verb,'-','-'],
                     input=data,capture_output=True,timeout=20)
    if p.returncode or not p.stdout:
        raise RuntimeError('SteamOS 无法解锁本机凭据，登录数据未改动')
    return p.stdout

def get(root,create=False):
    path=root/'session.cred'
    with (root/'.credential.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not path.exists():
            if not create or (root/'account.enc').exists():
                raise RuntimeError('未找到当前 SteamOS 用户的加密凭据')
            key=secrets.token_hex(32).encode()
            sealed=crypt('encrypt',key)
            if crypt('decrypt',sealed)!=key:raise RuntimeError('SteamOS 凭据校验失败')
            with path.open('xb') as stream:
                os.fchmod(stream.fileno(),0o600)
                stream.write(sealed)
                stream.flush()
                os.fsync(stream.fileno())
        if path.is_symlink() or path.stat().st_uid!=os.getuid():
            raise RuntimeError('凭据所有者不匹配')
        value=crypt('decrypt',path.read_bytes())
        if len(value)!=64 or any(x not in b'0123456789abcdef' for x in value):
            raise RuntimeError('凭据校验失败')
        return value.decode('ascii')
