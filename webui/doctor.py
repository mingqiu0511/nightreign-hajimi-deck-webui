"""Read-only HajimiDeck Steam Deck environment doctor."""
from __future__ import annotations

import argparse
import importlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
CORE_MODULES = ("webui.server", "webui.bridge", "webui.launch_chrome",
                "webui.lan_compat", "webui.build_release", "webui.generate_compat_matrix")
INJECTION_FILES = ("deck-bridge.js", "deck-gamepad.js", "deck-keyboard.js", "deck-override.css")
COMPAT_FILES = (
    "ESL/steamclient64.dll", "ESL/steam_api64.dll", "ESL/EldenNRLanSteam.dll",
    "ESL/steam_settings/configs.user.ini", "ESL/steam_settings/steam_appid.txt",
    "Network/EasyTier/wintun.dll", "Network/EasyTier/Packet.dll",
)


def _status(status: str, check_id: str, title: str, message: str, suggestion: str = "") -> dict[str, str]:
    return {"id": check_id, "title": title, "status": status,
            "message": message, "suggestion": suggestion}


def _regular(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and path.resolve() == path
    except OSError:
        return False


def _directory(path: Path) -> bool:
    try:
        return path.is_dir() and not path.is_symlink() and path.resolve() == path
    except OSError:
        return False


def _command(name: str) -> str | None:
    return shutil.which(name)


def _run_quiet(command: list[str], timeout: float = 3.0) -> tuple[int, str]:
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, timeout=timeout, check=False)
        return result.returncode, (result.stdout or "")[:4096]
    except (OSError, subprocess.SubprocessError):
        return 127, ""


def _version_hint(text: str) -> str:
    match = re.search(r"\b\d+(?:\.\d+){1,3}\b", text)
    return match.group(0) if match else "已检测到"


def _webroot_candidates(webroot: Path | str | None) -> list[Path]:
    if webroot:
        return [Path(webroot)]
    result = []
    for raw in (os.environ.get("HAJIMI_WEBROOT"), os.environ.get("HAJIMI_LAUNCHER_ROOT"),
                str(PROJECT_ROOT / "WebRoot"),
                str(Path.home() / "HajimiDeck/WebRoot"),
                str(Path.home() / "HajimiMod/Launcher/App/WebRoot"),
                "D:/HajimiMod/Launcher/App/WebRoot"):
        if not raw:
            continue
        path = Path(raw)
        if path.name.lower() != "webroot":
            path /= "WebRoot"
        if path not in result:
            result.append(path)
    return result


def _find_webroot(webroot: Path | str | None) -> Path | None:
    for candidate in _webroot_candidates(webroot):
        if _directory(candidate) and _regular(candidate / "index.html"):
            return candidate.resolve()
    return None


def _data_candidates(project_root: Path, webroot: Path | None) -> list[Path]:
    result = []
    values = (
        Path(os.environ["HAJIMI_DECK_DATA"]) if os.environ.get("HAJIMI_DECK_DATA") else None,
        Path.home() / "HajimiDeck/Data", project_root / "Data",
        webroot.parent / "Data" if webroot else None,
    )
    for candidate in values:
        if candidate is not None and candidate not in result:
            result.append(candidate)
    return result


def _compat_candidates(project_root: Path) -> list[Path]:
    result = []
    values = (
        Path(os.environ["HAJIMI_COMPAT"]) if os.environ.get("HAJIMI_COMPAT") else None,
        Path.home() / "HajimiDeck/compat", project_root / "compat", project_root / "webui/compat",
    )
    for candidate in values:
        if candidate is not None and candidate not in result:
            result.append(candidate)
    return result


def _strict_runtime(preview: bool) -> bool:
    return sys.platform.startswith("linux") and not preview


