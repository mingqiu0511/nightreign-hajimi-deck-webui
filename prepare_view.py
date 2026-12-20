"""Create only private ME3 selection metadata. Never replace the user's Steam config."""
from deck import STEAM, VIEW

CONFIG = '''"InstallConfigStore"
{
 "Software"
 {
  "Valve"
  {
   "Steam"
   {
    "CompatToolMapping"
    {
     "2622380"
     {
      "name" "proton_11"
      "config" ""
      "priority" "250"
     }
    }
   }
  }
 }
}
'''

def prepare():
    steam=STEAM.parent
    if not (STEAM/'common/Proton 11.0/proton').is_file():
        raise RuntimeError('未找到 Proton 11')
    if VIEW.is_symlink() or (VIEW/'config').is_symlink():
        raise RuntimeError('映射根路径必须是独立目录')
    (VIEW/'config').mkdir(parents=True,exist_ok=True)
    for name in ['steamapps','userdata','appcache','config/loginusers.vdf',
                 'ubuntu12_32','ubuntu12_64','linux64','linux32','steam.sh']:
        src=steam/name
        link=VIEW/name
        if not src.exists():
            continue
        if link.is_symlink() and link.resolve()==src.resolve():
            continue
        link.symlink_to(src)
    cfg=VIEW/'config/config.vdf'
    if not cfg.exists():
        with cfg.open('x') as f:
            f.write(CONFIG)
    if cfg.is_symlink() or cfg.read_text()!=CONFIG:
        raise RuntimeError('本地 Proton 映射有差异，已保留原件')
    print('Proton 11 mapping OK')

if __name__=='__main__':
    prepare()
