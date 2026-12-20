"""Generate the audited RPC matrix from the original launcher's command enum."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(r"D:\HajimiMod\Launcher\App\WebRoot\assets\app\launcher.js")


def original_commands():
    text = SOURCE.read_text(encoding="utf-8")
    start = text.index("O={")
    commands = re.findall(r":`([^`]+)`", text[start:])[:300]
    if len(commands) != 300 or len(set(commands)) != 300:
        raise RuntimeError(f"expected 300 unique commands, got {len(commands)}")
    return commands


COMPLETE = set("""
proxy.read proxy.save integrity.quick diagnostics.exportQuick storage.status storage.clearCache
storage.previewLogs storage.clearLogs storage.clearStickers storage.clearExports storage.clearCrashDumps
mods.nighter.read mods.nighter.save mods.seamless.read mods.seamless.save mods.revenant.logging.read
mods.revenant.logging.save mods.fpsfov.read mods.fpsfov.save mods.damagemeter.effects.read
mods.damagemeter.effects.save mods.redirector.read mods.redirector.save mods.redirector.status
diagnostics.settings.read diagnostics.settings.write graphics.lowVram.read graphics.lowVram.write
hud.layout.read hud.layout.write coop.guard.read coop.guard.write window.minimize window.maximize
window.drag window.close window.zoom window.resize app.initialize app.language.set app.openExternal
profiles.switch launch.status launch.cancelPreparation launch.endGame launch.runningProcesses launch.preview
launch.preflight launch.start records.list records.read skins.list skins.setEnabled skins.uninstall
skins.importLicense skins.art skins.motion skins.credits skins.netdisk skins.shop skins.library
skins.library.check skins.launchCheck skins.portable.list skins.portable.get skins.portable.remove
skins.user.list skins.user.inspect skins.user.rename skins.user.delete skins.user.import sponsor.claims
sponsor.claim.submit sponsor.claim.withdraw sponsor.picks sponsor.pick account.status account.login
account.logout account.syncRecords account.friends account.friends.add account.friends.act account.friends.invite
account.friends.note account.invite.dismiss account.inbox account.dms account.dms.send account.messages
account.messages.read account.messages.delete account.look account.removeDevice account.changePassword
account.newRecoveryCode lobby.list lobby.room lobby.host lobby.update lobby.close lobby.kick lobby.host.give
lobby.join lobby.join.status lobby.join.cancel lobby.match.start lobby.match.status lobby.match.answer
lobby.match.cancel lobby.steam.addFriend lobby.player lobby.tags lobby.tags.set lobby.tags.mine lobby.mates
lobby.me lobby.fixed lobby.fixed.save lobby.fixed.enter lobby.presence lobby.chat lobby.chat.send lobby.hall
lobby.hall.channels lobby.emotes lobby.emote lobby.player.run lobby.avatar.set lobby.voice.set lobby.shout
lobby.group.create lobby.group.join lobby.group.members lobby.group.act lobby.emote.upload lobby.emote.delete
lobby.report lobby.taken lobby.appeal lobby.banappeal
saves.openDirectory saves.status saves.copy saves.characters
saves.renameCharacter saves.cloud.status saves.cloud.upload saves.cloud.restore lan.status lan.save lan.start
lan.stop lan.route lan.components.check lan.room.copy lan.room.import lan.relays.catalog lan.relays.load
lan.relays.probe updates.settings updates.status updates.overview updates.feed.check updates.configure
updates.components updates.servers.check updates.launcher.auto updates.download.status themes.list themes.setHome
themes.clearHome
ratings.query ratings.rate ratings.board surveys.context surveys.submit feedback.tracker feedback.config
""".split())

WINDOWS_ONLY = set("""
backups.list backups.prepareRestore backups.delete profiles.openDirectory maintenance.status
diagnostics.revealExport storage.openDirectory mods.openDirectory diagnostics.flight.status
diagnostics.perfTelemetry diagnostics.blackScreen.status diagnostics.blackScreen.set diagnostics.blackScreen.capture
diagnostics.flight.set diagnostics.flight.export feedback.submit
feedback.diagnostics feedback.diagnosticsRetry profiles.create profiles.copy profiles.rename profiles.delete
launch.recoverOwned launch.dllPolicy launch.dllPolicy.fix launch.regulationCheck profiles.updateEntry
profiles.updateMode profiles.detachBundle profiles.cleanup profiles.cleanup.retire profiles.cleanup.dismiss
profiles.cleanup.restore mods.import mods.remove mods.recycleSource settings.setGamePath settings.autoDetect
settings.dismissSetup dialog.pickImport dialog.pickGameExecutable logs.openDirectory logs.copy records.openDirectory
records.unknownName skins.inspect
skins.install skins.openFolder skins.dropped skins.redeem.start skins.redeem.status skins.redeem.cancel
skins.get skins.hdSize account.register account.resetPassword account.redeem account.delete dialog.pickSkin
dialog.pickTheme themes.import themes.delete themes.openDirectory themes.create themes.save themes.setFile
themes.export themes.dropped themes.title diagnostics.export saves.setExtension lan.alwaysLanLaunch
lan.party.status lan.party.join lan.party.open lan.party.rejoin.cancel lan.components.repair special.status
special.enter special.identity.save special.resume special.prepareGame special.exit special.recover
lobby.hall.send lobby.hall.report
lobby.mod.queue lobby.mod.act lobby.mod.rooms lobby.mod.patrol.hall lobby.mod.patrol.ok
lobby.mod.bans lobby.mod.ban lobby.mod.banlist lobby.mod.said lobby.mod.players lobby.mod.held
lobby.mod.appeals lobby.blocks ingame.close ingame.caret updates.deletePackage updates.revealPackage updates.checkSource
updates.inspect updates.cancel updates.restart updates.prepare updates.start updates.clearBlockers
updates.stable.restore
""".split())

SAFE_DEGRADED = {"surveys.context", "surveys.submit", "feedback.tracker"}


def status(command):
    if command in SAFE_DEGRADED:
        return "安全降级/只读"
    if command in COMPLETE:
        return "已完整实现"
    if command in WINDOWS_ONLY:
        return "Windows 专属不适用"
    return "安全降级/只读"


def location(command):
    if command.startswith(("ratings.", "surveys.", "feedback.")):
        return "`bridge.py` persistent social worker and `DeckWeb.cs.in` social services"
    if command.startswith(("account.", "sponsor.")):
        return "`bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService"
    if command.startswith("lobby."):
        return "`bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService"
    if command.startswith("skins."):
        return "`bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService"
    if command.startswith(("lan.", "special.")):
        return "`bridge.py` network and `lan_compat.py`"
    if command.startswith(("mods.", "graphics.", "hud.", "coop.")):
        return "`bridge.py` mods and `DeckWeb.cs.in` plugin services"
    if command.startswith("saves."):
        return "`bridge.py` save and `DeckWeb.cs.in` SaveFileService"
    if command.startswith("records."):
        return "`bridge.py` records and `DeckWeb.cs.in` BattleRecordsService"
    if command.startswith("updates."):
        return "`bridge.py` updates"
    if command.startswith(("storage.", "logs.")):
        return "`bridge.py` storage and logs handlers"
    if command.startswith(("diagnostics.", "integrity.")):
        return "`bridge.py` diagnostics and integrity handlers"
    if command.startswith(("themes.", "proxy.", "settings.")):
        return "`bridge.py` settings"
    if command.startswith("window."):
        return "`bridge.py` window"
    if command.startswith("launch."):
        return "`bridge.py` launch"
    if command.startswith("profiles."):
        return "`bridge.py` profile handlers"
    if command.startswith("app."):
        return "`bridge.py` dispatch"
    return "`bridge.py` dispatch fallback"


def note(value):
    if value == "安全降级/只读":
        return "Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result."
    return {
        "已完整实现": "Deck 本地实现或常驻 .NET 映射，预览保持隔离",
        "Windows 专属不适用": "桌面维护、选择器或运营接口，返回安全默认或明确不支持",
        "安全降级/只读": "返回安全默认、只读降级或离线空结果，不触碰游戏目录与存档",
    }[value]


def generate():
    commands = original_commands()
    counts = {item: 0 for item in ("已完整实现", "安全降级/只读", "Windows 专属不适用")}
    for command in commands:
        counts[status(command)] += 1
    lines = [
        "# HajimiDeck WebUI RPC 兼容矩阵", "",
        "审计基线为原版 launcher.js 中的 O 命令枚举。本文记录 300 条命令，状态反映 Steam Deck 后端的当前实现边界。", "",
        "## 统计", "", "| 状态 | 数量 |", "| --- | ---: |",
        f"| 已完整实现 | {counts['已完整实现']} |",
        f"| 安全降级/只读 | {counts['安全降级/只读']} |",
        f"| Windows 专属不适用 | {counts['Windows 专属不适用']} |",
        f"| 合计 | {len(commands)} |", "",
        "bridge.py 负责标准库 RPC、预览隔离、缓存与安全文件访问。DeckWeb.cs.in 负责 Linux Deck 上的常驻 .NET 服务调用。在线账号写操作仍需用户主动触发，离线预览不会发出请求。", "",
    ]
    groups = {}
    for command in commands:
        groups.setdefault(command.split(".", 1)[0], []).append(command)
    for group, group_commands in groups.items():
        lines += [f"## {group}", "", "| 命令 | 状态 | 实现位置 | 说明 |", "| --- | --- | --- | --- |"]
        for command in group_commands:
            value = status(command)
            lines.append(f"| `{command}` | {value} | {location(command)} | {note(value)} |")
        lines.append("")
    output = ROOT / "webui/COMPAT-MATRIX.md"
    output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return output, counts


if __name__ == "__main__":
    path, counts = generate()
    print(path, counts)
