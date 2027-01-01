#!/usr/bin/env python3
"""Read-only, sanitized diagnostic log collector for HajimiDeck."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Iterable

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

MAX_ERROR_LOG_BYTES = 512 * 1024
MAX_ERROR_LOG_BACKUPS = 2
MAX_TAIL_READ_BYTES = 256 * 1024

_SECRET_KV_RE = re.compile(
    r"(?i)\b(authorization|bearer|password|passwd|pwd|token|secret|cookie|"
    r"api[_-]?key|session(?:[_-]?id)?|credential|recovery[_-]?code|signature)\b"
    r"(\s*[:=]\s*|\s+)([^\s,;\"'<>]+)"
)
_ESR_RE = re.compile(r"(?i)\besr://[^\s\"'<>]+")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_STEAM_ID_RE = re.compile(r"\b7656119\d{10}\b")


def sanitize_text(text: str, home: Path | None = None) -> str:
    """Redact credentials, tokens, room codes, SteamIDs and user home paths."""
    if not text:
        return ""
    result = str(text)
    home_dir = home if home is not None else Path.home()
    home_str = str(home_dir)
    if home_str and len(home_str) > 1:
        result = result.replace(home_str, "~")
        posix_home = home_str.replace("\\", "/")
        if posix_home != home_str:
            result = result.replace(posix_home, "~")
    result = _ESR_RE.sub("esr://<REDACTED>", result)
    result = _BEARER_RE.sub("Bearer <REDACTED>", result)
    result = _SECRET_KV_RE.sub(r"\1\2<REDACTED>", result)
    result = _STEAM_ID_RE.sub("<STEAMID>", result)
    return result


def _is_safe_file(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and path.resolve() == path.absolute()
    except OSError:
        return False


def _is_safe_dir(path: Path) -> bool:
    try:
        return path.is_dir() and not path.is_symlink() and path.resolve() == path.absolute()
    except OSError:
        return False


def _safe_child(base: Path, *parts: str) -> Path | None:
    try:
        root = base.resolve()
        current = root
        for part in parts:
            if not part or part in (".", "..") or "/" in part or "\\" in part:
                return None
            current = current / part
            if current.is_symlink():
                return None
        resolved = current.resolve()
        if not resolved.is_relative_to(root):
            return None
        return current
    except OSError:
        return None


def _atomic_write_text(path: Path, text: str) -> int:
    data = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".diag-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return len(data)


def _sha256_prefix(path: Path, length: int = 12) -> str:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(262144), b""):
                digest.update(chunk)
        return digest.hexdigest()[:length]
    except OSError:
        return ""


def _run_probe(cmd: list[str], timeout: float = 4.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        first = (proc.stdout or "").strip().splitlines()
        summary = " | ".join(line.strip() for line in first[:3] if line.strip())
        return proc.returncode, sanitize_text(summary[:240])
    except FileNotFoundError:
        return 127, "not found"
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except OSError as exc:
        return 126, sanitize_text(f"{type(exc).__name__}: {exc}")[:240]


def _read_tail_lines(path: Path, max_lines: int = 60, home: Path | None = None) -> list[str]:
    if not _is_safe_file(path):
        return []
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            if size > MAX_TAIL_READ_BYTES:
                handle.seek(size - MAX_TAIL_READ_BYTES)
            raw = handle.read(MAX_TAIL_READ_BYTES)
        lines = raw.decode("utf-8", "replace").splitlines()
        if size > MAX_TAIL_READ_BYTES and lines:
            lines = lines[1:]
        return [sanitize_text(line, home=home) for line in lines[-max_lines:]]
    except OSError:
        return []


def record_bridge_error(root: Path, command: str, exc_type: str, detail: str = "",
                        returncode: int | None = None) -> str:
    """Append one sanitized error line to launch-logs/bridge-errors.log with size rotation."""
    stamp = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    clean_cmd = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(command or "unknown"))[:64]
    clean_exc = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(exc_type or "Error"))[:64]
    clean_detail = sanitize_text(str(detail or "")).replace("\r", " ").replace("\n", " | ").strip()
    if len(clean_detail) > 260:
        clean_detail = clean_detail[:257] + "..."
    parts = [stamp, f"cmd={clean_cmd}", f"err={clean_exc}"]
    if returncode is not None:
        parts.append(f"rc={returncode}")
    if clean_detail:
        parts.append(f"detail={clean_detail}")
    line = " ".join(parts)
    try:
        log_dir = root / "launch-logs"
        log_dir.mkdir(mode=0o700 if os.name == "posix" else 0o777, exist_ok=True)
        if not _is_safe_dir(log_dir):
            return line
        target = log_dir / "bridge-errors.log"
        if target.is_symlink():
            return line
        if target.exists() and target.is_file() and target.stat().st_size >= MAX_ERROR_LOG_BYTES:
            for idx in range(MAX_ERROR_LOG_BACKUPS, 0, -1):
                src = log_dir / (f"bridge-errors.log.{idx - 1}" if idx > 1 else "bridge-errors.log")
                dst = log_dir / f"bridge-errors.log.{idx}"
                if src.is_file() and not src.is_symlink() and not dst.is_symlink():
                    try:
                        os.replace(src, dst)
                    except OSError:
                        pass
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    return line


def parse_steam_libraries(steam_root: Path) -> list[Path]:
    """Parse Steam libraryfolders.vdf to discover internal and SD card Steam libraries."""
    libraries: list[Path] = []
    default_apps = steam_root / "steamapps"
    if default_apps.is_dir():
        libraries.append(default_apps)
    vdf = default_apps / "libraryfolders.vdf"
    if not vdf.is_file():
        return libraries
    try:
        text = vdf.read_text("utf-8", errors="replace")
    except OSError:
        return libraries
    for match in re.finditer(r'"path"\s+"([^"]+)"', text):
        raw_path = match.group(1).replace("\\\\", "\\")
        cand = Path(raw_path) / "steamapps"
        if cand not in libraries:
            libraries.append(cand)
    return libraries


def _inspect_steam_and_game(steam_root: Path, home: Path) -> dict[str, Any]:
    libraries = parse_steam_libraries(steam_root)
    default_apps = steam_root / "steamapps"
    found_games: list[dict[str, Any]] = []
    protons: list[str] = []
    pfx_paths: list[str] = []

    for lib in libraries:
        is_default = (lib == default_apps)
        manifest = lib / "appmanifest_2622380.acf"
        exe = lib / "common/ELDEN RING NIGHTREIGN/Game/nightreign.exe"
        state_flags = ""
        if manifest.is_file():
            try:
                m_text = manifest.read_text("utf-8", errors="replace")
                m = re.search(r'"StateFlags"\s+"(\d+)"', m_text)
                if m:
                    state_flags = m.group(1)
            except OSError:
                pass
        if manifest.is_file() or exe.is_file():
            found_games.append({
                "library": sanitize_text(str(lib), home=home),
                "isDefaultInternal": is_default,
                "hasManifest": manifest.is_file(),
                "stateFlags": state_flags,
                "hasExe": exe.is_file(),
            })
        common = lib / "common"
        if common.is_dir():
            try:
                for entry in sorted(common.iterdir()):
                    if entry.is_dir() and entry.name.startswith("Proton") and (entry / "proton").is_file():
                        label = entry.name if is_default else f"{entry.name} (external)"
                        if label not in protons:
                            protons.append(label)
            except OSError:
                pass
        pfx = lib / "compatdata/2622380/pfx"
        if pfx.is_dir():
            pfx_paths.append(sanitize_text(str(pfx), home=home))

    return {
        "defaultSteamApps": sanitize_text(str(default_apps), home=home),
        "librariesScanned": [sanitize_text(str(p), home=home) for p in libraries],
        "foundGames": found_games,
        "installedProtons": protons,
        "hasProton11Internal": (default_apps / "common/Proton 11.0/proton").is_file(),
        "compatdataPfxPaths": pfx_paths,
    }


def _inspect_release_and_profile(project_root: Path, data_dir: Path | None) -> dict[str, Any]:
    info: dict[str, Any] = {
        "webuiVersion": "",
        "release": {},
        "profileSummary": {},
        "files": {},
        "saveExtension": "",
    }
    ver_file = project_root / "webui/VERSION"
    if _is_safe_file(ver_file):
        try:
            info["webuiVersion"] = ver_file.read_text("utf-8").strip()
        except OSError:
            pass

    for rel_cand in (
        project_root / "release-version.json",
        (data_dir / "Runtime/release-version.json") if data_dir else None,
    ):
        if rel_cand and _is_safe_file(rel_cand):
            try:
                doc = json.loads(rel_cand.read_text("utf-8-sig"))
                info["release"] = {
                    k: doc.get(k, "")
                    for k in ("contentVersion", "releaseId", "channel", "launcherVersion")
                    if k in doc
                }
                break
            except (OSError, ValueError):
                pass

    prof_file = project_root / "profile-v1.json"
    if not _is_safe_file(prof_file) and data_dir:
        idx = data_dir / "Profiles/index-v1.json"
        if _is_safe_file(idx):
            try:
                pid = str(json.loads(idx.read_text("utf-8-sig")).get("activeProfileId") or "").strip()
                if pid:
                    prof_file = data_dir / "Profiles" / pid / "profile-v1.json"
            except (OSError, ValueError):
                pass
    if _is_safe_file(prof_file):
        try:
            cfg = json.loads(prof_file.read_text("utf-8-sig"))
            content_enabled = [m for m in cfg.get("contentMods", []) if m.get("enabled")]
            native_enabled = [m for m in cfg.get("nativePlugins", []) if m.get("enabled")]
            early_count = sum(1 for m in native_enabled if m.get("loadEarly"))
            info["profileSummary"] = {
                "enabledContentMods": len(content_enabled),
                "enabledNativePlugins": len(native_enabled),
                "loadEarlyCount": early_count,
                "nativeNames": [
                    Path(str(m.get("managedRelativePath", "")).replace("\\", "/")).name
                    for m in sorted(native_enabled, key=lambda x: x.get("order", 0))
                ],
            }
        except (OSError, ValueError) as exc:
            info["profileSummary"] = {"error": type(exc).__name__}

    key_files = (
        "assets.verified",
        "hajimi.me3",
        "core.me3",
        "batches/V15.me3",
        "batches/V24.me3",
        "batches/V25.me3",
        "steam-view/config/config.vdf",
        "dotnet/dotnet",
        "me3/bin/me3",
        "app/Deck.dll",
        "webui/app/DeckWeb.dll",
        "webui/app/NightreignModLauncher.Core.dll",
        "webui/app/NightreignModLauncher.Infrastructure.dll",
    )
    for rel in key_files:
        p = project_root / rel
        if p.is_file():
            entry: dict[str, Any] = {"exists": True, "size": p.stat().st_size}
            if rel.endswith(".dll"):
                entry["sha256Prefix"] = _sha256_prefix(p)
            info["files"][rel] = entry
        else:
            info["files"][rel] = {"exists": False}

    if data_dir:
        ini = data_dir / "Runtime/Native/SeamlessCoop/nrsc_settings.ini"
        if _is_safe_file(ini):
            try:
                text = ini.read_text("utf-8-sig")
                vals = re.findall(r"(?mi)^[ \t]*save_file_extension[ \t]*=([^\r\n]*)", text)
                info["saveExtension"] = ",".join(v.strip() for v in vals)
            except (OSError, UnicodeError):
                info["saveExtension"] = "<unreadable>"
    return info


def _inspect_runtimes(project_root: Path) -> dict[str, Any]:
    results: dict[str, Any] = {}
    local_dotnet = project_root / "dotnet/dotnet"
    if local_dotnet.is_file():
        rc, out = _run_probe([str(local_dotnet), "--list-runtimes"])
        results["localDotnet"] = {"exists": True, "rc": rc, "output": out}
    else:
        results["localDotnet"] = {"exists": False, "rc": 127, "output": "missing"}
    sys_dotnet = shutil.which("dotnet")
    if sys_dotnet:
        rc, out = _run_probe([sys_dotnet, "--version"])
        results["systemDotnet"] = {"exists": True, "rc": rc, "output": out}
    else:
        results["systemDotnet"] = {"exists": False, "rc": 127, "output": "not in PATH"}
    local_me3 = project_root / "me3/bin/me3"
    if local_me3.is_file():
        rc, out = _run_probe([str(local_me3), "--version"])
        results["me3"] = {"exists": True, "rc": rc, "output": out}
    else:
        results["me3"] = {"exists": False, "rc": 127, "output": "missing"}
    for tool in ("bwrap", "flatpak", "xdotool"):
        found = shutil.which(tool)
        results[tool] = {"exists": bool(found)}
    if shutil.which("flatpak"):
        rc, out = _run_probe(["flatpak", "info", "com.google.Chrome"])
        results["flatpakChrome"] = {"ok": rc == 0, "rc": rc, "output": out}
    return results


def _read_deck_readiness(project_root: Path) -> dict[str, Any]:
    """Query deck.readiness() and deck.make_profile(check=False) safely without launching."""
    out: dict[str, Any] = {"issues": [], "profileError": ""}
    try:
        import deck
        prev_root = deck.ROOT
        try:
            if project_root == prev_root:
                out["issues"] = list(deck.readiness())
            else:
                out["issues"] = []
        finally:
            pass
        try:
            deck.make_profile(project_root, check=False)
        except Exception as exc:
            out["profileError"] = sanitize_text(f"{type(exc).__name__}: {exc}")
    except Exception as exc:
        out["importError"] = sanitize_text(f"{type(exc).__name__}: {exc}")
    return out


def _build_highlights(report: dict[str, Any]) -> list[str]:
    highlights: list[str] = []
    runtimes = report.get("runtimes", {})
    files = report.get("meta", {}).get("files", {})
    steam = report.get("steam", {})
    prof = report.get("meta", {}).get("profileSummary", {})
    readiness = report.get("readiness", {})
    errors = report.get("recentBridgeErrors", [])

    if not runtimes.get("localDotnet", {}).get("exists"):
        highlights.append("缺少本地 .NET 8 运行时（~/HajimiDeck/dotnet/dotnet），会导致账号服务、联机大厅和皮肤接口报错。")
    if not runtimes.get("me3", {}).get("exists"):
        highlights.append("缺少 ME3 加载器（~/HajimiDeck/me3/bin/me3），无法生成配置或启动游戏。")

    native_count = prof.get("enabledNativePlugins")
    if isinstance(native_count, int) and native_count not in (24, 25):
        highlights.append(f"当前基米包启用原生插件数为 {native_count}（已适配为 24 或 25），可能与本掌机版不匹配。")
    if readiness.get("profileError"):
        highlights.append(f"模组配置校验失败：{readiness['profileError']}")

    found_games = steam.get("foundGames", [])
    internal_ok = any(g.get("isDefaultInternal") and g.get("hasExe") for g in found_games)
    external_games = [g for g in found_games if not g.get("isDefaultInternal") and g.get("hasExe")]
    if not internal_ok and external_games:
        highlights.append("《黑夜君临》安装在外置 Steam 库（如 SD 卡），但当前版本仅检查内盘默认 Steam 库，会触发“启动条件未满足/找不到文件”。")
    elif not found_games and not report.get("preview"):
        highlights.append("未在任何 Steam 库中检测到《黑夜君临》（AppID 2622380）。")

    if not steam.get("hasProton11Internal") and not report.get("preview"):
        installed = steam.get("installedProtons") or []
        hint = f"（当前检测到：{', '.join(installed[:4])}）" if installed else ""
        highlights.append(f"内盘未检测到 Proton 11.0{hint}，会触发“启动条件未满足”。")

    if not steam.get("compatdataPfxPaths") and not report.get("preview"):
        highlights.append("未检测到 2622380 的 Proton 前缀（compatdata/2622380/pfx），需先在 Steam 启动一次原版游戏初始化。")

    for issue in readiness.get("issues", []):
        msg = f"启动预检未通过：{issue}"
        if msg not in highlights:
            highlights.append(msg)

    if not files.get("webui/app/NightreignModLauncher.Core.dll", {}).get("exists") or \
       not files.get("webui/app/NightreignModLauncher.Infrastructure.dll", {}).get("exists"):
        highlights.append("缺少原版基米包 Core/Infrastructure DLL（webui/app/），原版账号与联机服务无法启动。")

    if errors:
        highlights.append(f"近期捕获到 {len(errors)} 条后端错误记录（最后一条：{errors[-1]}）。")

    if not highlights:
        highlights.append("未发现明显环境缺失；如仍有故障，请结合下方体检结果和日志尾部进一步排查。")
    return highlights


def collect_diagnostics(
    project_root: Path | str | None = None,
    webroot: Path | str | None = None,
    *,
    preview: bool = False,
    steam_root: Path | str | None = None,
    memory_errors: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Collect a full sanitized diagnostic report without reading credentials or saves."""
    project = Path(project_root or PROJECT_ROOT).resolve()
    home = Path.home()
    requested_webroot = Path(webroot).resolve() if webroot else None
    launcher_conf = ""
    conf_file = project / "launcher-root.conf"
    if _is_safe_file(conf_file):
        try:
            raw_conf = conf_file.read_text("utf-8").strip()
            launcher_conf = sanitize_text(raw_conf, home=home)
            if not requested_webroot and "=" in raw_conf:
                key, value = raw_conf.split("=", 1)
                fields = shlex.split(value)
                if key == "HAJIMI_LAUNCHER_ROOT" and len(fields) == 1 and Path(fields[0]).is_absolute():
                    requested_webroot = Path(fields[0]) / "WebRoot"
        except (OSError, ValueError):
            pass

    data_dir = project / "Data" if (project / "Data").is_dir() else None
    if data_dir is None and requested_webroot and (requested_webroot.parent / "Data").is_dir():
        data_dir = requested_webroot.parent / "Data"

    effective_preview = bool(preview or os.name == "nt")
    steam_base = Path(steam_root) if steam_root else (home / ".local/share/Steam")

    doctor_report: dict[str, Any] = {}
    try:
        from webui import doctor
        doctor_report = doctor.run_doctor(project, requested_webroot, preview=effective_preview, probe_rpc=False)
    except Exception as exc:
        doctor_report = {"overall": "ERROR", "error": sanitize_text(f"{type(exc).__name__}: {exc}", home=home)}

    file_errors = _read_tail_lines(project / "launch-logs/bridge-errors.log", max_lines=60, home=home)
    merged_errors = list(file_errors)
    if memory_errors:
        for item in memory_errors:
            clean = sanitize_text(str(item), home=home)
            if clean and clean not in merged_errors:
                merged_errors.append(clean)
    merged_errors = merged_errors[-60:]

    report: dict[str, Any] = {
        "schema": "HajimiDeck.DiagnosticReport.v1",
        "generatedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "preview": effective_preview,
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
        },
        "paths": {
            "projectRoot": sanitize_text(str(project), home=home),
            "webroot": sanitize_text(str(requested_webroot), home=home) if requested_webroot else "",
            "dataDir": sanitize_text(str(data_dir), home=home) if data_dir else "",
            "launcherRootConf": launcher_conf,
        },
        "meta": _inspect_release_and_profile(project, data_dir),
        "runtimes": _inspect_runtimes(project),
        "readiness": _read_deck_readiness(project),
        "steam": _inspect_steam_and_game(steam_base, home),
        "doctor": doctor_report,
        "recentBridgeErrors": merged_errors,
        "recentStartupLog": _read_tail_lines(project / "launch-logs/startup.log", max_lines=60, home=home),
        "recentStaggerLog": _read_tail_lines(project / "run-profile/v24-stagger.log", max_lines=40, home=home),
    }
    report["highlights"] = _build_highlights(report)
    return report


