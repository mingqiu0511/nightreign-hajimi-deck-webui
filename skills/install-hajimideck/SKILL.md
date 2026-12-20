---
name: install-hajimideck
description: Automated installer, upgrader, and troubleshooter for HajimiDeck WebUI on Steam Deck / SteamOS (works locally on SteamOS or remotely over SSH from Windows/macOS). Use when the user asks to install, deploy, upgrade, verify, roll back, or troubleshoot the Elden Ring Nightreign HajimiMod Steam Deck WebUI adapter.
---

# HajimiDeck WebUI 一键安装与排错技能

本技能用于指导 AI Agent 帮玩家在 **Steam Deck（SteamOS）** 上自动部署、升级、体检和排错 [HajimiDeck WebUI](https://github.com/mingqiu0511/nightreign-hajimi-deck-webui)（《艾尔登法环：黑夜君临》基米包原版界面掌机适配层）。

## 安全与权限红线（必须遵守）

1. **绝不触碰真实存档与原版安装**：不修改 Steam 原版存档、不修改 Windows 原版基米包目录、不在游戏或启动器运行中覆盖文件。
2. **不分发闭源资产**：如检测到玩家尚未准备原版基米包 `WebRoot` 或 `NightreignModLauncher.*.dll`，引导其从官方渠道获取（官网 `https://hajiminr.fun/`），不要自行寻找第三方来路不明的包。
3. **敏感动作先征得同意**：在执行 SSH 远端写入、覆盖安装或 `sudo setcap` 赋权前，先向用户说明将执行的动作并获得确认。
4. **不输出敏感信息**：体检和排错过程中禁止打印账号密文（`account.enc`）、凭据（`session.cred`）、密码、Cookie、Token 或私人存档内容。

---

## 执行流程

### 第一步：确认运行模式与目标 Deck

判断当前运行环境：
- **模式 A（本机就在 Steam Deck / SteamOS 上）**：直接在本地终端操作。
- **模式 B（在 Windows / macOS 电脑上远程帮 Deck 安装）**：
  1. 询问用户的 Steam Deck 局域网 IP 或 SSH 主机名（默认用户为 `deck`，如 `deck@192.168.x.x` 或 `deck@steamdeck`）。
  2. 先做只读连通性测试与运行进程检查：
     ```bash
     ssh -o ConnectTimeout=5 deck@<DECK_HOST> "uname -srm; pgrep -a -i 'nightreign|me3|launch_chrome' || echo NO_GAME_RUNNING"
     ```
  3. **若检测到游戏或启动器正在运行**，暂停安装并提醒用户先退出游戏和启动器。

### 第二步：检查原版基米包与依赖

在 Deck 上只读检查原版文件与运行时是否就绪：

```bash
ls -d ~/HajimiDeck/WebRoot ~/HajimiMod/Launcher/App/WebRoot 2>/dev/null || true
find ~/HajimiDeck ~/HajimiMod -maxdepth 3 \( -name 'NightreignModLauncher.Core.dll' -o -name 'NightreignModLauncher.Infrastructure.dll' \) 2>/dev/null || true
command -v python3 flatpak bwrap xdotool dotnet || true
flatpak info com.google.Chrome >/dev/null 2>&1 && echo "CHROME_OK" || echo "CHROME_MISSING"
```

- **如果缺少原版 `WebRoot` 或两个 `NightreignModLauncher.*.dll`**：
  - 告知用户先从基米包官方渠道下载原版：
    - 官网：https://hajiminr.fun/
    - 夸克网盘：https://pan.quark.cn/s/b1a41865c60c
    - 百度网盘：https://pan.baidu.com/s/1WxP5mXMbZWCha5bA-xWEag （提取码：`83un`）
    - Google Drive：https://drive.google.com/drive/folders/1rLDajwGhypsO4Y_DCvpa3dmyRED7S95s
  - 指导用户将原版 `Launcher/App` 整个目录（含 `WebRoot/`、`Data/`、`LauncherMaintenance/` 及两个 `NightreignModLauncher.*.dll`）拷贝到 Deck 的 `~/HajimiMod/Launcher/App`（或在安装时通过 `HAJIMI_LAUNCHER_ROOT` 指定路径）。
- **如果缺少 Flatpak Chrome**：提示用户可运行 `flatpak install -y flathub com.google.Chrome` 安装。

### 第三步：下载并执行一键安装

向用户确认后，在 Deck 上下载最新 Release 并运行安装器（若 Deck 网络访问 GitHub 较慢，可先在本地电脑下载 `HajimiDeck-WebUI-Release.tar.gz` 再 `scp` 到 Deck 的 `/tmp/`）：

```bash
curl -L -o /tmp/HajimiDeck-WebUI-Release.tar.gz \
  https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/latest/download/HajimiDeck-WebUI-Release.tar.gz \
  && rm -rf /tmp/HajimiDeck-WebUI-Release \
  && tar -xzf /tmp/HajimiDeck-WebUI-Release.tar.gz -C /tmp \
  && cd /tmp/HajimiDeck-WebUI-Release \
  && ./install-steamdeck.sh
```

- 若原版基米包放在自定义目录，在命令前追加 `HAJIMI_LAUNCHER_ROOT=/path/to/Launcher/App`。
- 安装器会自动完成（支持全新 Deck 冷装与原地升级）：
  1. `SHA256SUMS.txt` 完整性校验；
  2. 备份旧版到 `~/HajimiDeck.backup-<时间戳>/` 并生成 `restore.sh`；
  3. 自动部署核心底座模块、4 个开源延迟 DLL 与 `Deck.dll` / `DeckSkin.dll` / `DeckWeb.dll`，复用原版 DLL 与已有的 `lsteamclient_shim.dll`；
  4. 冷装自动复制原版 `Data/` 与 `LauncherMaintenance/update-feed.json`（提取 `feed-public.der`），缺失时自动从官方源安装 `.NET 8` 运行时与 `me3 v0.13.0`，并初始化 Proton 11 映射与 V15/V24 配置；
  5. 写入桌面快捷方式与可执行位，并在结束时运行只读体检。
- 安装完成后清理 `/tmp/HajimiDeck-WebUI-Release` 和 `/tmp/HajimiDeck-WebUI-Release.tar.gz`。

### 第四步：实机体检与验收

运行带延迟探针的 JSON 体检：

```bash
python3 ~/HajimiDeck/webui/doctor.py --json --probe-rpc
```

向用户清晰汇总结果：
- 全部 `PASS`：提醒用户在 Steam 游戏模式中将 `~/HajimiDeck/HajimiSteam.sh` 添加为非 Steam 游戏（若已添加则直接启动），即可使用全手柄界面。
- 若 `lan.compat` 为 `WARN`：说明联机兼容层可选组件状态；如需 EasyTier 局域网联机，引导放入 Linux `easytier-core` / `easytier-cli` 到 `~/HajimiDeck/compat/`，并在用户同意后提示其执行 `sudo setcap cap_net_admin+ep ~/HajimiDeck/compat/easytier-core`。

---

## 常见排错与一键回滚

| 现象 | 排查与处理方式 |
| --- | --- |
| **点「开始游戏」后黑屏或加载较慢** | 正常现象：只要 1 分钟内正常切换到游戏黑屏窗口就是正常的，保持亮屏等待 1–2 分钟即可完成启动；若超过 2 分钟仍未切窗，按 Menu/Start →「终止当前游戏启动」后重试。 |
| **游戏模式打开后手柄没反应** | 检查 `~/HajimiDeck/HajimiSteam.sh` 最后一行是否带 `--gamepad` 且保留了 `LD_PRELOAD` / `SYSTEM_LD_LIBRARY_PATH` 清理；退出启动器重开。 |
| **MOD 页内容 MOD 显示英文 ID** | 检查 `~/HajimiDeck/Data/Mods/library-v1.json` 是否存在；若缺失，从原版基米包 `Data/Mods/library-v1.json` 复制一份过去并刷新界面。 |
| **想回滚到升级前版本** | 运行安装时提示的备份脚本：`~/HajimiDeck.backup-<时间戳>/restore.sh`。 |
| **想临时切回旧 GTK3 界面** | 运行 `~/HajimiDeck/HajimiSteam.sh --gtk`（需原目录保留 `deck.py`）。 |
