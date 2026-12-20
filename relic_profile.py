"""V15: preserve U14 and restore the relic UI provider in its original position."""
from pathlib import Path
import hashlib
import os
import re
import sys
import tomllib

import deck
import mmv_profile
import saves

PROFILE=deck.ROOT/'batches/V15.me3'
PROVIDER='EldenNR-Abyss.dll'
CORE='NightreignRoguelikeCore.dll'
HASHES={
    PROVIDER:'9dd4b2245a870833bd234cf1d4fd77ef48ee0385a9e7c73bbefc5b3cae48068b',
    'abyss_ui.pak':'210f6c47cfc5fdf86b0443479c3d18db76c8cd47ca286a52dde5d55b4ce9e643',
}

def verify_ui(folder):
    for name,digest in HASHES.items():
        file=folder/name
        if file.is_symlink() or not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
            raise RuntimeError('遗物界面组件缺失或版本变化：'+name)

def compose(base,full):
    original=tomllib.loads(base)['natives']
    names={Path(item['path']).name for item in original}
    if len(original)!=14 or len(names)!=14 or CORE not in names or PROVIDER in names:
        raise RuntimeError('U14 配置不匹配')
    header,*parts=full.split('[[natives]]')
    ordered=[part for part in parts if Path(tomllib.loads(part)['path']).name in names|{PROVIDER}]
    content='[[natives]]'.join([header,*ordered])
    config=tomllib.loads(content)
    other=[x for x in config['natives'] if Path(x['path']).name!=PROVIDER]
    if len(ordered)!=15 or other!=original or config['packages']!=tomllib.loads(base)['packages']:
        raise RuntimeError('V15 只能补回遗物界面，不能替换其它插件或内容包')
    return content

def make():
    base=mmv_profile.make()
    if (deck.ROOT/'batches/U14.me3').read_text()!=base:raise RuntimeError('U14 已变动')
    verify_ui(deck.DATA/'Runtime/Native/Abyss')
    return compose(base,deck.make_profile())

def main(args):
    os.umask(0o077)
    content=make()
    if args==['--prepare']:
        with PROFILE.open('x') as f:f.write(content)
    if PROFILE.is_symlink() or PROFILE.read_text()!=content:sys.exit('V15 配置有变化')
    if args==['--play']:
        if saves.running():sys.exit('请先正常退出游戏')
        saves.read(saves.account()/saves.MOD)
        ini=(deck.DATA/'Runtime/Native/SeamlessCoop/nrsc_settings.ini').read_text('utf-8-sig')
        if re.findall(r'(?mi)^\s*save_file_extension\s*=\s*(\w+)',ini)!=['sixp218']:
            sys.exit('基米存档后缀不匹配')
        os.chdir(deck.ROOT)
        cmd=deck.play_command('H')[:-1]+[PROFILE]
        # Match the original UI's simplified Chinese setting in this game process only.
        os.execve(cmd[0],cmd,dict(os.environ,ELDENNR_UI_LANGUAGE='zh'))
    if args not in ([],['--prepare']):sys.exit('使用 --prepare 或 --play')
    print('V15 校验通过，含肉鸽核心、遗物界面和资源包')

if __name__=='__main__':main(sys.argv[1:])
