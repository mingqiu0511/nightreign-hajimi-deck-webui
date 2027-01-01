'''Select a verified running game in Steam UI; never launch an app.'''
import asyncio
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

SCRIPT = '''(() => {
  const app = 2622380;
  const ui = window.SteamUIStore;
  if (!ui || typeof ui.NavigateToRunningApp !== "function" ||
      typeof ui.SetRunningApp !== "function" ||
      !ui.RunningApps?.some(a => a.appid === app)) return false;
  ui.SetRunningApp(app);
  ui.NavigateToRunningApp();
  return ui.MainRunningAppID === app;
})()'''
VERIFY = '''(() => window.SteamUIStore?.MainRunningAppID === 2622380 &&
  location.pathname.split("/").includes("apprunning"))()'''


def allowed_target(targets):
    rows = [t for t in targets if t.get('type') == 'page' and
            t.get('title') == 'SharedJSContext' and
            urlsplit(t.get('url', '')).netloc == 'steamloopback.host' and
            urlsplit(t.get('url', '')).scheme == 'https']
    if len(rows) != 1:
        return None
    url = rows[0].get('webSocketDebuggerUrl', '')
    return url if re.fullmatch(r'ws://127\.0\.0\.1:8080/devtools/page/[0-9A-Fa-f]+', url) else None


async def resume(valid):
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=2),
                                     trust_env=False) as session:
        async with session.get('http://127.0.0.1:8080/json/list', allow_redirects=False) as response:
            if response.status != 200:
                return False
            url = allowed_target(await response.json(content_type=None))
        if not url or not valid():
            return False
        async with session.ws_connect(url, max_msg_size=100000) as ws:
            async def call(i, expression):
                await ws.send_json(dict(id=i, method='Runtime.evaluate',
                                        params=dict(expression=expression, returnByValue=True)))
                async with asyncio.timeout(.8):
                    while True:
                        reply = await ws.receive_json()
                        if reply.get('id') == i:
                            return reply.get('result', {}).get('result', {}).get('value') is True
            for attempt in range(1, 6):
                if not valid():
                    return False
                if await call(attempt, SCRIPT):
                    for j in range(10, 14):
                        await asyncio.sleep(.25)
                        if not valid():
                            return False
                        if await call(j, VERIFY):
                            return True
                    return False
                await asyncio.sleep(.3)
            return False


def main(window, native):
    import deck_gamescope as gs
    if not window.isdecimal() or not gs.shortcut(os.environ):
        return 2
    def valid():
        return gs.attach(Path(native)) == window
    try:
        if valid() and asyncio.run(asyncio.wait_for(resume(valid), timeout=6)):
            return 0
    except Exception:
        pass
    if valid():
        gs.show_game_page()
    return 1


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
