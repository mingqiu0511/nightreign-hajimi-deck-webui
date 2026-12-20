<div align="center">

# HajimiDeck WebUI

**《艾尔登法环：黑夜君临》基米包（v2.8.1 / 启动器 1.2.9）的 Steam Deck / SteamOS 原版界面掌机适配层**

[![SteamOS](https://img.shields.io/badge/Platform-SteamOS%20%2F%20Steam%20Deck-1a9fff?logo=steamdeck&logoColor=white)](https://store.steampowered.com/steamdeck)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![.NET](https://img.shields.io/badge/.NET-8.0-512bd4?logo=dotnet&logoColor=white)](https://dotnet.microsoft.com/)
[![RPC Coverage](https://img.shields.io/badge/RPC%20Matrix-176%20Full%20%2B%2013%20Safe-d9b574)](./webui/COMPAT-MATRIX.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

*不改动原版前端代码 · 纯掌机全手柄体验 · 零闭源资产分发 · 一键安装/体检/回滚*

</div>

---

## 声明与原版基米包下载

> [!IMPORTANT]
> 本项目**已获基米包原作者同意开源**，仅包含 SteamOS 掌机适配壳子源码与安装脚本，**完全不包含**原版 `WebRoot`、`NightreignModLauncher.*.dll`、皮肤、MOD、存档或账号凭据等任何闭源/版权资产。使用前请先从官方渠道获取原版基米包。

### 原版基米包官方下载

| 渠道 | 链接 | 备注 |
| --- | --- | --- |
| **官方网站** | https://hajiminr.fun/ | 官方主页与公告入口 |
| **夸克网盘** | https://pan.quark.cn/s/b1a41865c60c | 完整包、更新补丁 |
| **百度网盘** | https://pan.baidu.com/s/1WxP5mXMbZWCha5bA-xWEag | 提取码：`83un`（完整包、更新补丁） |
| **Google Drive** | https://drive.google.com/drive/folders/1rLDajwGhypsO4Y_DCvpa3dmyRED7S95s | 完整包、更新补丁 |

---

## 核心特性

- **原版界面像素级承载**：在 Steam Deck 游戏模式（`1280×800`）下通过 Flatpak Google Chrome `--app` 全屏运行原版 `WebRoot`，零修改原版页面代码，完整保留首页、MOD、皮肤、联机、战绩、社区、公告、百科、赞助、日志、设置与更新等全部页面。
- **纯掌机手柄交互引擎**：内置 `evdev → SSE` 单源手柄通道与 2D 空间导航，支持联机房与聊天栏分栏隔离、两级房间卡聚焦、顶栏一键直达、掌机快捷菜单与自带取消回滚的屏幕虚拟键盘，底部 `32px` 暗黑羊皮金提示栏严格避让主界面与聊天输入框。
- **常驻 `.NET 8` 隔离桥接**：直接复用玩家本地的原版 `NightreignModLauncher.Core` / `Infrastructure` 程序集，支持账号登录、战绩查看与同步、云存档核对、MOD 配置安全读写（强制守护 `sixp218` 存档后缀）、皮肤衣柜、Steam 好友房与 EasyTier LAN 兼容层；通过 `bwrap` 只读挂载隔离游戏与皮肤目录。
- **安全与工程化交付**：本地服务严格绑定 `127.0.0.1`、代理禁用重定向防 SSRF、内置 58 项后端单元测试、300 条 RPC 兼容矩阵与一键体检工具 `doctor.py`，升级自动备份并生成 `restore.sh` 一键回滚。

---

## 工作原理与架构

```mermaid
flowchart LR
    subgraph Deck["Steam Deck 游戏模式 (1280x800)"]
        Chrome["Flatpak Chrome --app<br/>承载原版 WebRoot"]
        Inject["4 个轻量注入件<br/>deck-bridge.js / deck-gamepad.js<br/>deck-keyboard.js / deck-override.css"]
        Pad["Steam Deck 手柄<br/>Linux evdev"]
    end

    subgraph Host["本地回环宿主 (127.0.0.1:18765)"]
        Server["webui/server.py<br/>HTTP 静态托管 / RPC / SSE / 安全代理"]
        Bridge["webui/bridge.py<br/>缓存 / 权限校验 / MOD 与存储操作"]
        Lan["webui/lan_compat.py<br/>ESR 房间码 / EasyTier / bwrap 隔离"]
    end

    subgraph Worker["隔离运行时 (/run/user/&lt;uid&gt;)"]
        DotNet["常驻 .NET 8 DeckWeb Worker<br/>调用本地原版 Core / Infrastructure DLL"]
        Bwrap["bwrap 只读挂载<br/>游戏进程 / 皮肤衣柜 / sixp218 存档"]
    end

    Pad -- "evdev 事件" --> Server
    Server -- "SSE 推送 + RPC 响应" --> Inject
    Inject <--> Chrome
    Chrome -- "POST /__deck__/rpc" --> Server
    Server --> Bridge
    Bridge <--> DotNet
    Bridge --> Lan
    Lan --> Bwrap
```

---

## 一键部署指南（Steam Deck）

### 方式一：让 AI Agent 帮你全自动安装（最省心）

如果你觉得敲命令行太麻烦，本仓库内置了标准 **Agent Skill**（[`skills/install-hajimideck/SKILL.md`](./skills/install-hajimideck/SKILL.md)），兼容 **Antigravity / Claude Code / Codex / Cursor / Gemini CLI**：

- **最简单用法**：直接打开你的 AI Agent，把下面这句话发给它即可（支持在 Deck 本机运行，也支持在 Windows/Mac 电脑上通过 SSH 远程帮 Deck 安装）：
  > 帮我按照 https://github.com/mingqiu0511/hajimi-deck-webui/blob/main/skills/install-hajimideck/SKILL.md 把 HajimiDeck WebUI 安装到我的 Steam Deck 上并做完体检。
- **安装为本地 Skill**：将 `skills/install-hajimideck/` 复制到你所用 Agent 的 skills 目录（如 `~/.gemini/config/skills/`、`~/.claude/skills/`、`~/.codex/skills/`），之后直接说「帮我安装/升级 Steam Deck 基米包」即可自动触发。

### 方式二：手动一条命令安装

#### 前置条件
1. Steam Deck 已安装正版《艾尔登法环：黑夜君临》并初始化过 Proton 前缀。
2. 已从上方官方链接下载原版基米包，并将原版 `Launcher/App` 目录（含 `WebRoot/` 与 `NightreignModLauncher.*.dll`）放到 Deck 的 `~/HajimiMod/Launcher/App`（或已有 `~/HajimiDeck/WebRoot`）。
3. SteamOS 系统已安装 Flatpak Google Chrome（`com.google.Chrome`）、Python 3.10+、.NET 8 运行时与 `bwrap`；如需 EasyTier 局域网联机，将对应架构的 `easytier-core` 与 `easytier-cli` 放入 `~/HajimiDeck/compat/`。

### 一条命令安装（推荐）

从本仓库 [Releases](https://github.com/mingqiu0511/hajimi-deck-webui/releases) 下载最新的 `HajimiDeck-WebUI-Release.tar.gz`，在 Steam Deck 桌面模式的 Konsole 执行：

```bash
tar -xzf HajimiDeck-WebUI-Release.tar.gz && cd HajimiDeck-WebUI-Release && ./install-steamdeck.sh
```

> 或直接在线拉取最新 Release 一键安装：
> ```bash
> curl -L -o /tmp/HajimiDeck-WebUI-Release.tar.gz https://github.com/mingqiu0511/hajimi-deck-webui/releases/latest/download/HajimiDeck-WebUI-Release.tar.gz \
>   && tar -xzf /tmp/HajimiDeck-WebUI-Release.tar.gz -C /tmp \
>   && cd /tmp/HajimiDeck-WebUI-Release && ./install-steamdeck.sh
> ```

安装脚本会自动完成：
1. 校验 `SHA256SUMS.txt` 文件完整性（跳过校验可加 `--skip-verify`）；
2. 自动探测原版 `WebRoot` 与原版 DLL（支持原地升级自动复用已有 `webui/app/` 中的新版 DLL）；
3. 升级前完整备份旧版本到 `~/HajimiDeck.backup-<时间戳>/` 并生成 `restore.sh`，同时保留已有的 `lsteamclient_shim.dll`；
4. 写入桌面快捷方式与可执行位，并在末尾自动运行 `python3 ~/HajimiDeck/webui/doctor.py` 输出体检结果。

### 常用环境变量与运维命令

```bash
# 自定义原版基米包路径或安装目录
HAJIMI_LAUNCHER_ROOT=/path/to/Launcher/App HAJIMI_DECK_DIR=~/HajimiDeck ./install-steamdeck.sh

# 一键环境体检 + 本地 RPC 延迟探针
python3 ~/HajimiDeck/webui/doctor.py --probe-rpc

# 一键回滚到升级前的版本
~/HajimiDeck.backup-<时间戳>/restore.sh

# 临时回退到旧版 GTK3 界面（若目录中保留了 deck.py）
~/HajimiDeck/HajimiSteam.sh --gtk
```

---

## Steam Deck 手柄按键说明

| 按键 | 功能 |
| --- | --- |
| **方向键 / 左摇杆** | 2D 空间导航（联机页房间列表与聊天栏上下分栏隔离，左右键跨栏切换；页面顶部按「上」可直达顶栏头像） |
| **A** | 确认 / 切换开关 / 打开文本输入框虚拟键盘 / 进入联机房间卡片内部 |
| **B** | 关闭虚拟键盘（自动回滚未提交输入）/ 关闭菜单与弹窗 / 退出房间卡片 / 返回首页 |
| **X** | 页面安全快捷动作（检查配置、检查联机、备份等） |
| **Y** | 刷新当前页 / 检查更新 |
| **LB / RB** | 切换顶栏主导航页 |
| **LT / RT** | 切换页内子标签或快速翻屏 |
| **右摇杆** | 平滑上下滚动当前内容区 |
| **View（Select）** | 一键跳转顶栏（账号头像、好友、站内信），再按返回正文 |
| **Menu（Start）** | 打开 Steam Deck 快捷菜单（首页 / 账号 / 好友私信 / 站内信 / 刷新界面 / 退出启动器） |

---

## 300 条 RPC 兼容度与技术文档

本适配层基于原版 `launcher.js` 枚举的全部 **300 条** RPC 命令逐条审计：

| 分类 | 数量 | 说明 |
| --- | ---: | --- |
| **已完整实现** | **176** | Deck 本地实现或常驻 `.NET 8` Worker 调用原版服务 |
| **安全降级 / 只读** | **13** | 离线或条件型接口返回安全默认，不破坏界面或本地存档 |
| **Windows 专属不适用** | **111** | Windows 文件选择器、桌面运维或后台运营接口 |
| **合计** | **300** | 详见 [webui/COMPAT-MATRIX.md](./webui/COMPAT-MATRIX.md) |

更多文档：
- [前后端通信契约 (CONTRACT.md)](./webui/CONTRACT.md)
- [作者评审与技术交接文档 (AUTHOR-HANDOFF.md)](./webui/AUTHOR-HANDOFF.md)
- [300 条 RPC 兼容矩阵 (COMPAT-MATRIX.md)](./webui/COMPAT-MATRIX.md)

---

## 从源码构建与开发测试

```bash
# 1. 编译 .NET 8 DeckWeb Worker（需指向本地原版 Launcher/App 目录）
dotnet build webui/DeckWeb.csproj -c Release -p:Launcher=/path/to/Launcher/App

# 2. 运行全量后端单元测试（58 项）
python3 -m unittest -v webui/test_webui_backend.py

# 3. Windows 开发机安全预览模式（不写游戏目录和真实存档）
python3 webui/server.py --preview --port 18765

# 4. 生成干净的一键发行包（自动过滤敏感文件并写入 SHA256SUMS.txt 与 Linux 权限）
python3 webui/build_release.py
```

---

## 致谢与协作说明

- 特别感谢**基米包原作者**打造如此优秀的《黑夜君临》整合包并慷慨允许本掌机适配层开源发布。
- 本项目前端适配层（`webui/static/*`）由 **Gemini Neon** 完成，后端桥接、`.NET` Worker 与一键打包部署体系由 **GPT Astra 6.3** 完成。
- 开源协议遵循 [MIT License](./LICENSE)。
