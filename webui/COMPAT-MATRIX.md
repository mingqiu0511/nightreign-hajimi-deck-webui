# HajimiDeck WebUI RPC 兼容矩阵

审计基线为原版 launcher.js 中的 O 命令枚举。本文记录 300 条命令，状态反映 Steam Deck 后端的当前实现边界。

## 统计

| 状态 | 数量 |
| --- | ---: |
| 已完整实现 | 176 |
| 安全降级/只读 | 13 |
| Windows 专属不适用 | 111 |
| 合计 | 300 |

bridge.py 负责标准库 RPC、预览隔离、缓存与安全文件访问。DeckWeb.cs.in 负责 Linux Deck 上的常驻 .NET 服务调用。在线账号写操作仍需用户主动触发，离线预览不会发出请求。

## backups

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `backups.list` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `backups.prepareRestore` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `backups.delete` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## updates

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `updates.settings` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.configure` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.deletePackage` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.revealPackage` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.checkSource` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.inspect` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.status` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.cancel` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.restart` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.prepare` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.start` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.clearBlockers` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.stable.restore` | Windows 专属不适用 | `bridge.py` updates | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `updates.overview` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.feed.check` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.servers.check` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.download.start` | 安全降级/只读 | `bridge.py` updates | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `updates.download.status` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.download.cancel` | 安全降级/只读 | `bridge.py` updates | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `updates.launcher.auto` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `updates.components` | 已完整实现 | `bridge.py` updates | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## proxy

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `proxy.read` | 已完整实现 | `bridge.py` settings | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `proxy.test` | 安全降级/只读 | `bridge.py` settings | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `proxy.save` | 已完整实现 | `bridge.py` settings | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## profiles

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `profiles.openDirectory` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.create` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.copy` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.rename` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.delete` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.switch` | 已完整实现 | `bridge.py` profile handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `profiles.updateEntry` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.updateMode` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.detachBundle` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.cleanup` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.cleanup.retire` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.cleanup.dismiss` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `profiles.cleanup.restore` | Windows 专属不适用 | `bridge.py` profile handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## maintenance

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `maintenance.status` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## integrity

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `integrity.quick` | 已完整实现 | `bridge.py` diagnostics and integrity handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `integrity.check` | 安全降级/只读 | `bridge.py` diagnostics and integrity handlers | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `integrity.repair` | 安全降级/只读 | `bridge.py` diagnostics and integrity handlers | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |

## launch

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `launch.status` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.cancelPreparation` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.recoverOwned` | Windows 专属不适用 | `bridge.py` launch | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `launch.endGame` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.preflight` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.start` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.runningProcesses` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.preview` | 已完整实现 | `bridge.py` launch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `launch.dllPolicy` | Windows 专属不适用 | `bridge.py` launch | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `launch.dllPolicy.fix` | Windows 专属不适用 | `bridge.py` launch | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `launch.regulationCheck` | Windows 专属不适用 | `bridge.py` launch | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## diagnostics

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `diagnostics.revealExport` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.exportQuick` | 已完整实现 | `bridge.py` diagnostics and integrity handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `diagnostics.flight.status` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.settings.read` | 已完整实现 | `bridge.py` diagnostics and integrity handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `diagnostics.settings.write` | 已完整实现 | `bridge.py` diagnostics and integrity handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `diagnostics.perfTelemetry` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.blackScreen.status` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.blackScreen.set` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.blackScreen.capture` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.flight.set` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.flight.export` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `diagnostics.export` | Windows 专属不适用 | `bridge.py` diagnostics and integrity handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## storage

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `storage.status` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `storage.clearCache` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `storage.previewLogs` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `storage.clearLogs` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `storage.clearStickers` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `storage.clearExports` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `storage.openDirectory` | Windows 专属不适用 | `bridge.py` storage and logs handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `storage.clearCrashDumps` | 已完整实现 | `bridge.py` storage and logs handlers | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## mods

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `mods.openDirectory` | Windows 专属不适用 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `mods.nighter.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.nighter.save` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.seamless.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.seamless.save` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.revenant.logging.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.revenant.logging.save` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.fpsfov.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.fpsfov.save` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.damagemeter.effects.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.damagemeter.effects.save` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.redirector.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.redirector.save` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.redirector.status` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `mods.import` | Windows 专属不适用 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `mods.remove` | Windows 专属不适用 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `mods.recycleSource` | Windows 专属不适用 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## lan

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `lan.relays.probe` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.relays.catalog` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.relays.load` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.status` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.party.status` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lan.party.join` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lan.party.open` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lan.party.rejoin.cancel` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lan.save` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.alwaysLanLaunch` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lan.start` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.stop` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.route` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.components.check` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.components.repair` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lan.room.copy` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lan.room.import` | 已完整实现 | `bridge.py` network and `lan_compat.py` | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## graphics

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `graphics.lowVram.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `graphics.lowVram.write` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## hud

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `hud.layout.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `hud.layout.write` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## coop

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `coop.guard.read` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `coop.guard.write` | 已完整实现 | `bridge.py` mods and `DeckWeb.cs.in` plugin services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## window

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `window.minimize` | 已完整实现 | `bridge.py` window | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `window.maximize` | 已完整实现 | `bridge.py` window | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `window.drag` | 已完整实现 | `bridge.py` window | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `window.close` | 已完整实现 | `bridge.py` window | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `window.zoom` | 已完整实现 | `bridge.py` window | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `window.resize` | 已完整实现 | `bridge.py` window | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## app

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `app.initialize` | 已完整实现 | `bridge.py` dispatch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `app.language.set` | 已完整实现 | `bridge.py` dispatch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `app.openExternal` | 已完整实现 | `bridge.py` dispatch | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## feedback

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `feedback.tracker` | 安全降级/只读 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `feedback.config` | 已完整实现 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `feedback.submit` | Windows 专属不适用 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `feedback.diagnostics` | Windows 专属不适用 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `feedback.diagnosticsRetry` | Windows 专属不适用 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## settings

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `settings.setGamePath` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `settings.autoDetect` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `settings.dismissSetup` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## dialog

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `dialog.pickImport` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `dialog.pickGameExecutable` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `dialog.pickSkin` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `dialog.pickTheme` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## logs

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `logs.openDirectory` | Windows 专属不适用 | `bridge.py` storage and logs handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `logs.copy` | Windows 专属不适用 | `bridge.py` storage and logs handlers | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## records

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `records.list` | 已完整实现 | `bridge.py` records and `DeckWeb.cs.in` BattleRecordsService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `records.read` | 已完整实现 | `bridge.py` records and `DeckWeb.cs.in` BattleRecordsService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `records.openDirectory` | Windows 专属不适用 | `bridge.py` records and `DeckWeb.cs.in` BattleRecordsService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `records.unknownName` | Windows 专属不适用 | `bridge.py` records and `DeckWeb.cs.in` BattleRecordsService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## ratings

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `ratings.query` | 已完整实现 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `ratings.rate` | 已完整实现 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `ratings.board` | 已完整实现 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## surveys

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `surveys.context` | 安全降级/只读 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `surveys.submit` | 安全降级/只读 | `bridge.py` persistent social worker and `DeckWeb.cs.in` social services | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |

## skins

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `skins.list` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.inspect` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.install` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.setEnabled` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.uninstall` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.openFolder` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.importLicense` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.removeLicense` | 安全降级/只读 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `skins.dropped` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.art` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.motion` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.credits` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.netdisk` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.shop` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.redeem.start` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.redeem.status` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.redeem.cancel` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.library` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.library.check` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.get` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.hdSize` | Windows 专属不适用 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `skins.launchCheck` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.portable.list` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.portable.get` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.portable.remove` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.user.list` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.user.inspect` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.user.import` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.user.rename` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `skins.user.delete` | 已完整实现 | `bridge.py` wardrobe/SkinWorker and `DeckWeb.cs.in` SkinService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## sponsor

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `sponsor.claims` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `sponsor.claim.submit` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `sponsor.claim.withdraw` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `sponsor.picks` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `sponsor.pick` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## account

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `account.status` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.register` | Windows 专属不适用 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `account.login` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.logout` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.resetPassword` | Windows 专属不适用 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `account.changePassword` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.newRecoveryCode` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.removeDevice` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.look` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.redeem` | Windows 专属不适用 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `account.syncRecords` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.delete` | Windows 专属不适用 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `account.friends` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.friends.add` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.friends.act` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.friends.invite` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.friends.note` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.inbox` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.invite.dismiss` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.dms` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.dms.send` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.messages` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.messages.read` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `account.messages.delete` | 已完整实现 | `bridge.py` account/sponsor and `DeckWeb.cs.in` AccountService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## themes

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `themes.list` | 已完整实现 | `bridge.py` settings | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `themes.import` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.delete` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.openDirectory` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.setHome` | 已完整实现 | `bridge.py` settings | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `themes.clearHome` | 已完整实现 | `bridge.py` settings | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `themes.create` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.save` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.setFile` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.export` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.dropped` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `themes.title` | Windows 专属不适用 | `bridge.py` settings | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## saves

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `saves.openDirectory` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.status` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.setExtension` | Windows 专属不适用 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `saves.copy` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.characters` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.renameCharacter` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.cloud.status` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.cloud.upload` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `saves.cloud.restore` | 已完整实现 | `bridge.py` save and `DeckWeb.cs.in` SaveFileService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## special

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `special.status` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `special.enter` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `special.identity.save` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `special.resume` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `special.prepareGame` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `special.exit` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `special.recover` | Windows 专属不适用 | `bridge.py` network and `lan_compat.py` | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

## lobby

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `lobby.list` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.room` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.host` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.update` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.close` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.kick` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.host.give` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.join` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.join.status` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.join.cancel` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.match.start` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.match.status` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.match.answer` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.match.cancel` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.steam.addFriend` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.player` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.player.run` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.tags` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.tags.set` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.tags.mine` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.mates` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.me` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.feedbackPass` | 安全降级/只读 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `lobby.share` | 安全降级/只读 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `lobby.avatar` | 安全降级/只读 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `lobby.avatar.set` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.fixed` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.fixed.save` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.fixed.enter` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.presence` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.chat` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.chat.send` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.voice.set` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.hall` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.hall.send` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.hall.report` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.hall.channels` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.group.create` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.group.join` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.group.members` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.group.act` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.shout` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.report` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.mod.queue` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.act` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.rooms` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.patrol.hall` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.patrol.ok` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.bans` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.ban` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.banlist` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.said` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.players` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.held` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.taken` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.appeal` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.banappeal` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.mod.appeals` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.mod.appeal` | 安全降级/只读 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Surveys and tracker use the real services when HTTPS endpoints are configured. Otherwise Deck isolation returns an explicit offline result. |
| `lobby.blocks` | Windows 专属不适用 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `lobby.emotes` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.emote.upload` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.emote.delete` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |
| `lobby.emote` | 已完整实现 | `bridge.py` lobby/room and `DeckWeb.cs.in` LobbyService | Deck 本地实现或常驻 .NET 映射，预览保持隔离 |

## ingame

| 命令 | 状态 | 实现位置 | 说明 |
| --- | --- | --- | --- |
| `ingame.close` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |
| `ingame.caret` | Windows 专属不适用 | `bridge.py` dispatch fallback | 桌面维护、选择器或运营接口，返回安全默认或明确不支持 |