def format_report_text(report: dict[str, Any]) -> str:
    """Format diagnostic report as a human-readable, shareable plain text document."""
    lines: list[str] = [
        "========================================================================",
        "HajimiDeck 排障日志报告（已脱敏，不含密码、令牌、存档或私聊）",
        f"生成时间：{report.get('generatedAt', '')}",
        f"平台：{report.get('platform', {}).get('system', '')} "
        f"{report.get('platform', {}).get('release', '')} "
        f"({report.get('platform', {}).get('machine', '')}) | "
        f"Python {report.get('platform', {}).get('python', '')}",
        f"WebUI 版本：{report.get('meta', {}).get('webuiVersion', '') or '未知'} | "
        f"原版基米包：{json.dumps(report.get('meta', {}).get('release', {}), ensure_ascii=False)}",
        "========================================================================",
        "",
        "【1. 自动诊断摘要】",
    ]
    for idx, item in enumerate(report.get("highlights", []), 1):
        lines.append(f"  {idx}. {item}")

    lines.extend(["", "【2. 路径与安装配置】"])
    for key, value in report.get("paths", {}).items():
        lines.append(f"  {key}: {value or '(空)'}")
    prof = report.get("meta", {}).get("profileSummary", {})
    lines.append(f"  profileSummary: {json.dumps(prof, ensure_ascii=False)}")
    lines.append(f"  saveExtension: {report.get('meta', {}).get('saveExtension') or '(未检测到)'}")

    lines.extend(["", "【3. 运行时与关键组件】"])
    for name, val in report.get("runtimes", {}).items():
        lines.append(f"  {name}: {json.dumps(val, ensure_ascii=False)}")
    lines.append("  关键文件:")
    for name, val in report.get("meta", {}).get("files", {}).items():
        lines.append(f"    - {name}: {json.dumps(val, ensure_ascii=False)}")

    lines.extend(["", "【4. Steam 库、游戏与 Proton 检测】"])
    steam = report.get("steam", {})
    lines.append(f"  defaultSteamApps: {steam.get('defaultSteamApps', '')}")
    lines.append(f"  librariesScanned: {json.dumps(steam.get('librariesScanned', []), ensure_ascii=False)}")
    lines.append(f"  foundGames: {json.dumps(steam.get('foundGames', []), ensure_ascii=False)}")
    lines.append(f"  hasProton11Internal: {steam.get('hasProton11Internal')}")
    lines.append(f"  installedProtons: {json.dumps(steam.get('installedProtons', []), ensure_ascii=False)}")
    lines.append(f"  compatdataPfxPaths: {json.dumps(steam.get('compatdataPfxPaths', []), ensure_ascii=False)}")
    lines.append(f"  deck.readiness: {json.dumps(report.get('readiness', {}), ensure_ascii=False)}")

    lines.extend(["", "【5. Doctor 体检结果】"])
    doc = report.get("doctor", {})
    lines.append(f"  overall: {doc.get('overall', '')}")
    for check in doc.get("checks", []):
        lines.append(f"  [{check.get('status', '')}] {check.get('title', '')}: {check.get('message', '')}")
        if check.get("suggestion"):
            lines.append(f"      建议: {check['suggestion']}")

    lines.extend(["", "【6. 近期后端报错日志（bridge-errors.log）】"])
    bridge_errs = report.get("recentBridgeErrors", [])
    lines.extend([f"  {row}" for row in bridge_errs] if bridge_errs else ["  (无记录)"])

    lines.extend(["", "【7. 近期启动日志（startup.log 尾部）】"])
    startup = report.get("recentStartupLog", [])
    lines.extend([f"  {row}" for row in startup] if startup else ["  (无记录)"])

    stagger = report.get("recentStaggerLog", [])
    if stagger:
        lines.extend(["", "【8. 延迟加载队列日志（v24-stagger.log 尾部）】"])
        lines.extend([f"  {row}" for row in stagger])

    lines.append("")
    return "\n".join(lines)


