"""Preserve Nightreign Steam Input actions when leaving the launcher."""
import os
from pathlib import Path
import subprocess
import sys


def shortcut(env):
    app = env.get('SteamAppId', '')
    if (env.get('XDG_CURRENT_DESKTOP') == 'gamescope'
            and env.get('SteamGamepadUI') == '1'
            and app.isascii() and app.isdecimal() and len(app) == 10
            and 2**31 <= int(app) < 2**32):
        return app


def query(*args):
    return subprocess.check_output(args, text=True, timeout=.5,
                                   stderr=subprocess.DEVNULL).strip()


def owns_game(pid, native):
    proc = Path('/proc') / pid
    return (pid.isdecimal() and (proc / 'comm').read_text().strip() == 'nightreign.exe'
            and (proc / 'root' / native.relative_to('/')).samefile(native))


def attach(native):
    app = shortcut(os.environ)
    if not app:
        return False
    try:
        windows = query('xdotool', 'search', '--onlyvisible', '--class', '^steam_app_2622380$')
        for win in windows.splitlines():
            if not win.isdecimal() or not owns_game(query('xdotool', 'getwindowpid', win), native):
                continue
            prop = ('xprop', '-id', win)
            current = query(*prop, 'STEAM_GAME')
            if current == 'STEAM_GAME(CARDINAL) = 2622380':
                return win
    except (OSError, subprocess.SubprocessError):
        pass  # XWayland or Proton may still be starting.
    return False

def show_game_page():
    # Launching again could start the unmodified game. Leave Continue to the user.
    try:
        subprocess.Popen(['/usr/bin/steam', 'steam://nav/games/details/2622380'],
                         env=dict(os.environ, DISPLAY=':0'),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass  # The same page is available from the Steam library.

def steam_pad_mounts(sys_input=Path('/sys/class/input'), dev_input=Path('/dev/input')):
    '''Hide only Steam's idle virtual Xbox pad inside the game's mount namespace.'''
    if not shortcut(os.environ):
        return []
    try:
        pads = list(sys_input.glob('js[0-9]*'))
        if len(pads) != 1:
            return []
        pad = pads[0]
        device = (pad / 'device').resolve(strict=True)
        if (device.parent != sys_input.parents[1] / 'devices/virtual/input'
                or (device / 'id/vendor').read_text().strip() != '28de'
                or (device / 'id/product').read_text().strip() != '11ff'):
            return []
        event, = device.glob('event[0-9]*')
        nodes = [dev_input / pad.name, dev_input / event.name]
        if all(n.is_char_device() and not n.is_symlink() for n in nodes):
            return [arg for node in nodes for arg in ('--ro-bind', '/dev/null', str(node))]
    except (OSError, ValueError):
        pass
    return []


def resume_existing(window, native):
    if not isinstance(window, str) or not window.isdecimal():
        return
    try:
        subprocess.Popen([sys.executable, '-B', str(Path(__file__).with_name('steam_resume.py')),
                          window, str(native)], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except OSError:
        show_game_page()
