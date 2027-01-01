<div align="center">

# 黑夜君临 · HajimiDeck WebUI

**《艾尔登法环：黑夜君临》基米包（v2.8.1 / 启动器 1.2.9）的 Steam Deck / SteamOS 原版界面掌机适配层**

[![SteamOS](https://img.shields.io/badge/Platform-SteamOS%20%2F%20Steam%20Deck-1a9fff?logo=steamdeck&logoColor=white)](https://store.steampowered.com/steamdeck)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](https://www.python.org/)
[![.NET](https://img.shields.io/badge/.NET-8.0-512bd4?logo=dotnet&logoColor=white)](https://dotnet.microsoft.com/)
[![RPC Coverage](https://img.shields.io/badge/RPC%20Matrix-181%20Full%20%2B%2013%20Safe-d9b574)](./webui/COMPAT-MATRIX.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

*不改动原版前端代码 · 纯掌机全手柄体验 · 零闭源资产分发 · 一键安装 / 体检 / 回滚*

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

## 界面预览（1280×800 掌机视图）

| 首页与 32px 暗黑金底栏 | MOD 列表与参数调节 |
| :---: | :---: |
| ![首页预览](./docs/screenshots/01-home.png) | ![MOD 页预览](./docs/screenshots/02-mods.png) |
| **掌机屏幕虚拟键盘（支持 B 键取消回滚）** | **Steam Deck 快捷菜单（Menu 键呼出）** |
| ![虚拟键盘预览](./docs/screenshots/03-vkbd.png) | ![快捷菜单预览](./docs/screenshots/04-quick-menu.png) |

---

## 核心特性

- **原版界面像素级承载**：在 Steam Deck 游戏模式（`1280×800`）下通过 Flatpak Google Chrome `--app` 全屏运行原版 `WebRoot`，零修改原版页面代码，完整保留首页、MOD、皮肤、联机、战绩、社区、公告、百科、赞助、日志、设置与更新等全部页面。
- **纯掌机手柄交互引擎**：内置 `evdev -> SSE` 单源手柄通道与 2D 空间导航，支持联机房与聊天栏上下分栏隔离、两级房间卡聚焦、顶栏一键直达、掌机快捷菜单与自带取消回滚的屏幕虚拟键盘，底部 `32px` 暗黑羊皮金提示栏严格避让主界面与聊天输入框。
- **常驻 `.NET 8` 隔离桥接**：直接复用玩家本地的原版 `NightreignModLauncher.Core` / `Infrastructure` 程序集，支持账号登录、战绩查看与同步、云存档核对、MOD 配置安全读写（强制守护 `sixp218` 存档后缀）、皮肤衣柜、Steam 好友房与 EasyTier LAN 兼容层；通过 `bwrap` 只读挂载隔离游戏与皮肤目录。
- **安全与工程化交付**：本地服务严格绑定 `127.0.0.1`、代理禁用重定向防 SSRF、内置 59 项后端单元测试、300 条 RPC 兼容矩阵与一键体检工具 `doctor.py`，升级自动备份并生成 `restore.sh` 一键回滚。

---

## 工作原理与架构

```mermaid
flowchart LR
    subgraph Deck["Steam Deck 游戏模式 1280x800"]
        Chrome["Flatpak Chrome 全屏承载原版 WebRoot"]
        Inject["4 个轻量注入件: bridge / gamepad / keyboard / css"]
        Pad["Steam Deck 手柄 Linux evdev"]
    end

    subgraph Host["本地回环宿主 127.0.0.1:18765"]
        Server["webui/server.py 静态托管 / RPC / SSE / 安全代理"]
        Bridge["webui/bridge.py 缓存 / 权限校验 / MOD 与存储"]
        Lan["webui/lan_compat.py ESR 房间码 / EasyTier / bwrap"]
    end

    subgraph Worker["隔离运行时 /run/user/uid"]
        DotNet["常驻 .NET 8 DeckWeb Worker 调用本地原版 DLL"]
        Bwrap["bwrap 只读挂载 游戏进程 / 皮肤 / sixp218 存档"]
    end

    Pad --> Server
    Server --> Inject
    Inject <--> Chrome
    Chrome --> Server
    Server --> Bridge
    Bridge <--> DotNet
    Bridge --> Lan
    Lan --> Bwrap
```

---

## 完整安装与部署教程

### 方式一：让 AI Agent 帮你全自动安装（最省心，推荐小白）

如果你不想自己敲命令，本仓库内置了标准 **Agent Skill**：[`skills/install-hajimideck/SKILL.md`](./skills/install-hajimideck/SKILL.md)，兼容 **Antigravity、Claude Code、Codex、Cursor、Gemini CLI**。

- **零配置一句话安装**：打开你的 AI Agent（在 Deck 本机跑，或在 Windows / Mac 电脑上通过 SSH 远程连 Deck 都可以），直接把下面这句话发给它：
  > 帮我按照 https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/blob/main/skills/install-hajimideck/SKILL.md 把 HajimiDeck WebUI 安装到我的 Steam Deck 上并做完体检。
- **安装为本地常驻 Skill**：把仓库里的 `skills/install-hajimideck/` 目录复制到你所用 Agent 的技能目录：
  - Antigravity：`~/.gemini/config/skills/install-hajimideck/`
  - Claude Code：`~/.claude/skills/install-hajimideck/`
  - Codex：`~/.codex/skills/install-hajimideck/`
  - Cursor：`~/.cursor/skills/install-hajimideck/`
  
  复制后以后直接对 Agent 说「帮我安装 / 升级 / 排查 Steam Deck 基米包」就会自动触发全流程（检查进程 → 核对原版文件 → 拉取最新 Release 校验安装并备份 → 跑 `doctor.py` 体检 → 排错指导）。

---

### 方式二：小白推荐 —— 双击图形入口或一条命令交互安装（Steam Deck 桌面模式）

#### 第 1 步：准备原版基米包（2.8.1）与游戏
1. 在 Steam Deck **内盘**安装正版《艾尔登法环：黑夜君临》，在 Steam 库「工具」中安装 **Proton 11.0**，并至少启动过一次原版游戏进入主菜单再退出。
2. 从上方官方链接下载 **2.8.1 原版基米包**并解压，放到 Deck 任意常见位置即可（主文件夹 `~/HajimiMod`、桌面、下载目录或 SD 卡都可以，安装向导会自动搜索，找不到也能弹窗点选文件夹）。
   > 如果你的 Deck 之前已经部署过旧版 `~/HajimiDeck`，安装脚本会自动识别并原地升级，无需重新拷贝。

#### 第 2 步：运行一键中文交互式安装向导（两种方式任选其一）

**方法 A：双击直接安装（零命令，推荐）**
1. 在 Steam Deck 桌面模式浏览器点击下载：[Install-HajimiDeck.desktop（一键安装入口）](https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases/latest/download/Install-HajimiDeck.desktop)。
2. 打开下载目录，直接**双击** `Install-HajimiDeck.desktop`（显示名称为 **一键安装 HajimiDeck WebUI**）。
3. 首次双击时 SteamOS/KDE 会弹出安全确认提示，点**「继续 / Continue」**即可自动弹出终端进入中文安装向导，按提示一路回车完成（装完后按回车关闭窗口）。

**方法 B：在 Konsole 终端粘贴 1 句命令（国内直连加速）**
在 Steam Deck 桌面模式打开 **Konsole** 终端，直接粘贴运行：

```bash
bash <(curl -fsSL https://cdn.jsdelivr.net/gh/mingqiu0511/nightreign-hajimi-deck-webui@main/setup.sh)
```

> 也可以手动到 [Releases 页面](https://github.com/mingqiu0511/nightreign-hajimi-deck-webui/releases) 下载 `HajimiDeck-WebUI-Release.tar.gz`（或 `.zip`）后解压，双击里面的 `Install-HajimiDeck.desktop` 或在终端运行 `./install-steamdeck.sh`（自动化/静默调用可加 `-y` / `--non-interactive`）。

安装脚本会自动完成（支持全新 Steam Deck 一键冷装与旧版原地升级）：
1. 校验 `SHA256SUMS.txt` 文件完整性（跳过校验可加 `--skip-verify`，离线跳过运行时下载可加 `--skip-runtime`）；
2. 自动宽搜原版基米包（覆盖 `~/HajimiMod`、桌面、下载目录与 SD 卡），没找到时支持**直接把文件夹拖进终端**或弹出 **KDE 图形文件夹选择框**，并提前拦截不兼容的 2.8.2 测试包；
3. 升级前自动备份旧版到 `~/HajimiDeck.backup-<时间戳>/` 并生成 `restore.sh`，同时保留已有的 `lsteamclient_shim.dll`、存档与账号数据；
4. 自动部署核心底座模块、4 个开源延迟加载插件（`wheel_delay.c` 编译产物）、`Deck.dll` / `DeckSkin.dll` / `DeckWeb.dll`，并在缺失时自动安装 `.NET 8` 运行时与 `me3 v0.13.0`（失败时明确提示影响并支持重试或临时 HTTP 代理），交互模式下也可一键补装 Flatpak Chrome；
5. 自动初始化 Proton 11 映射与 V15 / V24 模组配置，主动检测游戏是否误装在 SD 卡或缺少 Proton 11 / 前缀初始化，末尾运行只读体检并输出待办清单。
6. 安装完成后内置自动更新功能：启动时自动检查 GitHub 最新版本（遇到 `api.github.com` 限流时自动回退网页解析），也可随时按 **Menu/Start → 检查掌机启动器更新** 一键升级。

#### 第 3 步：添加到 Steam 游戏模式
1. 在桌面模式打开 Steam → 左下角「添加游戏」→「添加非 Steam 游戏」。
2. 浏览选择 `/home/deck/HajimiDeck/HajimiSteam.sh`（或从应用列表勾选 **HajimiDeck WebUI**）。
3. 切回游戏模式即可直接启动，享受 `1280×800` 全手柄原版界面。

> [!NOTE]
> **关于游戏启动加载时间**：由于掌机端需要通过 ME3 加载完整 2.8.1 整合包与 24 个原生插件，启动加载会比原版慢一些。点击「开始游戏」后，**只要 1 分钟内正常切换到游戏黑屏窗口就是正常的**，之后保持屏幕点亮继续等待 **1–2 分钟** 即可完成启动进入主菜单。如遇偶发卡在启动器「等待游戏窗口」超过 2 分钟未切窗，可直接按 **Menu/Start → 终止当前游戏启动** 后重新点击启动。

#### 第 4 步（可选）：配置 EasyTier 局域网联机
如果你只需要单人游玩或 **Steam 好友房联机**，可跳过本步。如需使用基米包专属 EasyTier 局域网联机：
1. 将匹配 `x86_64` Linux 的 `easytier-core` 和 `easytier-cli` 放入 `~/HajimiDeck/compat/`，并确保 `ESL/` 与 `Network/` 依赖齐全；
2. 授予可执行与 TUN 权限：
   ```bash
   chmod +x ~/HajimiDeck/compat/easytier-core ~/HajimiDeck/compat/easytier-cli
   sudo setcap cap_net_admin+ep ~/HajimiDeck/compat/easytier-core
   ```

---

## 常用运维、体检与回滚命令

```bash
# 自定义原版基米包路径或安装目录
HAJIMI_LAUNCHER_ROOT=/path/to/Launcher/App HAJIMI_DECK_DIR=~/HajimiDeck ./install-steamdeck.sh

# 一键环境体检 + 本地 RPC 延迟探针
python3 ~/HajimiDeck/webui/doctor.py --probe-rpc

# 一键收集脱敏排障日志（也可在启动器按 Menu/Start → 导出排障日志）
python3 ~/HajimiDeck/webui/collect_logs.py

# 一键回滚到升级前的版本（路径在安装日志中会提示）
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
| **Menu（Start）** | 打开 Steam Deck 快捷菜单（首页 / 账号 / 好友私信 / 站内信 / 导出排障日志 / 刷新界面 / 退出启动器） |

---

## 常见问题排查（FAQ）

| 现象 | 原因与解决方法 |
| --- | --- |
| **点「开始游戏」后黑屏或加载很慢** | 正常现象。只要 **1 分钟内**正常切换到游戏黑屏窗口，就说明已在加载整合包与 24 个插件，保持屏幕点亮等待 **1–2 分钟** 即可进入游戏。若停在启动器界面「等待游戏窗口」超过 2 分钟仍未切窗，按 **Menu/Start → 终止当前游戏启动** 后重开即可。 |
| **游戏模式打开后手柄没反应** | 确认使用的是本仓库最新版 `HajimiSteam.sh`（末尾必须带 `--gamepad` 且保留 `LD_PRELOAD` / `SYSTEM_LD_LIBRARY_PATH` 清理），退出启动器重开即可。 |
| **MOD 页内容 MOD 显示英文 ID** | 检查 Deck 上是否存在 `~/HajimiDeck/Data/Mods/library-v1.json`。若缺失，从原版基米包的 `Data/Mods/library-v1.json` 复制一份过去，按 **Menu → 刷新启动器界面** 即可显示中文名。 |
| **联机页怎么进右侧聊天栏 / 怎么点头像** | 在房间列表右列按 **方向键右** 即可切入聊天栏，按 **方向键左** 切回房间；点房间内玩家头像需先选中房间卡片按 **A** 进入内部再选头像；顶栏账号头像可按 **View** 键、页面顶部按 **上**、或按 **Menu → 账号 / 个人中心**。 |
| **想卸载或回滚旧版** | 运行升级时自动生成的 `~/HajimiDeck.backup-<时间戳>/restore.sh` 即可无损恢复。 |

---

## 300 条 RPC 兼容度与技术文档

本适配层基于原版 `launcher.js` 枚举的全部 **300 条** RPC 命令逐条审计：

| 分类 | 数量 | 说明 |
| --- | ---: | --- |
| **已完整实现** | **181** | Deck 本地实现或常驻 `.NET 8` Worker 调用原版服务 |
| **安全降级 / 只读** | **13** | 离线或条件型接口返回安全默认，不破坏界面或本地存档 |
| **Windows 专属不适用** | **106** | Windows 文件选择器、桌面运维或后台运营接口 |
| **合计** | **300** | 详见 [webui/COMPAT-MATRIX.md](./webui/COMPAT-MATRIX.md) |

更多文档：
- [AI Agent 自动安装技能 (SKILL.md)](./skills/install-hajimideck/SKILL.md)
- [前后端通信契约 (CONTRACT.md)](./webui/CONTRACT.md)
- [作者评审与技术交接文档 (AUTHOR-HANDOFF.md)](./webui/AUTHOR-HANDOFF.md)
- [300 条 RPC 兼容矩阵 (COMPAT-MATRIX.md)](./webui/COMPAT-MATRIX.md)

---

## 从源码构建与开发测试

```bash
# 1. 编译 .NET 8 DeckWeb Worker（需指向本地原版 Launcher/App 目录）
dotnet build webui/DeckWeb.csproj -c Release -p:Launcher=/path/to/Launcher/App

# 2. 运行全量后端单元测试（59 项）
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
