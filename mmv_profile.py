"""Standalone ME3 profile for single player, Windows 2.8.1 friend assets only."""
import tomllib
import os
import sys
from pathlib import Path
import re
import deck
import saves

def make():
    full=deck.make_profile()
    if full!=deck.PROFILE.read_text() or deck.readiness():
        raise RuntimeError('请核对当前版本和数据包')
    omit={'custom_drop_fxrs.dll','unlock_wwise_states_nr.dll','NR-PoseRetarget.dll',
          'LilyHook.dll','RevenantFix.dll','NightreignCrashWitness.dll','EldenNR-Abyss.dll',
          'NightreignEmoteWheel.dll','NightreignDeathBox.dll','WardrobePanel.dll'}
    header,*entries=full.split('[[natives]]')
    kept=[entry for entry in entries if Path(tomllib.loads(entry)['path']).name not in omit]
    if len(kept)!=14:raise RuntimeError('排除列表和原版插件不匹配')
    return '[[natives]]'.join([header,*kept])

if __name__=='__main__':
    os.umask(0o077)
    profile=deck.ROOT/'batches/U14.me3'
    content=make()
    if sys.argv[1:]==['--prepare']:
        with profile.open('x') as out:out.write(content)
    if profile.is_symlink() or profile.read_text()!=content:sys.exit('配置有变动')
    if sys.argv[1:]==['--play']:
        if saves.running():sys.exit('游戏已经运行')
        saves.read(saves.account()/saves.MOD)
        ini=(deck.DATA/'Runtime/Native/SeamlessCoop/nrsc_settings.ini').read_text('utf-8-sig')
        if re.findall(r'(?mi)^\s*save_file_extension\s*=\s*(\w+)',ini)!=['sixp218']:
            sys.exit('存档后缀不匹配')
        os.chdir(deck.ROOT)
        args=deck.play_command('H')[:-1]+[profile]
        os.execv(args[0],args)
    elif sys.argv[1:] not in ([],['--prepare']):sys.exit('使用 --prepare 或 --play')
    print('U14 方案校验通过')
