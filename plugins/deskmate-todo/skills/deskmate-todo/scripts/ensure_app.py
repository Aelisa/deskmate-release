#!/usr/bin/env python3
"""DeskMate 冷启动引导器：探测 → 缺失则修复/安装 → 复验。

定位
----
app/updater.py 负责「程序活着时」的自更新，设计口径是 AI 与技能不下载、不执行 exe。
但主程序缺失（自动更新中断、误删）时它无法自举 —— 本脚本只补这一个冷启动缺口：
确保有一个可用的 DeskMate.exe，供后续 --import 使用。程序装好后，日常更新仍走程序自身。

安全口径（与 app/updater.py 完全一致，不另写一套）
----
* 清单双源取回后做字节级比对，不一致立即中止，不取先到的那个。
* HTTPS + 域名白名单，重定向目标重新校验。
* 安装包 size 与 sha256 双校验通过才落盘、才安装。
* 静默安装参数与 updater._run_installer 一致：/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPDATE=1。

用法
----
  python ensure_app.py probe [--json] [--online] [--exe PATH]
  python ensure_app.py ensure [--from STAGE] [--dry-run] [--force-download]
                              [--no-launch] [--exe PATH] [--json]
  python ensure_app.py update [--json] [--check-only] [--dry-run]
                              [--wait SECONDS] [--no-launch] [--exe PATH]
  python ensure_app.py update-status [--json]

所有网络 / 进程动作可注入（fetcher / runner / launcher / running / trigger），
离线测试不联网、不真安装。
退出码：0 成功 / 10 探测失败 / 11 清单或版本检查失败 / 12 下载校验失败 /
        13 安装失败 / 14 复验失败 / 15 参数错误。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

SCHEMA = 1

# --- 与 app/updater.py 对齐的安全常量 ---
MANIFEST_URLS = (
    "https://raw.githubusercontent.com/Aelisa/deskmate-release/main/latest.json",
    "https://gitee.com/LZTZT/deskmate-release/raw/master/latest.json",
)
ALLOWED_HOSTS = {
    "raw.githubusercontent.com", "github.com", "objects.githubusercontent.com",
    "gitee.com", "raw.giteeusercontent.com", "foruda.gitee.com", "cdn.jsdelivr.net",
}
MANIFEST_TIMEOUT = 5
DOWNLOAD_TIMEOUT = 300
MAX_ASSET_BYTES = 200 * 1024 * 1024
INSTALLER_NAME = "DeskMate-Setup.exe"
STAGES = ("probe", "restore", "manifest", "download", "verify", "install", "verify_install", "done")
EXIT = {
    "probe": 10, "manifest": 11, "download": 12,
    "verify": 12, "install": 13, "verify_install": 14, "args": 15,
}
MIN_APP_VERSION = (1, 1, 21)
# 程序自更新能力的可信起点：1.1.27 及之前 updater 漏登记 GitHub 附件重定向域名，
# 下载恒失败（见 app/updater.py 的 ALLOWED_HOSTS 注释）。低于此版本不能把升级
# 交给程序自己，必须由技能兜底覆盖装。
SELF_UPDATE_MIN_VERSION = (1, 1, 28)
# pending 包有效期：超过即丢弃重下，避免把过时安装包装上去。
PENDING_MAX_AGE_DAYS = 7
UPDATE_STATE_NAME = "ensure-update.json"


class EnsureAbort(Exception):
    """清单不合法或双源不一致：中止，不动本机任何二进制。"""


# ---------------------------------------------------------------- 路径
def data_dir() -> Path:
    base = os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
    return Path(base) / "DeskMate"


def state_path() -> Path:
    return data_dir() / "ensure-state.json"


def update_state_path() -> Path:
    """技能自己的升级状态，绝不与程序侧 update-state.json 混用。"""
    return data_dir() / UPDATE_STATE_NAME


def programs_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    return Path(base) / "Programs"


def primary_dir() -> Path:
    return programs_dir() / "DeskMate"


def primary_exe() -> Path:
    return primary_dir() / "DeskMate.exe"


def backup_dirs() -> list[Path]:
    """自动更新留下的备份目录；只作恢复源，不算「已安装」。"""
    try:
        return sorted(p for p in programs_dir().glob("DeskMate.bak_*") if p.is_dir())
    except OSError:
        return []


def _now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- 版本
def parse_version(text: str) -> tuple[int, int, int]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(text))
    if not m:
        raise ValueError(f"非法版本号: {text!r}")
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def version_gt(a: str, b: str) -> bool:
    """三段整数比较，禁止字符串比较（1.1.9 vs 1.1.20 会判反）。"""
    return parse_version(a) > parse_version(b)


def exe_is_running() -> bool:
    """判本机 DeskMate 主进程是否活着；注入点用于离线测试。

    只做只读探测，不杀进程。Windows 用 tasklist 精确匹配进程名，
    非 Windows 恒 False（该技能只服务于 Windows 客户端）。
    """
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq DeskMate.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="replace", timeout=10,
        )
        return "DeskMate.exe" in (r.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def exe_version(exe: Path) -> str | None:
    """只读探测：跑 --version 拿版本号；失败返回 None。"""
    if not exe.is_file():
        return None
    try:
        r = subprocess.run(
            [str(exe), "--version"], capture_output=True, text=True,
            errors="replace", timeout=15,
        )
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"(\d+\.\d+\.\d+)", out)
        return m.group(1) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


def _version_ok(ver: str | None) -> bool:
    if not ver:
        return False
    try:
        return parse_version(ver) >= MIN_APP_VERSION
    except ValueError:
        return False


# ---------------------------------------------------------------- 探测
def _offline_fallback_hint() -> dict:
    """程序缺失且恢复/安装失败时的降级出口：直接写本机 data.db，不让写入任务中断。"""
    return {
        "script": str(Path(__file__).with_name("offline_import.py")),
        "supports": ["import"],
        "note": "恢复/安装失败或无法联网时不要中止写入任务：用 offline_import.py "
                "--import <标准导入JSON> 直接写本机 data.db（仅待办/便签/日程），"
                "会写出 last-import.json 回执；随后如实说明程序未安装、数据已落本机。",
    }


def probe(exe_override: str | None = None, *, online: bool = False,
          fetcher=None) -> dict:
    """返回统一探测结果。判定口径：只有主目录可用 exe 才算「已安装」。

    online=True 时额外读双源清单比对最新版本，写入 outdated / update_route /
    latest_version 字段；清单失败只记 version_check_error，不改变本机 verdict。
    """
    primary = primary_exe()
    pv = exe_version(primary)
    ok = _version_ok(pv)

    override_ok = False
    override_path = ""
    usable_ver = pv or ""
    if exe_override:
        p = Path(exe_override)
        ov = exe_version(p)
        if _version_ok(ov):
            override_ok, override_path = True, str(p)
            usable_ver = ov or usable_ver

    backups: list[dict] = []
    for d in backup_dirs():
        exe = d / "DeskMate.exe"
        ver = exe_version(exe)
        if not ver:
            continue
        try:
            rank = parse_version(ver)
        except ValueError:
            rank = (0, 0, 0)
        backups.append({"path": str(d), "exe": str(exe), "version": ver, "_rank": rank})
    backups.sort(key=lambda b: b["_rank"], reverse=True)
    for b in backups:
        b.pop("_rank", None)

    if ok:
        verdict, usable = "ok", str(primary)
    elif override_ok:
        verdict, usable = "portable", override_path
    elif backups:
        verdict, usable = "missing_primary", backups[0]["exe"]
    else:
        verdict, usable = "no_program", ""

    snap = {
        "verdict": verdict,
        "needs_ensure": verdict in ("missing_primary", "no_program"),
        "usable_exe": usable,
        "primary_exe": str(primary),
        "primary_version": pv or "",
        "local_version": usable_ver,
        "primary_ok": ok,
        "portable_ok": override_ok,
        "backups": backups,
        "app_data": str(data_dir()),
        "checked_at": _now_iso(),
    }
    if verdict in ("missing_primary", "no_program"):
        snap["offline_fallback"] = _offline_fallback_hint()

    # 在线版本比对：失败不影响本机探测结论，只记原因（离线仍可用技能）。
    snap.update({
        "latest_version": "", "outdated": False, "update_route": "",
        "self_update_capable": False, "version_check_error": "",
    })
    if online:
        try:
            doc = load_manifest(fetcher=fetcher)
            problem = validate_manifest(doc)
            if problem:
                raise EnsureAbort(problem)
            latest = str(doc["version"])
            snap["latest_version"] = latest
            if usable_ver:
                capable = parse_version(usable_ver) >= SELF_UPDATE_MIN_VERSION
                snap["self_update_capable"] = capable
                snap["outdated"] = version_gt(latest, usable_ver)
                if snap["outdated"]:
                    snap["update_route"] = "program" if capable else "skill"
        except EnsureAbort as exc:
            snap["version_check_error"] = str(exc)
    return snap


# ---------------------------------------------------------------- 状态
def default_state() -> dict:
    return {
        "schema": SCHEMA, "stage": "idle", "ok": False,
        "verdict": "", "usable_exe": "", "installer": "",
        "manifest_version": "", "failed_at": "", "last_error": "",
        "started_at": "", "finished_at": "",
    }


def load_state() -> dict:
    try:
        raw = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_state()
    if not isinstance(raw, dict):
        return default_state()
    st = default_state()
    st.update({k: v for k, v in raw.items() if k in st})
    return st


def save_state(st: dict) -> None:
    st = dict(st)
    st["schema"] = SCHEMA
    if st.get("stage") not in STAGES:
        st["stage"] = "idle"
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(st, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- 升级状态（技能私有）
def default_update_state() -> dict:
    return {
        "schema": SCHEMA, "state": "idle", "version": "",
        "installer": "", "sha256": "", "downloaded_at": "",
        "last_error": "", "last_applied_at": "",
    }


def load_update_state() -> dict:
    try:
        raw = json.loads(update_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_update_state()
    if not isinstance(raw, dict):
        return default_update_state()
    st = default_update_state()
    st.update({k: v for k, v in raw.items() if k in st})
    return st


def save_update_state(st: dict) -> None:
    st = dict(st)
    st["schema"] = SCHEMA
    path = update_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(st, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def pending_valid(st: dict, latest_version: str) -> tuple[bool, str]:
    """pending 包是否可用于安装：版本一致 + 文件在 + 哈希对 + 未过期。"""
    if st.get("state") != "pending":
        return False, "无待装状态"
    if st.get("version") != latest_version:
        return False, "pending 版本与最新清单不一致，需重下"
    installer = Path(str(st.get("installer", "")))
    if not installer.is_file():
        return False, "pending 安装包已不存在"
    if sha256_of(installer) != st.get("sha256"):
        return False, "pending 安装包哈希不符"
    try:
        at = dt.datetime.fromisoformat(str(st.get("downloaded_at", "")))
        age = dt.datetime.now().astimezone() - at
        if age > dt.timedelta(days=PENDING_MAX_AGE_DAYS):
            return False, f"pending 已超过 {PENDING_MAX_AGE_DAYS} 天，需重下"
    except ValueError:
        return False, "pending 下载时间非法"
    return True, ""


# ---------------------------------------------------------------- 清单（复用 updater 口径）
def _check_url(url: str) -> None:
    from urllib.parse import urlparse

    p = urlparse(url)
    if p.scheme != "https" or (p.hostname or "") not in ALLOWED_HOSTS:
        raise EnsureAbort(f"URL 不在白名单内: {url}")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _http_get(url: str, timeout: int) -> bytes:
    _check_url(url)
    opener = urllib.request.build_opener(_SafeRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": "DeskMate-Ensure/1.0"})
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


def load_manifest(urls=None, fetcher=None) -> dict:
    urls = tuple(urls or MANIFEST_URLS)
    if len(urls) < 2:
        raise EnsureAbort("清单源少于两个，无法交叉验证")
    get = fetcher or _http_get
    blobs: list[bytes] = []
    for url in urls:
        try:
            blobs.append(bytes(get(url, MANIFEST_TIMEOUT)))
        except Exception as exc:
            raise EnsureAbort(f"取清单失败 {url}: {exc}") from exc
    if blobs[0] != blobs[1]:
        raise EnsureAbort("双源 latest.json 字节不一致，中止")
    try:
        doc = json.loads(blobs[0].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise EnsureAbort(f"latest.json 非法: {exc}") from exc
    if not isinstance(doc, dict):
        raise EnsureAbort("latest.json 顶层不是对象")
    return doc


def validate_manifest(doc: dict) -> str:
    """返回空串表示可用；否则返回中止原因。"""
    if doc.get("schema") != SCHEMA:
        return f"schema={doc.get('schema')!r}，应为 {SCHEMA}"
    if doc.get("app") != "DeskMate" or doc.get("channel") != "stable":
        return "app/channel 不是 DeskMate/stable"
    try:
        parse_version(str(doc.get("version", "")))
    except ValueError as exc:
        return f"版本号非法: {exc}"
    sig = doc.get("signature") or {}
    if sig.get("alg", "none") != "none":
        return f"未知签名算法 {sig.get('alg')!r}"
    assets = doc.get("assets")
    if not isinstance(assets, list) or not assets:
        return "assets 为空或不是数组"
    for a in assets:
        if not isinstance(a, dict):
            return "assets 含非对象项"
        if a.get("name") not in (INSTALLER_NAME, "DeskMate-Portable.exe"):
            return f"未知资产名 {a.get('name')!r}"
        if not re.fullmatch(r"[0-9a-f]{64}", str(a.get("sha256", ""))):
            return f"{a.get('name')} 的 sha256 非法"
        if not isinstance(a.get("size"), int) or not 0 < a["size"] <= MAX_ASSET_BYTES:
            return f"{a.get('name')} 的 size 非法或超限"
        try:
            _check_url(str(a.get("url", "")))
        except EnsureAbort as exc:
            return str(exc)
    return ""


def choose_installer(doc: dict) -> dict | None:
    for a in doc.get("assets", []):
        if isinstance(a, dict) and a.get("name") == INSTALLER_NAME:
            return a
    return None


# ---------------------------------------------------------------- 下载 / 校验
def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_asset(asset: dict, dest: Path, fetcher=None) -> bool:
    get = fetcher or _http_get
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        blob = bytes(get(str(asset.get("url", "")), DOWNLOAD_TIMEOUT))
    except Exception:
        return False
    if len(blob) != asset.get("size") or len(blob) > MAX_ASSET_BYTES:
        part.unlink(missing_ok=True)
        return False
    if hashlib.sha256(blob).hexdigest() != asset.get("sha256"):
        part.unlink(missing_ok=True)
        return False
    try:
        part.write_bytes(blob)
        os.replace(part, dest)
    except OSError:
        part.unlink(missing_ok=True)
        return False
    return True


# ---------------------------------------------------------------- 安装 / 复验
def run_installer(installer: str) -> bool:
    try:
        r = subprocess.run(
            [installer, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1"],
            timeout=DOWNLOAD_TIMEOUT,
        )
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def launch_app(exe: str) -> bool:
    try:
        subprocess.Popen([exe], close_fds=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def restore_from_backup(backup_path: str) -> bool:
    """把最新备份目录整体拷回主目录；备份是完整安装（含 _internal），不能只拷 exe。"""
    src, dst = Path(backup_path), primary_dir()
    if not src.is_dir():
        return False
    try:
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst, dirs_exist_ok=True)
        return _version_ok(exe_version(primary_exe()))
    except OSError:
        return False


# ---------------------------------------------------------------- 主流程
def _result(st: dict, code: int, extra: dict | None = None) -> dict:
    out = dict(st)
    if extra:
        out.update(extra)
    if code != 0 and st.get("verdict") in ("missing_primary", "no_program"):
        out.setdefault("offline_fallback", _offline_fallback_hint())
    return {"exit": code, "data": out}


# ---------------------------------------------------------------- 版本升级
def trigger_program_update(exe: str, runner=None) -> bool:
    """调用程序自身的 --check-update：下载/安装仍由程序负责，技能只触发。"""
    run = runner or (lambda cmd: subprocess.run(
        cmd, capture_output=True, text=True, errors="replace",
        timeout=DOWNLOAD_TIMEOUT,
    ).returncode == 0)
    try:
        return bool(run([exe, "--check-update"]))
    except (OSError, subprocess.SubprocessError):
        return False


def download_for_upgrade(doc: dict, *, fetcher=None) -> tuple[str, str]:
    """下载并校验 pending 包。返回 (installer_path, error)；成功 error 为空。"""
    asset = choose_installer(doc)
    if asset is None:
        return "", "清单里没有安装包资产"
    version = str(doc["version"])
    install_dir = data_dir() / "ensure-updates" / re.sub(r"[^0-9A-Za-z._-]", "_", version)
    installer = install_dir / INSTALLER_NAME
    if installer.is_file() and sha256_of(installer) == asset["sha256"]:
        pass  # 断点复用
    elif not download_asset(asset, installer, fetcher=fetcher):
        return "", "下载失败或 size/sha256 不符"
    if not installer.is_file() or sha256_of(installer) != asset["sha256"]:
        return "", "落盘后复校验不一致"
    return str(installer), ""


def apply_pending(installer: str, *, runner=None, launcher=None,
                  is_running=None, wait_seconds: int = 0,
                  no_launch: bool = True) -> dict:
    """装 pending 包并复验。程序在运行则按 --wait 等待，仍占用则留 pending。"""
    running = is_running or exe_is_running
    if running():
        if wait_seconds > 0:
            import time
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline and running():
                time.sleep(1)
        if running():
            return {"ok": False, "reason": "DeskMate 正在运行，未执行安装", "busy": True}
    st = load_update_state()
    run = runner or run_installer
    if not run(installer):
        st.update(state="failed", last_error="静默安装失败（杀软拦截 / 非零退出）")
        save_update_state(st)
        return {"ok": False, "reason": st["last_error"], "busy": False}
    # 复验必须确认主目录出现可用 exe，避免"装了但没装上"。
    final = probe()
    if not final["primary_ok"]:
        st.update(state="failed", last_error="安装后主目录找不到可用 exe")
        save_update_state(st)
        return {"ok": False, "reason": st["last_error"], "busy": False}
    st.update(state="done", last_error="", last_applied_at=_now_iso())
    save_update_state(st)
    if not no_launch:
        (launcher or launch_app)(final["usable_exe"])
    return {"ok": True, "probe": final}


def update(args, *, fetcher=None, runner=None, launcher=None,
           is_running=None, trigger=None) -> dict:
    """版本升级入口：分层兜底。

    * 程序 ≥1.1.28：只触发程序自更新，技能不下载、不执行安装包。
    * 程序 <1.1.28：技能下载校验 → 程序未运行时静默覆盖装；运行中留 pending。
    * pending 包下次技能被调用时优先复验并应用（版本一致 + 哈希对 + 未过期）。
    """
    snap = probe(args.exe, online=True, fetcher=fetcher)
    # check-only 只读，不触发任何下载或安装
    if args.check_only:
        return _result({}, 0, {"probe": snap, "action": "check_only"})
    if snap["version_check_error"]:
        return _result({}, EXIT["manifest"],
                       {"probe": snap, "error": snap["version_check_error"]})
    if snap["needs_ensure"]:
        return _result({}, 0, {"probe": snap, "action": "needs_ensure"})
    if not snap["outdated"]:
        return _result({}, 0, {"probe": snap, "action": "already_latest"})
    if args.dry_run:
        return _result({}, 0, {"probe": snap, "action": "dry_run",
                               "would_do": snap["update_route"]})

    # 程序自己能更新：只触发，技能侧绝不下载/执行 exe。
    if snap["update_route"] == "program":
        ok = (trigger or (lambda e: trigger_program_update(e, runner=runner)))(
            snap["usable_exe"])
        if not ok:
            return _result({}, EXIT["manifest"],
                           {"probe": snap, "error": "触发程序自更新失败"})
        return _result({}, 0, {"probe": snap, "action": "triggered_program_update"})

    # 老版本：技能兜底。先看 pending 能否复用，否则下载。
    ups = load_update_state()
    valid, reason = pending_valid(ups, snap["latest_version"])
    if valid:
        installer = ups["installer"]
    else:
        doc = load_manifest(fetcher=fetcher)
        problem = validate_manifest(doc)
        if problem:
            return _result({}, EXIT["manifest"], {"probe": snap, "error": problem})
        installer, err = download_for_upgrade(doc, fetcher=fetcher)
        if err:
            return _result({}, EXIT["download"], {"probe": snap, "error": err})
        ups.update(state="pending", version=str(doc["version"]),
                   installer=installer, sha256=sha256_of(Path(installer)),
                   downloaded_at=_now_iso(), last_error="")
        save_update_state(ups)

    applied = apply_pending(installer, runner=runner, launcher=launcher,
                            is_running=is_running,
                            wait_seconds=getattr(args, "wait", 0),
                            no_launch=getattr(args, "no_launch", True))
    if applied.get("busy"):
        return _result(ups, 0, {"probe": snap, "action": "pending_install",
                                "reason": applied["reason"],
                                "installer": installer})
    if not applied["ok"]:
        return _result(load_update_state(), EXIT["install"],
                       {"probe": snap, "error": applied["reason"]})
    return _result(load_update_state(), 0,
                   {"probe": applied["probe"], "action": "upgraded"})


def update_status() -> dict:
    st = load_update_state()
    valid, reason = pending_valid(st, st.get("version", ""))
    return {
        "state": st["state"], "version": st["version"],
        "downloaded_at": st["downloaded_at"],
        "last_applied_at": st["last_applied_at"],
        "last_error": st["last_error"],
        "pending_valid": valid, "pending_reason": reason,
    }


def ensure(args, *, fetcher=None, runner=None, launcher=None) -> dict:
    st = load_state()
    st["started_at"] = st.get("started_at") or _now_iso()
    st["last_error"] = ""

    # 阶段 1：探测（每次都做，保证结果反映当前真实状态）
    snap = probe(args.exe)
    st.update({"verdict": snap["verdict"], "usable_exe": snap["usable_exe"]})
    if not snap["needs_ensure"]:
        st.update(stage="done", ok=True, finished_at=_now_iso(), failed_at="")
        save_state(st)
        return _result(st, 0, {"probe": snap, "action": "already_ok"})

    if args.dry_run:
        plan = "restore_from_backup" if snap["backups"] and not args.force_download else "download_install"
        return _result(st, 0, {"probe": snap, "action": "dry_run", "would_do": plan})

    from_stage = args.from_stage or ""

    # 阶段 2：有备份优先本地恢复（秒级、无网络、风险最低）
    if snap["backups"] and not args.force_download:
        st["stage"] = "restore"
        save_state(st)
        if from_stage not in ("manifest", "download", "verify", "install"):
            if restore_from_backup(snap["backups"][0]["path"]):
                snap2 = probe(args.exe)
                st.update(stage="done", ok=True, usable_exe=snap2["usable_exe"],
                          finished_at=_now_iso(), failed_at="")
                save_state(st)
                return _result(st, 0, {"probe": snap2, "action": "restored_from_backup"})
        # 恢复失败则降级为下载安装，继续往下走

    # 阶段 3：清单（双源字节比对 + 合法性校验）
    if from_stage not in ("download", "verify", "install"):
        st["stage"] = "manifest"
        save_state(st)
        try:
            doc = load_manifest(fetcher=fetcher)
            problem = validate_manifest(doc)
            if problem:
                raise EnsureAbort(problem)
        except EnsureAbort as exc:
            st.update(stage="failed", failed_at="manifest", last_error=str(exc))
            save_state(st)
            return _result(st, EXIT["manifest"], {"error": str(exc)})
        st["manifest_version"] = str(doc["version"])
        save_state(st)
        # 写本地清单缓存，供 --from download/verify/install 断点续跑复用
        try:
            cache = data_dir() / "updates" / "manifest.json"
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        except OSError:
            pass
    else:
        # 断点续跑：从本地缓存的清单重建，避免重复联网
        cached = data_dir() / "updates" / "manifest.json"
        try:
            doc = json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            st.update(stage="failed", failed_at="manifest",
                      last_error="断点续跑找不到本地清单缓存，请从 manifest 阶段重跑")
            save_state(st)
            return _result(st, EXIT["manifest"], {"error": st["last_error"]})
    asset = choose_installer(doc)
    if asset is None:
        st.update(stage="failed", failed_at="manifest", last_error="清单里没有安装包资产")
        save_state(st)
        return _result(st, EXIT["manifest"], {"error": st["last_error"]})

    # 阶段 4：下载 + 落盘前校验
    install_dir = data_dir() / "updates" / re.sub(r"[^0-9A-Za-z._-]", "_", str(doc["version"]))
    installer = install_dir / INSTALLER_NAME
    if from_stage not in ("verify", "install"):
        st["stage"] = "download"
        save_state(st)
        if installer.is_file() and sha256_of(installer) == asset["sha256"]:
            pass  # 断点复用
        elif not download_asset(asset, installer, fetcher=fetcher):
            st.update(stage="failed", failed_at="download",
                      last_error="下载失败或 size/sha256 不符")
            save_state(st)
            return _result(st, EXIT["download"], {"error": st["last_error"]})

    # 阶段 5：落盘后复校验
    if from_stage != "install":
        st["stage"] = "verify"
        save_state(st)
        if not installer.is_file() or sha256_of(installer) != asset["sha256"]:
            st.update(stage="failed", failed_at="verify", last_error="落盘后复校验不一致")
            save_state(st)
            return _result(st, EXIT["verify"], {"error": st["last_error"]})

    # 阶段 6：静默安装
    st.update(stage="install", installer=str(installer))
    save_state(st)
    run = runner or run_installer
    if not run(str(installer)):
        st.update(stage="failed", failed_at="install",
                  last_error="静默安装失败（杀软拦截 / 非零退出）")
        save_state(st)
        return _result(st, EXIT["install"], {"error": st["last_error"]})

    # 阶段 7：复验 + 可选启动
    st["stage"] = "verify_install"
    save_state(st)
    final = probe(args.exe)
    if not final["primary_ok"] and not final["portable_ok"]:
        st.update(stage="failed", failed_at="verify_install",
                  last_error="安装后找不到可用 exe")
        save_state(st)
        return _result(st, EXIT["verify_install"], {"error": st["last_error"]})
    if not args.no_launch:
        (launcher or launch_app)(final["usable_exe"])

    st.update(stage="done", ok=True, usable_exe=final["usable_exe"],
              finished_at=_now_iso(), failed_at="")
    save_state(st)
    return _result(st, 0, {"probe": final, "action": "installed"})


def main() -> int:
    p = argparse.ArgumentParser(description="DeskMate 冷启动引导器 / 版本升级器")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("probe", help="只探测，不改动本机")
    pr.add_argument("--json", action="store_true")
    pr.add_argument("--exe", default=None, help="用户提供的便携版 exe 路径")
    pr.add_argument("--online", action="store_true", help="额外比对官方最新版本")

    en = sub.add_parser("ensure", help="探测 → 缺失则恢复/安装 → 复验")
    en.add_argument("--from", dest="from_stage", default="",
                    help="从指定阶段续跑：restore/manifest/download/verify/install")
    en.add_argument("--dry-run", action="store_true", help="只打印计划，不下载不安装")
    en.add_argument("--force-download", action="store_true", help="忽略备份，强制下载安装")
    en.add_argument("--no-launch", action="store_true", help="安装后不启动程序")
    en.add_argument("--exe", default=None)
    en.add_argument("--json", action="store_true")

    up = sub.add_parser("update", help="版本检测 → 分层升级（程序自更新 / 技能兜底）")
    up.add_argument("--check-only", action="store_true", help="只检测版本，不下载不安装")
    up.add_argument("--dry-run", action="store_true", help="只打印计划")
    up.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                    help="等待程序退出的秒数，0 表示不等待")
    up.add_argument("--no-launch", action="store_true", help="装完不启动程序")
    up.add_argument("--exe", default=None)
    up.add_argument("--json", action="store_true")

    us = sub.add_parser("update-status", help="只读查看 pending 升级包状态")
    us.add_argument("--json", action="store_true")

    args = p.parse_args()
    if args.cmd == "probe":
        snap = probe(args.exe, online=args.online)
        if args.json:
            print(json.dumps(snap, ensure_ascii=False, indent=2))
        else:
            tail = (f" latest={snap['latest_version'] or '(unknown)'}"
                    f" outdated={snap['outdated']}")
            print(f"verdict={snap['verdict']} usable={snap['usable_exe'] or '(none)'}"
                  + (tail if args.online else ""))
        return 0 if snap["needs_ensure"] is False else 10

    if args.cmd == "update-status":
        st = update_status()
        if args.json:
            print(json.dumps(st, ensure_ascii=False, indent=2))
        else:
            print(f"state={st['state']} version={st['version'] or '-'} "
                  f"pending_valid={st['pending_valid']}")
        return 0

    if args.cmd == "update":
        out = update(args)
        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            data = out["data"]
            snap = data.get("probe", {})
            print(f"action={out.get('action', '-')} "
                  f"local={snap.get('local_version') or '-'} "
                  f"latest={snap.get('latest_version') or '-'}")
            if out.get("error"):
                print(f"error={out['error']}", file=sys.stderr)
        return out["exit"]

    out = ensure(args)
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        data = out["data"]
        print(f"stage={data.get('stage')} action={out.get('action', '-')} "
              f"exe={data.get('usable_exe') or '(none)'}")
        if out.get("error"):
            print(f"error={out['error']}", file=sys.stderr)
    return out["exit"]


if __name__ == "__main__":
    sys.exit(main())