def collect_and_save(
    project_root: Path | str | None = None,
    webroot: Path | str | None = None,
    *,
    preview: bool = False,
    output_dir: Path | str | None = None,
    copy_to_desktop: bool = True,
    memory_errors: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Collect diagnostics and write a sanitized .txt report to Diagnostics (and optionally Desktop)."""
    project = Path(project_root or PROJECT_ROOT).resolve()
    report = collect_diagnostics(project, webroot, preview=preview, memory_errors=memory_errors)
    text = format_report_text(report)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"hajimi-diag-{stamp}.txt"

    saved_path = ""
    desktop_path = ""
    written_bytes = len(text.encode("utf-8"))

    if not preview or output_dir is not None:
        base_dir = Path(output_dir).resolve() if output_dir else (project / "Diagnostics")
        if base_dir.exists() and base_dir.is_symlink():
            raise OSError("诊断目录不可为符号链接")
        base_dir.mkdir(parents=True, exist_ok=True)
        target = _safe_child(base_dir, filename)
        if target is None:
            raise OSError("诊断文件路径不安全")
        written_bytes = _atomic_write_text(target, text)
        saved_path = str(target)

        if copy_to_desktop and not preview and os.name == "posix":
            desktop = Path.home() / "Desktop"
            if _is_safe_dir(desktop):
                desk_target = _safe_child(desktop, f"HajimiDeck-排障日志-{stamp}.txt")
                if desk_target is not None:
                    try:
                        _atomic_write_text(desk_target, text)
                        desktop_path = str(desk_target)
                    except OSError:
                        pass

    return {
        "ok": True,
        "schema": report["schema"],
        "generatedAt": report["generatedAt"],
        "path": saved_path,
        "desktopPath": desktop_path,
        "bytes": written_bytes,
        "highlights": report["highlights"],
        "overall": report.get("doctor", {}).get("overall", ""),
        "summaryText": text,
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="收集 HajimiDeck 脱敏排障日志")
    parser.add_argument("--project-root", type=Path, default=PROJECT_ROOT, help="HajimiDeck 安装目录")
    parser.add_argument("--webroot", type=Path, default=None, help="原版 WebRoot 路径")
    parser.add_argument("--output-dir", type=Path, default=None, help="指定输出目录")
    parser.add_argument("--no-desktop", action="store_true", help="不额外复制到桌面")
    parser.add_argument("--stdout", action="store_true", help="将完整报告直接打印到终端")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出完整报告")
    parser.add_argument("--preview", action="store_true", help="预览只读模式")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.json:
        report = collect_diagnostics(args.project_root, args.webroot, preview=args.preview)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    result = collect_and_save(
        args.project_root,
        args.webroot,
        preview=args.preview,
        output_dir=args.output_dir,
        copy_to_desktop=not args.no_desktop,
    )
    if args.stdout:
        print(result["summaryText"])
        return 0

    print("HajimiDeck 排障日志已收集完成（已自动脱敏）")
    print("-" * 60)
    for idx, item in enumerate(result["highlights"], 1):
        print(f"{idx}. {item}")
    print("-" * 60)
    if result["desktopPath"]:
        print(f"桌面副本：{result['desktopPath']}")
    if result["path"]:
        print(f"日志路径：{result['path']}")
    else:
        print("（预览模式未写入磁盘，可加 --stdout 查看完整内容）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
