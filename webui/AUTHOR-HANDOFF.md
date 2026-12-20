# HajimiDeck WebUI 作者评审交接

## 目标与边界

发行包在 Steam Deck 上直接承载原版 `WebRoot`，通过本地回环 HTTP 服务提供页面资源，并把桌面桥接能力接入 Python RPC 与 SSE 后端。`webui/static/` 只包含掌机适配所需的注入脚本和样式。发行包不包含账号密文、真实存档、日志、缓存或原版商业程序集。

## 运行架构

`webui/server.py` 使用 Python 标准库 `ThreadingHTTPServer` 提供页面、资源、RPC、事件流和健康检查。`webui/bridge.py` 负责窗口、启动、MOD、皮肤、存档、账号、联机、日志、主题、设置和存储命令。Linux 实机使用常驻 `.NET DeckWeb` worker 处理原版组件，Python 侧对高频只读查询做短 TTL 缓存，并在服务启动后异步预热。

页面加载时由服务端注入 `deck-bridge.js`、`deck-override.css`、`deck-keyboard.js` 和 `deck-gamepad.js`。这些脚本保持原版 React 页面调用方式，提供全手柄空间导航、虚拟键盘、窗口缩放和暗黑羊皮金底栏，前端无需改写原版页面代码。

## 联机方案

Steam 好友房通过原版 `LobbyService` 处理房间、席位、聊天、加入进度、踢人和房主转移。Steam 房启动游戏时继续走 Steam API 与 `nrsc.dll`。

基米包专属 LAN 兼容层位于 `webui/lan_compat.py`。它维护 ESR 房间码、EasyTier 生命周期、虚拟 IP、对等节点、中继探测和隔离目录内的 `custom_broadcasts.txt`。LAN 启动环境准备隔离的 `ESL` 文件、Goldberg 配置和 `WINEDLLOVERRIDES`，用于绕开 Proton 内置 `lsteamclient.dll` 对 `Steam_TerminateGameConnection` 的兼容问题。`webui/compat/lsteamclient_shim.c` 是必要时使用的兜底代理源码。

发行包不伪造 EasyTier 二进制。Deck 部署需要把匹配架构的 `easytier-core` 和 `easytier-cli` 放入 `~/HajimiDeck/compat/`，并按系统策略配置 TUN 权限。缺件时后端返回可读诊断，不让页面崩溃。

## 安装与回退

在解压目录运行 `install-steamdeck.sh`。脚本检查原版 `WebRoot`、`NightreignModLauncher.Core.dll`、`NightreignModLauncher.Infrastructure.dll`、`bwrap`、Flatpak Chrome、.NET 和 EasyTier，并在升级前备份已有入口。WebUI 入口是 `HajimiSteam.sh`，旧 GTK3 入口通过 `HajimiSteam.sh --gtk` 保留。恢复旧入口时使用安装脚本提示的备份目录。

## 一键体检

在发行包根目录运行

```bash
python3 webui/doctor.py
python3 webui/doctor.py --json
python3 webui/doctor.py --preview --json
python3 webui/doctor.py --probe-rpc
```

体检覆盖 Python 模块、原版 WebRoot、Deck 注入件、SteamOS 依赖、游戏路径、`sixp218` 存档后缀、ESL 与 EasyTier 组件、TUN 能力和三个本地只读 RPC 的延迟。全部检查为 PASS 或 WARN 时退出码为 0，存在 FAIL 时退出码为 1。体检不会打印账号密文、密钥、密码、令牌、存档内容或日志内容。

## 300 条 RPC 兼容矩阵统计

矩阵由 `generate_compat_matrix.py` 从原版 `launcher.js` 的 O 枚举生成。当前统计为已完整实现 181 条，安全降级或只读 13 条，Windows 专属不适用 106 条，合计 300 条。账号好友、私信、站内信、大厅社交、皮肤下载与管理以及评分问卷接口在预览路径使用内存模拟数据，实机路径通过常驻 `DeckWeb` worker 或暂存槽位 `RedeemWorker` 透传。

## 评审与测试

后端单测覆盖页面注入与 CSP、静态资源和路径穿越、RPC 结构、SSE 广播、常驻 worker 复用、皮肤缓存、Steam 房只读隔离、LAN 房间码、广播文件同步、MOD 配置原子写入、`sixp218` 存档扩展名保护、软链接清理防护、主题代理诊断持久化、发行包校验、兼容矩阵覆盖、代理白名单和并发缓存。

发行目录包含 `SHA256SUMS.txt`。校验清单覆盖所有有效载荷文件，清单文件自身不列入自身哈希。打包器会拒绝账号路径、快照、加密凭据、存档扩展名、日志、`obj` 和 `__pycache__` 等敏感或构建残渣。

## 运行依赖

评审机需要原版基米包的 `WebRoot`、两个 `NightreignModLauncher` 程序集、Python 3、.NET 运行时、Flatpak Google Chrome 和 `bwrap`。LAN 功能额外需要 Linux EasyTier 二进制与 TUN 权限。Windows `--preview` 模式只使用安全模拟数据，不写游戏目录和存档。

## 2026-12-20 backend and release handoff

- `DeckWeb.cs.in` now uses the reflected `SkinRedeemService` portable methods and the independent `RatingsService`, `SurveyService`, and `FeedbackTrackerService` types. `bridge.py` keeps ratings, surveys, and feedback on the resident social worker.
- Ratings use the original service directly. Survey context/submit and feedback tracker use the original services when HTTPS endpoints are supplied through `HAJIMI_FEEDBACK_TRACKER_URL` and `HAJIMI_FEEDBACK_SUBMIT_URL`. Without those endpoints, the backend returns an explicit offline safe degradation.
- `build_release.py` includes the safe top-level `Vault.cs` source, a release README, checksum verification with `--skip-verify`, launcher discovery fallbacks, shim preservation, executable permissions, both EasyTier checks, and a read-only doctor run. The archive normalizes ownership and permissions for SteamOS extraction.
- Current matrix statistics are 181 complete, 13 safe degradation, and 106 Windows-only out of 300 commands (online skin download `skins.get`, `skins.hdSize`, and `skins.redeem.*` are wired through `RedeemWorker` with atomic `wardrobe/slot-*` commits).
