# HajimiDeck 原版 UI 复刻 · 前后端通信契约

本目录 `webui/` 用于在 Steam Deck（`1280×800`）上直接承载 Windows 原版基米包启动器前端 `WebRoot`，做到：
- 原版全部页面完整保留、UI 像素级与原版一致；
- 操作逻辑完整适配 Steam Deck 手柄；
- 原有 GTK3 入口（`deck.py` / `launcher.py`）完整保留作为回退退路，不被破坏。

## 1. HTTP 路由（绑定 `127.0.0.1:<port>`）

| 路径 | 方法 | 说明 |
| --- | --- | --- |
| `/` | `GET` | 读取原版 `WebRoot/index.html`，做两处注入：<br>1. 在 `<head>` 首位注入 `<script src="/__deck__/deck-bridge.js"></script>`；<br>2. 在 `</body>` 前注入 `<link rel="stylesheet" href="/__deck__/deck-override.css">`、`<script src="/__deck__/deck-keyboard.js"></script>`、`<script src="/__deck__/deck-gamepad.js"></script>`；<br>3. 放宽 `<meta http-equiv="Content-Security-Policy">` 以允许同源 `/__deck__/*`、`/assets/*`、`/__theme__/*`、`/__skinshow__/*`、`http://127.0.0.1:*` 及原有公网 API。 |
| `/assets/*` | `GET` | 静态托管原版 `WebRoot/assets/*`（正确设置 `.js`/`.css`/`.webp`/`.woff2`/`.svg`/`.json`/`.png`/`.mp4` MIME 类型）。 |
| `/__deck__/*` | `GET` | 静态托管 `webui/static/*`（前端桥接、去赞助样式、手柄导航、虚拟键盘）。 |
| `/__theme__/*` | `GET` | 映射本机主题目录（替代原版 `https://theme.nightreign.local/`）。 |
| `/__skinshow__/*` | `GET` | 映射本机皮肤预览媒体目录（替代原版 `https://skinshow.nightreign.local/`）。 |
| `/__deck__/rpc` | `POST` | 前端 `chrome.webview.postMessage` 的统一 RPC 入口。请求体 JSON：`{"version":1,"id":"<uuid>","command":"<cmd>","payload":{...}}`；响应体 JSON：`{"id":"<uuid>","ok":true,"data":...}` 或 `{"id":"<uuid>","ok":false,"error":{"code":"...","message":"..."}}`。 |
| `/__deck__/events` | `GET` | Server-Sent Events (`text/event-stream`) 推送通道。每条事件为 `data: {"event":"<name>","data":{...}}\n\n`。至少支持：<br>- 原版事件：`window.stateChanged`, `window.zoomChanged`, `window.active`, `window.covered`, `run.changed`, `ingame.opened`<br>- 掌机手柄事件：`deck.gamepad`（`{"cmd":"up"|"down"|"left"|"right"|"confirm"|"back"|"x"|"y"|"lb"|"rb"|"lt"|"rt"|"start"|"select"|"r_up"|"r_down","repeat":false}`） |
| `/__deck__/health` | `GET` | 返回 `{"ok":true,"mode":"steamdeck"|"windows-preview","webroot":"..."}`。 |

## 2. 路径解析与预览模式

后端 `webui/server.py` 需支持命令行参数：
- `--webroot <dir>`：原版 `WebRoot` 目录（默认自动查找：`~/HajimiDeck/WebRoot` → `D:\HajimiMod\Launcher\App\WebRoot`）；
- `--port <int>`：监听端口（默认 `0` 随机端口或指定端口如 `18765`）；
- `--host 127.0.0.1`：仅监听本机回环；
- `--preview`：在 Windows 开发机上允许以只读/安全预览模式启动，便于本地 Chrome/浏览器联调 UI 与手柄逻辑（不触发真实游戏启动和写档）。

## 3. 职责边界

- **后端（GPT 负责）**：`webui/server.py`、`webui/bridge.py`、`webui/launch_chrome.py`、必要的 `.NET` 桥接扩展（复用 `NightreignModLauncher.Core` / `Infrastructure` 与 `hajimi-deck` 现有 `deck.py` / `cloud.py` / `autosync.py` / `lowvram.py` / `deck_skins.py` / `deck_friends.py` / `deck_update.py` / `saves.py` / `deck_input.py`）以及 `webui/test_webui_backend.py`。
- **前端（Antigravity 负责）**：`webui/static/deck-bridge.js`、`webui/static/deck-override.css`、`webui/static/deck-keyboard.js`、`webui/static/deck-gamepad.js`。