def _python_checks(checks: list[dict[str, str]]) -> None:
    if sys.version_info >= (3, 10):
        checks.append(_status("PASS", "python.version", "Python 版本",
                              f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"))
    else:
        checks.append(_status("FAIL", "python.version", "Python 版本", "当前 Python 版本低于 3.10",
                              "请安装 Python 3.10 或更高版本"))
    failed = []
    for name in CORE_MODULES:
        try:
            importlib.import_module(name)
        except Exception as exc:
            failed.append(f"{name}({type(exc).__name__})")
    if failed:
        checks.append(_status("FAIL", "python.modules", "webui 核心模块",
                              "模块导入失败：" + ", ".join(failed),
                              "检查发行包中的 webui 源码和 Python 版本"))
    else:
        checks.append(_status("PASS", "python.modules", "webui 核心模块",
                              f"已导入 {len(CORE_MODULES)} 个核心模块"))


def _webroot_checks(checks: list[dict[str, str]], webroot: Path | None,
                    requested: Path | str | None) -> None:
    if webroot is None:
        checks.append(_status("FAIL", "webroot.files", "原版 WebRoot",
                              "未找到 index.html、launcher.js 和 launcher.css 所在的 WebRoot",
                              "设置 HAJIMI_WEBROOT 或使用 --webroot 指向原版 WebRoot"))
        return
    required = {"index.html": webroot / "index.html",
                "launcher.js": webroot / "assets/app/launcher.js",
                "launcher.css": webroot / "assets/app/launcher.css"}
    missing = [name for name, path in required.items() if not _regular(path)]
    if not _directory(webroot / "assets"):
        missing.append("assets/")
    if missing:
        checks.append(_status("FAIL", "webroot.files", "原版 WebRoot", "缺少 " + ", ".join(missing),
                              "重新安装或指定完整的原版 WebRoot"))
    else:
        checks.append(_status("PASS", "webroot.files", "原版 WebRoot",
                              "指定路径，核心页面和资源齐全" if requested else "自动发现，核心页面和资源齐全"))


def _injection_checks(checks: list[dict[str, str]]) -> None:
    missing = [name for name in INJECTION_FILES if not _regular(HERE / "static" / name)]
    if missing:
        checks.append(_status("FAIL", "webui.injection", "前端注入件", "缺少 " + ", ".join(missing),
                              "从完整发行包恢复 webui/static 注入件"))
    else:
        checks.append(_status("PASS", "webui.injection", "前端注入件",
                              f"已找到 {len(INJECTION_FILES)} 个 Deck 注入文件"))


def _runtime_checks(checks: list[dict[str, str]], project_root: Path, preview: bool) -> None:
    strict = _strict_runtime(preview)
    missing = [name for name in ("flatpak", "bwrap", "xdotool") if not _command(name)]
    has_dotnet = bool(
        _command("dotnet")
        or _regular(project_root / "dotnet/dotnet")
        or _regular(Path.home() / "HajimiDeck/dotnet/dotnet")
    )
    if not has_dotnet:
        missing.append("dotnet")
    flatpak = _command("flatpak")
    if not flatpak or _run_quiet([flatpak, "info", "com.google.Chrome"])[0] != 0:
        missing.append("Flatpak com.google.Chrome")
    if not _regular(project_root / "webui/app/DeckWeb.dll"):
        missing.append("webui/app/DeckWeb.dll")
    if not missing:
        checks.append(_status("PASS", "runtime.dependencies", "SteamOS 运行时依赖",
                              "Flatpak Chrome、bwrap、xdotool、dotnet 和 DeckWeb.dll 均可用"))
    else:
        checks.append(_status("FAIL" if strict else "WARN", "runtime.dependencies", "SteamOS 运行时依赖",
                              "缺少 " + ", ".join(missing),
                              "安装缺少的 SteamOS 依赖并重新编译 DeckWeb" if strict
                              else "Windows 预览不需要 SteamOS 依赖，部署到 Deck 前补齐缺件"))


def _game_checks(checks: list[dict[str, str]], project_root: Path, webroot: Path | None,
                 preview: bool) -> None:
    games = []
    if os.environ.get("HAJIMI_GAME_DIR"):
        games.append(Path(os.environ["HAJIMI_GAME_DIR"]))
    games.extend((Path.home() / ".local/share/Steam/steamapps/common/ELDEN RING NIGHTREIGN/Game",
                  Path.home() / ".steam/steam/steamapps/common/ELDEN RING NIGHTREIGN/Game",
                  project_root / "Game"))
    game = next((path for path in games if _directory(path)), None)
    if game and _regular(game / "nightreign.exe"):
        checks.append(_status("PASS", "game.path", "游戏路径", "已找到 Nightreign 游戏目录"))
    else:
        checks.append(_status("WARN", "game.path", "游戏路径",
                              "预览模式未配置真实游戏目录" if preview else "未找到可核对的 nightreign.exe",
                              "安装游戏后设置 HAJIMI_GAME_DIR，体检只读核对路径"))

    config = None
    for data in _data_candidates(project_root, webroot):
        candidate = data / "Runtime/Native/SeamlessCoop/nrsc_settings.ini"
        if _regular(candidate):
            config = candidate
            break
    if config is None:
        checks.append(_status("WARN", "save.extension", "存档后缀",
                              "未找到 nrsc_settings.ini，未读取或修改任何存档",
                              "安装 SeamlessCoop 后重新运行体检"))
        return
    try:
        text = config.read_text("utf-8-sig")
    except (OSError, UnicodeError):
        checks.append(_status("FAIL", "save.extension", "存档后缀", "nrsc_settings.ini 无法安全读取",
                              "检查文件权限和编码，体检不会自动修复"))
        return
    match = re.search(r"(?mi)^\s*save_file_extension\s*=\s*([^#;\s]+)", text)
    value = match.group(1) if match else ""
    if value.lower() == "sixp218":
        checks.append(_status("PASS", "save.extension", "存档后缀",
                              "save_file_extension 已核对为 sixp218"))
    elif value:
        checks.append(_status("FAIL", "save.extension", "存档后缀", "检测到非 sixp218 存档后缀",
                              "停止游戏后按原版掌机配置修正，体检不会自动写入"))
    else:
        checks.append(_status("WARN", "save.extension", "存档后缀",
                              "nrsc_settings.ini 未声明 save_file_extension",
                              "确认 SeamlessCoop 配置使用 sixp218"))


def _compat_checks(checks: list[dict[str, str]], project_root: Path, preview: bool) -> None:
    strict = _strict_runtime(preview)
    roots = _compat_candidates(project_root)
    root = next((path for path in roots if _directory(path)), roots[0])
    missing = [name for name in COMPAT_FILES if not _regular(root / name)]
    core = root / "easytier-core"
    version = ""
    if _regular(core):
        code, output = _run_quiet([str(core), "--version"])
        if code == 0:
            version = _version_hint(output)
    easytier = f"easytier-core {version}" if version else (
        "easytier-core 已找到" if _regular(core) else "缺少 easytier-core")
    cap = "未检查"
    getcap = _command("getcap")
    if getcap and _regular(core) and sys.platform.startswith("linux"):
        code, output = _run_quiet([getcap, str(core)])
        cap = "cap_net_admin=ep" if code == 0 and "cap_net_admin=ep" in output else "未发现 cap_net_admin=ep"
    elif sys.platform.startswith("linux") and _regular(core):
        cap = "系统没有 getcap"
    if not missing and cap == "cap_net_admin=ep":
        checks.append(_status("PASS", "lan.compat", "联机兼容层",
                              f"ESL、EasyTier、网络依赖齐全，{easytier}，权限 {cap}"))
    else:
        details = (["缺少 " + ", ".join(missing)] if missing else []) + [easytier, "权限 " + cap]
        checks.append(_status("FAIL" if strict and missing else "WARN", "lan.compat", "联机兼容层",
                              "，".join(details),
                              "将匹配架构的 EasyTier、ESL 和网络依赖放入 ~/HajimiDeck/compat，并按系统策略设置 cap_net_admin"
                              if strict else "Windows 预览不执行 LAN 组件，部署到 Deck 前补齐 ESL、EasyTier 和 TUN 权限"))


def _probe_rpc(checks: list[dict[str, str]], webroot: Path | None, enabled: bool) -> list[dict[str, Any]]:
    if not enabled:
        return []
    if webroot is None:
        checks.append(_status("WARN", "rpc.probe", "后端延迟探针", "缺少 WebRoot，跳过本地 Bridge 探针",
                              "指定 --webroot 后重试 --probe-rpc"))
        return []
    probes: list[dict[str, Any]] = []
    failures = []
    try:
        from webui.server import Server
        service = Server(webroot=webroot, host="127.0.0.1", port=0, preview=True)
        try:
            for command in ("app.initialize", "lan.components.check", "storage.status"):
                started = time.perf_counter()
                try:
                    result = service.bridge.handle_command(command, {})
                    ok = isinstance(result, dict)
                except Exception as exc:
                    ok = False
                    failures.append(f"{command}({type(exc).__name__})")
                probes.append({"command": command, "ok": ok,
                               "elapsedMs": round((time.perf_counter() - started) * 1000, 2)})
        finally:
            service.server_close()
    except Exception as exc:
        failures.append(f"server({type(exc).__name__})")
    if failures:
        checks.append(_status("FAIL", "rpc.probe", "后端延迟探针", "本地 Bridge 探针失败：" + ", ".join(failures),
                              "检查 WebRoot、Python 模块和 DeckWeb 运行时"))
    else:
        checks.append(_status("PASS", "rpc.probe", "后端延迟探针",
                              "app.initialize、lan.components.check、storage.status 均已完成本地测量"))
    return probes


def run_doctor(project_root: Path | str | None = None, webroot: Path | str | None = None,
               preview: bool = False, probe_rpc: bool = False) -> dict[str, Any]:
    project = Path(project_root or PROJECT_ROOT).resolve()
    requested = Path(webroot) if webroot else None
    found = _find_webroot(requested)
    effective_preview = bool(preview or os.name == "nt")
    checks: list[dict[str, str]] = []
    _python_checks(checks)
    _webroot_checks(checks, found, requested)
    _injection_checks(checks)
    _runtime_checks(checks, project, effective_preview)
    _game_checks(checks, project, found, effective_preview)
    _compat_checks(checks, project, effective_preview)
    probes = _probe_rpc(checks, found, probe_rpc)
    statuses = {item["status"] for item in checks}
    overall = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")
    return {"tool": "HajimiDeck Doctor", "schemaVersion": 1,
            "platform": platform.system(), "preview": bool(preview), "overall": overall,
            "checks": checks, "rpcProbe": probes}


def print_human(report: dict[str, Any]) -> None:
    print("HajimiDeck 掌机体检")
    print(f"平台：{report['platform']}    预览：{'是' if report['preview'] else '否'}")
    print("-" * 72)
    for item in report["checks"]:
        print(f"[{item['status']:<4}] {item['title']}  {item['message']}")
        if item["suggestion"]:
            print(f"       建议：{item['suggestion']}")
    if report["rpcProbe"]:
        print("-" * 72)
        print("本地 RPC 延迟")
        for item in report["rpcProbe"]:
            print(f"  {item['command']}: {item['elapsedMs']:.2f} ms")
    print("-" * 72)
    print(f"总体：{report['overall']}")


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    parser.add_argument("--preview", action="store_true", help="Windows 预览模式，只读检查")
    parser.add_argument("--probe-rpc", action="store_true", help="测量本地 Bridge 三个只读 RPC")
    parser.add_argument("--webroot", type=Path, help="指定原版 WebRoot")
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT, help=argparse.SUPPRESS)
    options = parser.parse_args(list(argv) if argv is not None else None)
    report = run_doctor(options.project_root, options.webroot, options.preview, options.probe_rpc)
    if options.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    else:
        print_human(report)
    return 1 if report["overall"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
