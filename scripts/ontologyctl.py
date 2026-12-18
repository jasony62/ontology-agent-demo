#!/usr/bin/env python3
"""本体服务运维 CLI（003 批次 REQ-04/REQ-07：统一管理命令）。

聚合 REST API（正式变更入口）+ git（版本管理/回滚）+ MCP（进程探测/热重载触发）。

用法（在项目根执行）:
    .venv/bin/python scripts/ontologyctl.py status                  # 服务 + 本体 + MCP 状态
    .venv/bin/python scripts/ontologyctl.py reload                  # API reload + MCP 热重载
    .venv/bin/python scripts/ontologyctl.py commit -m "新增合规任务" # 本体变更入 git + tag
    .venv/bin/python scripts/ontologyctl.py diff                    # 未提交变更预览
    .venv/bin/python scripts/ontologyctl.py rollback [tag]          # 回滚本体文件并 reload
    .venv/bin/python scripts/ontologyctl.py log                     # git log + changelog
默认输出单行 JSON，`--pretty` / `-p` 缩进美化；`--json` 是兼容别名（默认已输出 JSON）。
失败写 stdout 统一形状 `{"ok":false,"error_code":…,"error":…,"fix":…}`，退出码见 `--help` 末尾。

约定：
    API_BASE          环境变量 DOUBAO_API_BASE（默认 http://127.0.0.1:8000）
    权威源            ONTOLOGY_GIT_ROOT（git 仓库根，默认 = 脚本所在目录的上级 = 项目根）
    MCP 进程          命令行 mcp/mcp_server.py 探测（Unix pgrep / Windows PowerShell）
                      + 端口 9000 socket 探测（只读，不依赖服务；探测手段缺失时降级为未知）
"""

import argparse
import json
import os
import re
import subprocess
import sys
import traceback
from datetime import datetime

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
API_BASE = os.environ.get("DOUBAO_API_BASE", "http://127.0.0.1:8000").rstrip("/")
GIT_ROOT = os.environ.get("ONTOLOGY_GIT_ROOT", PROJECT_ROOT)

# 直接以脚本方式运行时，项目根不在 sys.path 上（脚本目录才是），
# 这里补上，domain 子命令需要 import config / domains.installer。
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
# 同目录的 cli_contract 按脚本加载时也要能 import（测试用 importlib 从路径加载）。
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import cli_contract  # noqa: E402 —— 依赖上面的 sys.path 补充

# 本体相关文件（git add / rollback 范围）
ONTO_FILES = [
    "domains/*/agent_task_ontology.owl",
    "domains/*/extensions/",
    "domains/*/config.json",
    "domains/*/derivation.json",
    "domains/*/semantic.json",
]
MCP_MARKER = "mcp/mcp_server.py"
MCP_PORT = 9000


def _http(method: str, path: str, payload: dict | None = None) -> dict:
    """调用 REST API，保留状态码与响应体。

    4xx/5xx 时 `urllib` 抛 `HTTPError`；旧实现只留 `str(exc)`，响应体里的
    `detail` 在入口处就丢了。这里读出来放在 `detail`，调用方才能把服务端的
    原话转给用户（#584 C2 / #583 A3）。
    """
    import urllib.error
    import urllib.request

    url = f"{API_BASE}{path}"
    req = urllib.request.Request(url, method=method)
    data = None
    if payload is not None:
        req.add_header("Content-Type", "application/json")
        data = json.dumps(payload).encode()
    try:
        with urllib.request.urlopen(req, data=data, timeout=5) as r:
            return {"status": r.status, "body": json.loads(r.read() or b"{}")}
    except urllib.error.HTTPError as exc:
        info = cli_contract.classify_http(exc)
        # 4xx/5xx 的响应体是错误说明，不是成功 body：只留 detail，
        # 否则 status 会把 {"detail": ...} 当成健康响应（#584 验收 4）。
        return {
            "status": info["status"],
            "error": info["message"],
            "detail": info["detail"],
        }
    except Exception as exc:  # noqa: BLE001 —— 连接拒绝 / 超时 / DNS
        return {"status": 0, "error": f"{exc}"}


def _resp_error(resp: dict) -> str:
    """把 `_http` 的失败响应转成一句可读原因（detail 优先，保留服务端原话）。"""
    detail = resp.get("detail")
    if detail:
        return str(detail)
    return str(resp.get("error") or "未知错误")


def _run(cmd: list, cwd=GIT_ROOT, timeout: float | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=timeout)
    return p.returncode, (p.stdout or p.stderr).strip()


def _probe_marker_processes(marker: str) -> tuple[list, str | None]:
    """列出命令行含 marker 的进程 pid（只读）。返回 (pids, 降级原因)。

    按平台分流：Unix 用 `pgrep -f`；Windows 无 pgrep，`tasklist` 不含命令行、
    `wmic` 已被微软弃用，改用 PowerShell CIM 按命令行过滤，只输出 pid
    （纯 ASCII，绕开控制台编码问题）。

    探测手段缺失是环境事实，不是内部错误：命令不存在或执行失败时返回
    `([], 原因)`，**绝不抛异常**——旧实现在 Windows 上直接抛
    FileNotFoundError，整个 status 命令在探活开始前就崩了。
    """
    if sys.platform == "win32":
        # 同一 marker 在 Windows 命令行里可能是 / 或 \ 分隔，
        # 正则字符类 [/\\] 同时匹配两者。
        pattern = re.escape(marker).replace("/", "[/\\\\]")
        script = (
            "Get-CimInstance Win32_Process"
            f" | Where-Object {{ $_.CommandLine -match '{pattern}' }}"
            " | ForEach-Object { $_.ProcessId }"
        )
        try:
            rc, out = _run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [], f"进程探测不可用：{type(exc).__name__}: {exc}"
        pids = [line.strip() for line in out.splitlines() if line.strip().isdigit()]
        return pids, None if rc == 0 else f"进程探测失败（rc={rc}）：{out}"
    try:
        rc, out = _run(["pgrep", "-f", marker])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"进程探测不可用：{type(exc).__name__}: {exc}"
    pids = out.splitlines() if rc == 0 and out else []
    return pids, None


def _port_listening(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    """端口是否有进程在监听：TCP 连得上即视为在听。

    替代 `lsof -sTCP:LISTEN`（Unix-only，Windows 上与 pgrep 一样会崩）：
    零外部命令，两平台一致。语义上回答的是「客户端够不够得着」，比
    「存在 LISTEN 套接字」更贴近探活目的；MCP 默认绑 127.0.0.1，两口径等价。
    """
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:  # 拒连 / 超时 / 不可达，一律视为未监听
        return False


def _mcp_probe() -> dict:
    """MCP 进程与端口状态（只读探测）。

    进程探测手段缺失时 `running` 为 None——未知，不是「未运行」——原因在
    `probe_error`；端口口径恒可用（纯 socket，不依赖外部命令）。
    """
    pids, probe_error = _probe_marker_processes(MCP_MARKER)
    return {
        "running": None if probe_error else bool(pids),
        "pids": pids[:5],
        "port": MCP_PORT,
        "port_listening": _port_listening(MCP_PORT),
        "probe_error": probe_error,
    }


def _git_tags() -> list:
    rc, out = _run(["git", "tag", "-l", "*本体*"])
    return out.splitlines() if rc == 0 and out else []


# ---------------- 子命令 ----------------

def _parse_require(args) -> set[str]:
    """解析 status 的 `--require`：缺省 api+ontology，`none` 表示只出报告。"""
    raw = getattr(args, "require", None)
    if raw is None:
        raw = "api,ontology"
    tokens = {part.strip() for part in str(raw).split(",") if part.strip()}
    if not tokens or "none" in tokens:
        return set()
    return tokens


def _status_failure(dep: str, resp: dict | None) -> dict:
    """把「哪个依赖不可用」翻译成统一失败形状（环境不可达 / 服务端拒绝）。"""
    if dep == "mcp":
        return cli_contract.fail(
            "ENV_UNREACHABLE",
            f"MCP 未就绪：进程未运行且端口 {MCP_PORT} 未监听",
            fix="make mcp",
            hint="不需要 MCP 时可用 --require api,ontology 或 --require none",
        )
    resp = resp or {}
    status = resp.get("status") or 0
    detail = _resp_error(resp)
    if status:
        path = "/api/health" if dep == "api" else "/api/ontology/status"
        return cli_contract.fail(
            "HTTP_REJECTED",
            f"{dep} 不可用：{detail}",
            fix=f"curl -s {API_BASE}{path}",
            hint="服务端拒绝了请求；先看 detail 原文，必要时重启服务",
            http_status=status,
        )
    return cli_contract.fail(
        "ENV_UNREACHABLE",
        f"无法连接 {API_BASE}：{detail}",
        fix="make run",
        hint="服务未启动时可用 --require none 只出报告",
    )


def cmd_status(args) -> dict:
    api = _http("GET", "/api/health")
    ont = _http("GET", "/api/ontology/status")
    mcp = _mcp_probe()
    result = {
        "api": api.get("body") or {
            "error": _resp_error(api),
            "status": api.get("status"),
            "detail": api.get("detail"),
        },
        "ontology_status": ont.get("body") or {
            "error": _resp_error(ont),
            "status": ont.get("status"),
            "detail": ont.get("detail"),
        },
        "mcp": mcp,
    }
    # 两端一致性（REQ-02）：同一基线哈希 + 相同 dirty/pending_changes
    if api.get("body") and ont.get("body"):
        a, o = api["body"], ont["body"]
        result["consistency"] = {
            "consistent": o.get("baseline_file_hash") is not None
                           and a.get("dirty") == o.get("dirty")
                           and a.get("pending_changes") == o.get("pending_changes"),
            "api_dirty": a.get("dirty"),
            "mcp_or_api_pending": o.get("pending_changes"),
            "baseline_file_hash": o.get("baseline_file_hash"),
        }

    required = _parse_require(args)
    result["required"] = sorted(required)
    result["judged"] = bool(required)

    unreachable = []
    if "api" in required and not api.get("body"):
        unreachable.append("api")
    if "ontology" in required and not ont.get("body"):
        unreachable.append("ontology")
    if "consistency" in required and not (api.get("body") and ont.get("body")):
        for dep in ("api", "ontology"):
            if dep not in unreachable and not (api if dep == "api" else ont).get("body"):
                unreachable.append(dep)
    if "mcp" in required and not (mcp.get("running") or mcp.get("port_listening")):
        unreachable.append("mcp")
    result["unreachable"] = unreachable

    inconsistent = bool(
        "consistency" in required
        and result.get("consistency") is not None
        and not result["consistency"].get("consistent")
    )
    result["inconsistent"] = inconsistent

    if unreachable:
        dep = unreachable[0]
        resp = api if dep == "api" else ont if dep == "ontology" else None
        return {**result, **_status_failure(dep, resp), "exit_code": cli_contract.EXIT_ENV_UNREACHABLE}
    if inconsistent:
        return {
            **result,
            **cli_contract.fail(
                "CONFLICT",
                "服务与本体状态不一致（dirty / pending_changes 不同）",
                fix=f"curl -s {API_BASE}/api/health",
                hint="先看 consistency 段，再决定 reload 或查数据",
            ),
            "exit_code": cli_contract.EXIT_INCONSISTENT,
        }
    result["ok"] = True
    result["exit_code"] = cli_contract.EXIT_OK
    return result


def cmd_reload(args) -> dict:
    api = _http("POST", "/api/ontology/reload")
    mcp = _mcp_probe()
    mcp_hup = "skipped"
    if sys.platform == "win32":
        # Windows 无 SIGHUP：os.kill(pid, 1) 在 Windows 上会走 TerminateProcess
        # **直接杀掉进程**（见 CPython os.kill 文档），绝不能发。MCP 热重载
        # 改走 HTTP 控制面 /control/reload-domain 或重启进程。
        mcp_hup = "unsupported"
    elif mcp["running"]:
        for pid in mcp["pids"]:
            try:
                os.kill(int(pid), 1)          # SIGHUP
                mcp_hup = "sent"
            except Exception as exc:
                mcp_hup = f"failed: {exc}"
    return {"api_reload": api.get("body") or {"error": api.get("error")},
            "mcp": {**mcp, "sighup": mcp_hup}}


def cmd_commit(args) -> dict:
    files = []
    for pat in ONTO_FILES:
        rc, out = _run(["git", "status", "--short", "--", pat])
        if rc == 0 and out:
            files += [l[3:] for l in out.splitlines() if l.strip()]
    if not files:
        return {"committed": False, "reason": "本体相关文件无变更", "files": []}
    add = _run(["git", "add", "--"] + files)
    if add[0] != 0:
        return {"committed": False, "reason": f"git add 失败: {add[1]}"}
    tag = f"v0.1.x-本体-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    cm = _run(["git", "commit", "-m", args.message])
    if cm[0] != 0:
        return {"committed": False, "reason": f"git commit 失败: {cm[1]}"}
    tg = _run(["git", "tag", tag])
    return {"committed": True, "files": files, "commit": cm[1].splitlines()[-1] if cm[1] else "",
            "tag": tag if tg[0] == 0 else f"tag 失败: {tg[1]}"}


def cmd_diff(args) -> dict:
    ont = _http("GET", "/api/ontology/status")
    rc, out = _run(["git", "status", "--short", "--"] + ONTO_FILES)
    return {
        "pending_changes": (ont.get("body") or {}).get("pending_changes", 0),
        "changelog": (ont.get("body") or {}).get("changelog", []),
        "git_status": out.splitlines() if rc == 0 and out else [],
    }


def cmd_rollback(args) -> dict:
    tag = args.tag or (_git_tags()[-1] if _git_tags() else None)
    if not tag:
        return {"rolled_back": False, "reason": "未提供 tag 且无历史本体 tag"}
    files = ["domains/agent_task/agent_task_ontology.owl"]
    co = _run(["git", "checkout", tag, "--"] + files)
    if co[0] != 0:
        return {"rolled_back": False, "reason": f"git checkout 失败: {co[1]}"}
    api = _http("POST", "/api/ontology/reload")
    return {"rolled_back": True, "tag": tag,
            "files": files,
            "api_reload": api.get("body") or {"error": api.get("error")}}


def cmd_log(args) -> dict:
    rc, out = _run(["git", "log", "--oneline", "-10", "--", "domains/agent_task/"])
    ont = _http("GET", "/api/ontology/status")
    return {
        "git_log": out.splitlines() if rc == 0 and out else [],
        "tags": _git_tags()[-5:],
        "service_changelog": (ont.get("body") or {}).get("changelog", []),
    }


def _config_dir():
    """部署配置文件所在目录（domain.json 写在这里）。独立函数便于测试替换。"""
    from pathlib import Path

    return Path(PROJECT_ROOT) / "config"


def _load_cfg(args):
    """按 CLI 参数加载运行态配置，且**固定使用本项目的 config 目录**。

    不加 config_dir 的话 `load_config` 会按自身模块位置推导配置目录，
    `domain use` 写下的默认领域与 `domain uninstall / list` 读到的就不是
    同一份文件——两个命令对"当前默认是谁"给出不同答案。
    """
    from config import load_config

    return load_config(
        cli_root=getattr(args, "to", None),
        config_dir=_config_dir(),
        project_root=PROJECT_ROOT,
    )


def _installed_meta(root, name: str) -> dict:
    """读安装记录 root/.installed/<name>.json（缺失/损坏 → 空 dict）。"""
    from pathlib import Path

    path = Path(root) / ".installed" / f"{name}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 —— 记录损坏不该让 list 失败
        return {}


def _scan_dir(scan_root, installed_root) -> list:
    """扫描一个目录下的候选领域包，标注是否已安装、是否与已安装版本一致。

    只读：不安装、不修改任何东西。`up_to_date` 用内容哈希判断，
    因为"装过"不等于"装的是这份"——重新装一次是最常见的需求。
    """
    from pathlib import Path

    from domains.registry import package_content_hash

    out = []
    base = Path(scan_root).expanduser()
    if not base.is_dir():
        return [{"error": f"目录不存在：{base}"}]
    for pkg in sorted(base.iterdir()):
        if not pkg.is_dir() or not (pkg / "__init__.py").is_file():
            continue
        target = Path(installed_root) / pkg.name
        installed = target.is_dir()
        same = False
        if installed:
            try:
                same = package_content_hash(pkg) == package_content_hash(target)
            except OSError:
                same = False
        out.append({
            "name": pkg.name,
            "path": str(pkg),
            "installed": installed,
            "up_to_date": same,
        })
    return out


def _domain_list(args) -> dict:
    from pathlib import Path

    from domains import package_onto_path, package_shapes_path

    cfg = _load_cfg(args)
    current = cfg.effective_default()
    items = []
    for name in cfg.installed():
        meta = _installed_meta(cfg.root, name)
        # #561：版本是可选声明；未声明就如实显示「未纳入管理」，不猜版本。
        declared_version = meta.get("version") or None
        content_id = meta.get("content_id")
        if not content_id:
            package = Path(cfg.root) / name
            if package.is_dir():
                from domains.registry import package_content_id

                content_id = package_content_id(package)
        items.append({
            "name": name,
            "is_default": name == current,
            "source": meta.get("source"),
            "installed_at": meta.get("installed_at"),
            "version": declared_version or "未纳入管理",
            "version_declared": bool(declared_version),
            "content_id": content_id,
            "onto_file": package_onto_path(name, settings=cfg),
            "shapes_file": package_shapes_path(name, settings=cfg),
        })
    result = {"ok": True, "root": str(cfg.root), "default": current, "domains": items}
    if getattr(args, "scan", None):
        result["scan"] = {
            "dir": args.scan,
            "candidates": _scan_dir(args.scan, cfg.root),
        }
    return result


def _domain_uninstall(args) -> dict:
    """卸载：委托安装器（先整体移到 backups/ 再删记录）——HTTP/CLI 共用同一实现。"""
    from pathlib import Path

    from domains.installer import InstallError, uninstall

    cfg = _load_cfg(args)
    name = args.name
    pkg = Path(cfg.root) / name
    if not pkg.is_dir():
        return cli_contract.fail(
            "NOT_FOUND",
            f"未安装：{name}；已安装：{cfg.installed() or '（空）'}",
            fix="python scripts/ontologyctl.py domain list",
        )
    if cfg.effective_default() == name and not args.force:
        return cli_contract.fail(
            "CONFLICT",
            f"{name} 是当前默认领域，直接卸载会让服务起不来。",
            fix="python scripts/ontologyctl.py domain use <其他领域>",
            hint="确实要卸载默认领域时加 --force",
        )
    try:
        result = uninstall(
            name,
            root=cfg.root,
            backup_dir=Path(PROJECT_ROOT) / "backups" / "domains",
        )
    except InstallError as exc:
        return cli_contract.fail("NOT_FOUND", str(exc))
    materials_kept = int(result.get("materials_kept") or 0)
    backup = result.get("backup")
    out = {
        "ok": True,
        "uninstalled": name,
        "backup": backup,
        "materials_kept": materials_kept,
        "default": cfg.effective_default(),
        "installed_domains": result.get("installed_domains") or cfg.installed(),
    }
    if materials_kept:
        out["materials_location"] = result.get("materials_location") or str(Path(str(backup)) / "materials")
        out["note"] = (
            f"领域资料 {materials_kept} 份已随备份保留在 {out['materials_location']}；"
            "重新安装该领域包后可在原位置继续使用，不会被静默丢弃。"
        )
    try:
        from domain_center import store as _dc_store
        _dc_store.record_audit({
            "action": "uninstall.success",
            "package": name,
            "actor": "cli",
            "role": "admin",
            "backup_id": Path(str(backup)).name if backup else None,
            "result": "success",
        })
    except Exception:  # noqa: BLE001 —— 审计旁路不影响 CLI 结果
        pass
    return out


def _write_default(name: str) -> dict:
    """把默认领域写进 config/domain.json（以模板为基线，保留其它字段）。"""
    from pathlib import Path

    cfg_dir = Path(_config_dir())
    cfg_dir.mkdir(parents=True, exist_ok=True)
    path = cfg_dir / "domain.json"
    data: dict = {}
    template = cfg_dir / "domain.example.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            return cli_contract.fail(
                "INTERNAL",
                f"现有 domain.json 不是合法 JSON：{exc}",
                hint="手工修正 config/domain.json 后再试",
            )
    elif template.is_file():
        data = json.loads(template.read_text(encoding="utf-8"))
        data.pop("_readme", None)
    domains = data.setdefault("domains", {})
    domains.setdefault("root", "domains")      # 与内置默认一致；模板缺失时也保持完整
    domains["default"] = name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "config": str(path), "default": name}


def _domain_use(args) -> dict:
    """把默认领域写进 config/domain.json（本地部署配置，已 gitignore）。

    为什么不直接改内存：默认领域是**部署决策**，要跨进程生效——
    API 重启、MCP 重启、CLI 内嵌引擎都读同一份配置。写配置文件是唯一
    能让这三者同时改主意的地方。
    """
    cfg = _load_cfg(args)
    name = args.name
    if name not in cfg.installed():
        return cli_contract.fail(
            "DOMAIN_NOT_FOUND",
            f"未安装：{name}；已安装：{cfg.installed() or '（空）'}",
            fix="python scripts/ontologyctl.py domain list",
        )

    saved = _write_default(name)
    if not saved.get("ok"):
        return saved
    return {
        "ok": True,
        "default": name,
        "config": saved["config"],
        "note": ("API 可立即切换：POST /api/domains/{name}/activate；"
                 "运行中的 MCP 会随 L2/L3 通知跟进（/control/switch-domain、"
                 "/control/reload-domain），本次配置供下次启动使用"),
    }


def _downgrade_warning(name: str, downgrade: dict) -> str:
    """把 `content_downgrade` 渲染成一句可读提示（CLI 结果最前方）。"""
    seed = downgrade.get("seed_version") or {}
    target, source = seed.get("target"), seed.get("source")
    if isinstance(target, int) and isinstance(source, int) and target > source:
        head = f"运行副本的题库版本 v{target} 高于源包 v{source}，重装后已回退为 v{source}"
    elif isinstance(target, int) and source is None:
        head = f"运行副本的题库版本 v{target}，源包没有题库，重装后题库会消失"
    else:
        head = "运行副本里有源包没有的派生物，重装后会被移除"
    parts = [head]
    dropped = downgrade.get("dropped_dirs") or []
    if dropped:
        parts.append("被移除的目录：" + "、".join(f"{item}/" for item in dropped))
    backup = downgrade.get("backup")
    if backup:
        parts.append(
            f"旧内容完整备份在 {backup}，如需保留请先从备份恢复 cq_tests.json "
            "与 releases/、cq_ci/"
        )
    return f"领域 {name}：" + "；".join(parts)


def _domain_install(args) -> dict:
    """安装领域包；首次安装时自动写默认领域，避免多领域歧义。"""
    from config import ConfigError
    from domains.installer import install

    cfg = _load_cfg(args)
    explicit_default = cfg.default
    try:
        result = install(args.src, root=cfg.root, name=args.name, force=args.force)
    except ConfigError as exc:
        return cli_contract.fail(
            "INVALID_ARGUMENT",
            str(exc),
            fix=f"python scripts/ontologyctl.py domain check --from {args.src}",
            hint="安装失败通常是源包不满足契约或目标已存在（后者加 --force）",
        )
    # #577：覆盖前检测到运行副本更新（题库版本或派生物）时，把可读提示放最前，
    # 不改变 `--force` 的覆盖结果。
    downgrade = result.get("content_downgrade")
    if downgrade:
        result = {
            "warning": _downgrade_warning(result.get("name") or "", downgrade),
            **result,
        }
    result.setdefault("ok", True)

    # 仅"首次安装 + 没写过 default + 未显式指定 --to"时自动落默认：
    # 后续再装第二个领域不会覆盖用户的选择；临时 root 也不该改项目配置。
    if (result.get("installed")
            and explicit_default is None
            and getattr(args, "to", None) is None
            and not getattr(args, "no_default", False)
            and len(cfg.installed()) == 1):
        saved = _write_default(result["name"])
        if saved.get("ok"):
            result["default"] = result["name"]
            result["config"] = saved["config"]
            result["default_note"] = "首次安装，已自动写入默认领域；可用 domain use 修改"
        else:
            result["default_warning"] = saved.get("error")

    result["root"] = str(cfg.root)
    result["installed_domains"] = cfg.installed()
    try:
        from pathlib import Path as _Path
        from domain_center import store as _dc_store
        _dc_store.record_audit({
            "action": "domain.install",
            "package": result.get("name"),
            "version": result.get("version"),
            "actor": "cli",
            "role": "admin",
            "checksum": result.get("checksum"),
            "backup_id": _Path(str(result.get("backup"))).name if result.get("backup") else None,
            "result": "success",
        })
    except Exception:  # noqa: BLE001 —— 审计旁路不影响 CLI 结果
        pass
    return result


def _domain_ensure(args) -> dict:
    """确保运行态有可用默认领域：无则安装 --from，多个且无默认则报歧义。"""
    cfg = _load_cfg(args)
    installed = cfg.installed()
    current = cfg.effective_default()
    if current is not None and current in installed:
        return {
            "ok": True,
            "action": "none",
            "default": current,
            "root": str(cfg.root),
            "installed_domains": installed,
        }

    if installed:
        stale = (
            f"配置的默认领域「{current}」未安装。" if current else
            "运行态已安装多个领域但未指定默认领域。"
        )
        return {
            **cli_contract.fail(
                "CONFLICT",
                f"{stale}已安装：{', '.join(installed)}。请先 `domain use <name>` 选定默认领域。",
                fix=f"python scripts/ontologyctl.py domain use {installed[0]}",
                hint="或在启动时传 --domain <name> / 设置 ONTOLOGY_DOMAIN",
            ),
            "action": "ambiguous",
            "root": str(cfg.root),
            "installed_domains": installed,
        }

    if not getattr(args, "src", None):
        return {
            **cli_contract.fail(
                "NOT_FOUND",
                "运行态没有任何领域包，且未指定 --from。",
                fix="python scripts/ontologyctl.py domain ensure --from ./examples/agent_task",
                hint="--from 指向领域包源目录",
            ),
            "action": "missing",
            "root": str(cfg.root),
        }

    result = _domain_install(args)
    if result.get("ok"):
        result["action"] = "installed"
        # 配置里的 default 可能悬空（领域目录被手删）；ensure 负责修正。
        if getattr(args, "to", None) is None and result.get("default") is None:
            saved = _write_default(result["name"])
            if saved.get("ok"):
                result["default"] = result["name"]
                result["config"] = saved["config"]
                result["default_note"] = "已修正为当前安装领域"
    return result


def _resolve_domain_target(args, *, prefer_src: bool = False):
    """把 `doctor <pkg>` / `check --from DIR` 解析成 `(name, pkg_dir, cfg)`。

    只读：不安装、不复制。名字必须是已安装目录，或者直接给一个存在的目录。
    """
    from pathlib import Path

    cfg = _load_cfg(args)
    raw = getattr(args, "src", None) if prefer_src else getattr(args, "pkg", None)
    explicit_name = getattr(args, "name", None)
    if raw:
        path = Path(str(raw)).expanduser()
        if path.is_dir():
            name = explicit_name or path.name
            return name, path.resolve(), cfg
        name = explicit_name or str(raw)
    else:
        name = explicit_name or cfg.effective_default()
        if not name:
            raise ValueError(
                "未指定领域，且配置里没有默认领域；请传领域名 / 目录，或先 `domain use <name>`"
            )
    pkg_dir = Path(cfg.root) / str(name)
    if not pkg_dir.is_dir():
        installed = cfg.installed()
        raise ValueError(
            f"未安装：{name}（{pkg_dir}）；已安装：{', '.join(installed) or '（空）'}"
        )
    return str(name), pkg_dir.resolve(), cfg


def _domain_doctor(args) -> dict:
    """只读诊断（#554）：聚合安装记录 / 漂移 / 契约 / MCP 同步 / 生效版本。"""
    from domains.diagnostics import doctor

    try:
        name, pkg_dir, cfg = _resolve_domain_target(args)
    except ValueError as exc:
        return {
            **cli_contract.fail(
                "DOMAIN_NOT_FOUND", str(exc),
                fix="python scripts/ontologyctl.py domain list",
            ),
            "exit_code": 1,
        }
    return doctor(name, pkg_dir, root=cfg.root, http=_http)


def _domain_check(args) -> dict:
    """六任务闸门（#555）：机器能判的给 pass/fail，判不了的如实标 manual。"""
    from domains.diagnostics import check_tasks, summarize

    try:
        name, pkg_dir, cfg = _resolve_domain_target(args, prefer_src=True)
        tasks = getattr(args, "task", None) or None
        results = check_tasks(pkg_dir, tasks, name=name, settings=cfg)
    except ValueError as exc:
        return {
            **cli_contract.fail(
                "DOMAIN_NOT_FOUND", str(exc),
                fix="python scripts/ontologyctl.py domain list",
            ),
            "exit_code": 1,
        }
    summary = summarize(results)
    return {
        "ok": summary["ok"],
        "domain": name,
        "package": str(pkg_dir),
        "tasks": results,
        "summary": summary,
        "exit_code": summary["exit_code"],
    }


def _domain_scaffold(args) -> dict:
    """从零生成最小可运行骨架（#557）：先 staging 自检，通过才原子落盘。"""
    import shutil
    import tempfile
    from pathlib import Path

    from config import ConfigError, check_domain_name
    from domains.diagnostics import self_check_scaffold, write_scaffold

    try:
        name = check_domain_name(args.name)
    except ConfigError as exc:
        return cli_contract.fail(
            "INVALID_ARGUMENT",
            str(exc),
            fix="python scripts/ontologyctl.py domain scaffold --help",
        )

    parent = Path(args.dir).expanduser() if getattr(args, "dir", None) else Path.cwd()
    target = parent / name
    if target.exists():
        return cli_contract.fail(
            "CONFLICT",
            f"目标已存在：{target}；scaffold 只生成新包，不覆盖已有目录",
            fix="python scripts/ontologyctl.py domain scaffold <新名字> --dir <父目录>",
        )
    try:
        parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".scaffold-{name}-", dir=parent))
    except OSError as exc:
        return cli_contract.fail(
            "INTERNAL",
            f"无法创建暂存目录：{exc}",
            hint="检查 --dir 的写权限与剩余空间",
        )

    try:
        write_scaffold(staging, name)
        info = self_check_scaffold(staging, name)
        staging.rename(target)      # 同一文件系统内原子改名，不留半成品
    except Exception as exc:  # noqa: BLE001 —— 自检失败必须让调用方看到原因
        shutil.rmtree(staging, ignore_errors=True)
        return cli_contract.fail(
            "INTERNAL",
            f"骨架自检失败，未落盘：{type(exc).__name__}: {exc}",
            hint="加 --debug 查看完整堆栈；这是生成器缺陷，不是参数问题",
        )
    return {
        "ok": True,
        "name": name,
        "path": str(target),
        "files": sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file()),
        "checked": info,
        "next_command": "domain check --all",
    }


def _domain_replay(args) -> dict:
    """留痕回放（#558）：离线 FakeEngine / 在线真实引擎 / 两份记录对比。"""
    from domains import trace

    try:
        cfg = _load_cfg(args)
        name = getattr(args, "name", None) or cfg.effective_default()
        if not name:
            raise ValueError("未指定领域，且配置里没有默认领域；请传 --name <domain>")
        if getattr(args, "list", False):
            return {"ok": True, "domain": name, "runs": trace.list_runs(name), "exit_code": 0}
        if not getattr(args, "run", None):
            raise ValueError("需要 --from <run-id> 指定要回放的留痕；或先用 --list 查看")
        result = trace.replay(
            name, args.run,
            compare=getattr(args, "compare", None),
            offline=not getattr(args, "online", False),
            settings=cfg,
        )
    except ValueError as exc:
        return cli_contract.fail(
            "INVALID_ARGUMENT",
            str(exc),
            fix="python scripts/ontologyctl.py domain replay --list",
        )
    return {**result, "exit_code": 0 if result.get("ok") else 1}


def _domain_export(args) -> dict:
    """#595：只读整包导出，产出 ``<to>/<name>/``。

    三条边界写死：必须显式 ``--to``（绝不默认写回安装记录的 ``source``）；
    目标已存在要 ``--force``；不修改安装记录 / 默认领域 / 运行态副本。
    """
    from config import ConfigError
    from domains.installer import export_package

    try:
        name, pkg_dir, cfg = _resolve_domain_target(args)
    except ValueError as exc:
        return cli_contract.fail(
            "DOMAIN_NOT_FOUND", str(exc),
            fix="python scripts/ontologyctl.py domain list",
        )
    destination = getattr(args, "export_to", None)
    if not destination:
        return cli_contract.fail(
            "INVALID_ARGUMENT",
            "--to 是必填项：export 不会默认写回安装来源",
            fix=f"python scripts/ontologyctl.py domain export --name {name} --to <dir>",
        )
    try:
        result = export_package(
            pkg_dir, destination, name=name,
            force=bool(getattr(args, "force", False)),
        )
    except ConfigError as exc:
        exists = "已存在" in str(exc)
        return cli_contract.fail(
            "CONFLICT" if exists else "INVALID_ARGUMENT",
            str(exc),
            fix=(
                f"python scripts/ontologyctl.py domain export --name {name} "
                f"--to {destination} --force"
            ),
        )
    result.update({"ok": True, "root": str(cfg.root)})
    return result


def cmd_domain(args) -> dict:
    """领域包管理：install / ensure / list / uninstall / use / doctor / check / scaffold / replay / export。"""
    from config import ConfigError

    action = getattr(args, "domain_action", None)
    try:
        if action == "list":
            return _domain_list(args)
        if action == "uninstall":
            return _domain_uninstall(args)
        if action == "use":
            return _domain_use(args)
        if action == "ensure":
            return _domain_ensure(args)
        if action == "install":
            return _domain_install(args)
        if action == "doctor":
            return _domain_doctor(args)
        if action == "check":
            return _domain_check(args)
        if action == "scaffold":
            return _domain_scaffold(args)
        if action == "replay":
            return _domain_replay(args)
        if action == "export":
            return _domain_export(args)
        if action == "candidates":
            return cmd_candidates(args)
        return cli_contract.fail(
            "UNSUPPORTED_KIND",
            f"不支持的 domain 操作：{action}",
            fix="python scripts/ontologyctl.py domain --help",
        )
    except ConfigError as exc:
        return cli_contract.fail("INVALID_ARGUMENT", str(exc))


def _add_domain_actions(parser, common) -> None:
    dsub = parser.add_subparsers(dest="domain_action", required=True)
    inst = dsub.add_parser(
        "install", help="从指定路径安装领域包到运行态 root", parents=[common]
    )
    inst.add_argument(
        "--from", dest="src", required=True,
        help="领域包源目录（相对当前目录或绝对路径）",
    )
    inst.add_argument("--name", default=None, help="安装名（缺省取源目录名）")
    inst.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")
    inst.add_argument("--force", action="store_true", help="覆盖已安装版本（先备份）")
    inst.add_argument("--no-default", action="store_true",
                      help="首次安装时不自动写入默认领域（默认会写）")

    ensure = dsub.add_parser(
        "ensure", help="确保有可用默认领域；无安装时从 --from 安装", parents=[common]
    )
    ensure.add_argument("--from", dest="src", default=None,
                        help="无领域时安装的源目录（相对当前目录或绝对路径）")
    ensure.add_argument("--name", default=None, help="安装名（缺省取源目录名）")
    ensure.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")
    ensure.add_argument("--force", action="store_true", help="覆盖已安装版本（先备份）")
    ensure.add_argument("--no-default", action="store_true",
                        help="安装时不自动写入默认领域（不推荐）")

    lst = dsub.add_parser("list", help="列出已安装领域（可扫描候选目录）", parents=[common])
    lst.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")
    lst.add_argument("--scan", default=None,
                     help="扫描该目录下的候选领域包，标注是否已安装 / 是否最新（只读）")

    rm = dsub.add_parser("uninstall", help="卸载领域包（先整体备份）", parents=[common])
    rm.add_argument("name", help="领域标识")
    rm.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")
    rm.add_argument("--force", action="store_true",
                    help="允许卸载当前默认领域（默认拒绝，避免服务起不来）")

    use = dsub.add_parser("use", help="把某领域写为配置默认领域", parents=[common])
    use.add_argument("name", help="领域标识")
    use.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")

    doctor = dsub.add_parser(
        "doctor", help="只读诊断：安装记录 / 漂移 / 契约 / MCP 同步 / 生效版本", parents=[common]
    )
    doctor.add_argument("pkg", nargs="?", default=None,
                        help="领域名或包目录（缺省当前默认领域的运行态副本）")
    doctor.add_argument("--name", default=None, help="领域名（配合包目录使用）")
    doctor.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")

    check = dsub.add_parser(
        "check", help="六任务闸门：--task T1..T6（可重复）或 --all", parents=[common]
    )
    check.add_argument("--task", action="append", choices=list(("T1", "T2", "T3", "T4", "T5", "T6")),
                       help="只跑指定任务，可重复；缺省等价 --all")
    check.add_argument("--all", action="store_true", help="逐任务输出六项结论（不聚合总分）")
    check.add_argument("--from", dest="src", default=None,
                       help="领域包目录（缺省当前默认领域的运行态副本）")
    check.add_argument("--name", default=None, help="领域名（配合 --from 使用）")
    check.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")

    scaffold = dsub.add_parser(
        "scaffold", help="从零生成最小可运行骨架（自检通过才落盘）", parents=[common]
    )
    scaffold.add_argument("name", help="领域标识（合法 Python 标识符）")
    scaffold.add_argument("--dir", default=None,
                          help="存放骨架的父目录（缺省当前工作区）")

    replay = dsub.add_parser(
        "replay", help="回放领域工具调用留痕（离线 FakeEngine / --online 真实引擎）",
        parents=[common],
    )
    replay.add_argument("--from", dest="run", default=None, help="要回放的留痕 run-id")
    replay.add_argument("--compare", default=None, help="与另一份留痕逐条对比（不重跑代码）")
    replay.add_argument("--online", action="store_true",
                        help="用真实引擎回放（含推理结论；persist 强制关闭）")
    replay.add_argument("--list", action="store_true", help="列出该领域已有的留痕运行")
    replay.add_argument("--name", default=None, help="领域标识（缺省当前默认领域）")
    replay.add_argument("--to", default=None, help="目标 root（缺省取配置 domains.root）")

    candidates = dsub.add_parser(
        "candidates", help="训练成果固化候选：list / approve / reject（批准只给人类）",
        parents=[common],
    )
    csub = candidates.add_subparsers(dest="candidates_action", required=True)
    csub.add_parser("list", help="待确认清单（四类候选汇总）", parents=[common])
    cap = csub.add_parser("approve", help="人工批准：写源码后尝试重装", parents=[common])
    cap.add_argument("candidate_id", help="候选 id（c-...）")
    cap.add_argument("--actor", default="human", help="批准人（写入审计字段）")
    cap.add_argument("--no-install", action="store_true", help="只写源码，不自动重装")
    cap.add_argument("--verify-seed", action="store_true", help="毕业题回写后核对种子题目 id")
    crej = csub.add_parser("reject", help="拒绝候选（不写源码）", parents=[common])
    crej.add_argument("candidate_id", help="候选 id（c-...）")
    crej.add_argument("--actor", default="human", help="操作人")

    export = dsub.add_parser(
        "export", help="只读导出运行态副本（另存带走，不回写用户源）", parents=[common]
    )
    export.add_argument("--name", required=True, help="已安装的领域名")
    # dest 不能叫 to：`_load_cfg` 用 args.to 表示运行态 root，而这里的 --to
    # 是导出目的地；混用会让导出目标被误当成另一个运行态 root。
    export.add_argument("--to", dest="export_to", required=True,
                        help="导出父目录，产出 <to>/<name>/")
    export.add_argument("--force", action="store_true",
                        help="目标已存在时覆盖（先暂存，失败不毁旧目录）")


def _add_release_actions(parser, common) -> None:
    rsub = parser.add_subparsers(dest="release_action", required=True)
    create = rsub.add_parser("create", help="生成一版领域包发布账本（默认写包内）", parents=[common])
    create.add_argument("--version", required=True, help="发布版本（人命名、可排序）")
    create.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    create.add_argument("--package", default=None, help="领域包目录（仓库外私有包也适用；优先于 --domain）")
    create.add_argument("--onto", default=None, help="本体文件（缺省包内 ONTO_FILE）")
    create.add_argument("--cq", default=None, help="题库文件（缺省包内 cq_tests.json）")
    create.add_argument("--plugin-api", default="", help="插件契约版本（缺省读包声明）")
    create.add_argument("--previous", default=None, help="上一版版本号（缺省清单最新一版；空串=第一版）")
    create.add_argument("--manifest", default=None, help="清单路径（缺省包内 releases/manifest.json）")
    lst = rsub.add_parser("list", help="列发布序列（只读，默认当前领域包账本）", parents=[common])
    lst.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    lst.add_argument("--package", default=None, help="领域包目录")
    lst.add_argument("--manifest", default=None, help="清单路径")
    show = rsub.add_parser("show", help="查当前发布状态或指定版本（只读）", parents=[common])
    show.add_argument("version", nargs="?", default="", help="发布版本；省略查当前状态")
    show.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    show.add_argument("--package", default=None, help="领域包目录")
    show.add_argument("--onto", default=None, help="本体文件")
    show.add_argument("--cq", default=None, help="题库文件")
    show.add_argument("--manifest", default=None, help="清单路径")
    diff = rsub.add_parser("diff", help="按内容身份对照两版（只读）", parents=[common])
    diff.add_argument("old", help="旧版本")
    diff.add_argument("new", help="新版本")
    diff.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    diff.add_argument("--package", default=None, help="领域包目录")
    diff.add_argument("--manifest", default=None, help="清单路径")
    system = rsub.add_parser("system", help="登记一版系统/框架发布（根索引，不记领域内容身份）", parents=[common])
    system.add_argument("--version", required=True, help="系统发版版本（与 pyproject / tag 对齐）")
    system.add_argument("--previous", default=None, help="上一版版本号（缺省索引最新一版；空串=第一版）")
    system.add_argument("--git-ref", default="", help="对应 git tag，如 v0.13.1")
    system.add_argument("--note", default="", help="备注")
    system.add_argument("--manifest", default=None, help="清单路径（缺省仓库根 releases/manifest.json）")


def _add_cq_actions(parser, common) -> None:
    parser.description = (
        "CQ 工程：cases / regression 是只读与单题调试；建题、处置、审批走工作台或 MCP。"
        "export-ci / writeback / repair-seed 写的是工程留痕与迁移产物，不是人判定。"
    )
    csub = parser.add_subparsers(dest="cq_action", required=True)
    export = csub.add_parser("export-ci", help="导出固定落点并执行，写 CI 留痕", parents=[common])
    export.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    export.add_argument("--no-run", action="store_true", help="只导出，不执行")
    wb = csub.add_parser("writeback", help="生成毕业题回写候选（不写种子）", parents=[common])
    wb.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    wb.add_argument("--source", default=None, help="源码包目录（缺省取安装记录的来源源码包；不写运行态副本）")
    rep = csub.add_parser(
        "repair-seed", help="迁移存量污染种子：删除派生视图字段（只删已知派生字段）",
        parents=[common],
    )
    rep.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    rep.add_argument("--dry-run", action="store_true", help="只报告将删除的字段，不改文件")

    cases = csub.add_parser(
        "cases", help="读题库：list / show（只读；不建题、不处置）",
        description=(
            "只读：列题 / 看单题。建题、处置、审批走工作台或 MCP。"
            "--local 读本机 CQ 集（不依赖服务），派生字段 located / answerable 为 null。"
        ),
    )
    cases_sub = cases.add_subparsers(dest="cases_action", required=True)
    cl = cases_sub.add_parser(
        "list", parents=[common],
        help="列出题目（默认字段：id,short_id,status,cq,rule,located,answerable）",
    )
    cl.add_argument("--status", default="", help="按状态过滤：active / draft / archived")
    cl.add_argument("--review", default="",
                    help="按审核态过滤：none / pending / approved / rejected")
    cl.add_argument("--type", dest="expected_type", default="",
                    help="按题型过滤：retrieval / derived / counting / negative / unknown")
    cl.add_argument("--answerable", choices=("yes", "no"), default=None,
                    help="按「是否已有结论」过滤（coverage_cache.conclusion > 0；"
                         "--local 不可用）。注意：counts.gap 是「未定位题数」"
                         "（located=false），不是本参数")
    cl.add_argument("--unlocated", action="store_true",
                    help="只列未定位题（located=false，即 counts.gap 那几题；"
                         "需要派生视图；--local 不可用）")
    cl.add_argument("--limit", type=_nonneg_int, default=None,
                    help="最多返回多少条（缺省 20；0 = 不限）")
    cl.add_argument(
        "--fields", default="",
        help="逗号分隔字段；all = 全字段；缺省 id,short_id,status,cq,rule,located,answerable",
    )
    cl.add_argument("--local", action="store_true",
                    help="读本机 CQ 集（不依赖服务；派生字段为 null）")
    cs = cases_sub.add_parser(
        "show", parents=[common], help="查看单题（默认含 regression / review）",
    )
    cs.add_argument("case_id", help="题目 id（如 Q03）")
    cs.add_argument(
        "--fields", default="",
        help="逗号分隔字段；all = 全字段；"
             "缺省 id,short_id,status,cq,rule,located,answerable,regression,review",
    )
    cs.add_argument("--local", action="store_true", help="读本机 CQ 集（不依赖服务）")

    reg = csub.add_parser(
        "regression", help="单题回归：run（不写 runs/、不算覆盖率）",
        description=(
            "单题回归（调试）：不写 runs/、不算覆盖率、不产生回归事件，"
            "也不更新最近回归缓存。全量正式评估仍走 cq export-ci 或 MCP cq_regression。"
        ),
    )
    reg_sub = reg.add_subparsers(dest="regression_action", required=True)
    rr = reg_sub.add_parser(
        "run", parents=[common],
        help="跑单题回归（pass=0 / fail=1 / 不可判定=2）",
    )
    rr.add_argument("--case", dest="case_id", required=True, help="题目 id（如 Q03）")
    rr.add_argument("--local", action="store_true", help="用本机引擎执行（不依赖服务）")


def _add_materials_actions(parser, common) -> None:
    """#622：资料管理（第 14 组子命令）。上传 / 删除仅人操作；CLI 直接读写本机领域包。"""
    parser.description = (
        "资料管理：add / list / read / search / convert（本机当前领域包 materials/ 台账）。"
        "上传与转换仅人工操作；MCP 只提供只读资料工具。"
    )
    msub = parser.add_subparsers(dest="materials_action", required=True)
    add = msub.add_parser("add", parents=[common], help="上传一份资料（按扩展名 + magic bytes 识别格式）")
    add.add_argument("file", nargs="?", default="", help="资料文件路径（也支持 --file）")
    add.add_argument("--file", dest="file_opt", default="", help="资料文件路径（与位置参数等价）")
    add.add_argument("--tags", default="", help="可选标签，逗号分隔")
    lst = msub.add_parser("list", parents=[common], help="列出当前领域资料台账")
    lst.add_argument("--format", default="", help="按格式过滤：txt / md / sql / json / docx / html / xlsx / csv / pdf")
    lst.add_argument("--track", default="", help="按处理轨过滤：inline / convert")
    lst.add_argument("--tag", default="", help="按标签过滤")
    lst.add_argument("--status", default="", help="按转换状态过滤：native / converted / failed")
    read = msub.add_parser("read", parents=[common], help="读资料正文（convert 轨默认读 md 产物）")
    read.add_argument("file_id", help="资料编号（如 mat_0001）")
    read.add_argument("--format", default="", help="读取形态：空 / md = 转换产物，raw = 原始件")
    search = msub.add_parser("search", parents=[common], help="关键词检索资料")
    search.add_argument("query", nargs="?", default="", help="关键词（也可用 --q / --query）")
    search.add_argument("--q", dest="q", default="", help="关键词别名")
    search.add_argument("--query", dest="query_opt", default="", help="关键词别名")
    search.add_argument("--limit", type=_nonneg_int, default=20, help="返回条数上限（缺省 20）")
    search.add_argument("--format", default="", help="按格式过滤")
    search.add_argument("--track", default="", help="按处理轨过滤")
    conv = msub.add_parser("convert", parents=[common], help="重新转换一份 convert 轨资料")
    conv.add_argument("file_id", help="资料编号（如 mat_0001）")
    conv.add_argument("--force", action="store_true", help="已是 converted 也强制重转")


def _materials_local_target(args) -> tuple[str, "Path"]:
    """本机当前默认领域的资料根（不依赖 HTTP 服务）。"""
    from pathlib import Path

    cfg = _load_cfg(args)
    name = cfg.effective_default()
    if not name:
        raise ValueError("当前配置没有默认领域；请先安装或用 domain use 指定")
    package = cfg.domain_dir(name)
    if not package.is_dir():
        raise FileNotFoundError(f"领域包目录不存在：{package}")
    return name, package


def cmd_materials(args) -> dict:
    from pathlib import Path

    from materials import store as materials_store

    action = getattr(args, "materials_action", None)
    fix = "python scripts/ontologyctl.py materials --help"
    try:
        domain, package = _materials_local_target(args)
        if action == "add":
            target = str(getattr(args, "file_opt", "") or getattr(args, "file", "") or "").strip()
            if not target:
                return cli_contract.fail(
                    "INVALID_ARGUMENT", "缺少资料文件路径：materials add <file> 或 --file <file>",
                    fix=fix,
                )
            path = Path(target)
            if not path.is_file():
                return cli_contract.fail(
                    "NOT_FOUND", f"资料文件不存在：{target}",
                    fix="检查文件路径后重试",
                )
            result = materials_store.add_material(
                package, path.name, path.read_bytes(),
                tags=getattr(args, "tags", ""),
                domain_name=domain, actor_type="human", actor="cli",
            )
            return {"ok": True, "channel": "local", "domain": domain, **result}
        if action == "list":
            result = materials_store.list_materials(
                package,
                format=getattr(args, "format", ""),
                track=getattr(args, "track", ""),
                tag=getattr(args, "tag", ""),
                status=getattr(args, "status", ""),
            )
            return {"ok": True, "channel": "local", "domain": domain, **result}
        if action == "read":
            result = materials_store.read_material(
                package, args.file_id, format=getattr(args, "format", ""),
            )
            return {"ok": True, "channel": "local", "domain": domain, **result}
        if action == "search":
            query = (
                str(getattr(args, "query_opt", "") or "").strip()
                or str(getattr(args, "q", "") or "").strip()
                or str(getattr(args, "query", "") or "").strip()
            )
            result = materials_store.search_materials(
                package, query, limit=getattr(args, "limit", 20),
                format=getattr(args, "format", ""), track=getattr(args, "track", ""),
            )
            return {"ok": True, "channel": "local", "domain": domain, **result}
        if action == "convert":
            result = materials_store.convert_material(
                package, args.file_id, domain_name=domain,
                actor_type="human", actor="cli", force=bool(getattr(args, "force", False)),
            )
            return {"ok": True, "channel": "local", "domain": domain, **result}
        return cli_contract.fail(
            "UNSUPPORTED_KIND", f"不支持的 materials 操作：{action}", fix=fix,
        )
    except materials_store.MaterialError as exc:
        code = "NOT_FOUND" if exc.code == "NOT_FOUND" else "INVALID_ARGUMENT"
        return cli_contract.fail(
            code, str(exc), fix=fix,
            hint="；".join(
                part for part in (
                    f"code={exc.code}",
                    f"stage={exc.stage}" if exc.stage else "",
                ) if part
            ) or None,
        )
    except FileNotFoundError as exc:
        return cli_contract.fail(
            "DOMAIN_NOT_FOUND", str(exc),
            fix="python scripts/ontologyctl.py domain list",
        )
    except ValueError as exc:
        return cli_contract.fail("INVALID_ARGUMENT", str(exc), fix=fix)


def _add_extraction_actions(parser, common) -> None:
    """#623 / #624：语义抽取与原料评分（第 15 组子命令）。"""
    parser.description = (
        "语义抽取与原料评分：rescore（确定性维度重算，不覆盖人审状态）/ "
        "stats（改判统计）/ eval（双盲抽检基准报告，可重跑）。"
        "提示词与权重编辑走 REST 端点；本命令只做本机领域资产运维。"
    )
    esub = parser.add_subparsers(dest="extraction_action", required=True)
    rescore = esub.add_parser("rescore", parents=[common], help="重算确定性维度 / 合成分 / 标签（保留人审状态与伴生分）")
    rescore.add_argument("--reason", default="manual", help="重算触发原因（写入 rescored 事件，必填非空，缺省 manual）")
    rescore.add_argument("--extract-id", dest="extract_ids", action="append", default=[], help="只重算指定原料编号（可重复）")
    esub.add_parser("stats", parents=[common], help="原料统计：状态分布 / 标签分布 / 改判统计")
    ev = esub.add_parser("eval", parents=[common], help="双盲抽检基准报告（术语/口径 ≥90%%、规则 ≥85%%、流程评审制、编造率 ≤5%% 否决）")
    ev.add_argument("--benchmark", default="agent_task", help="基准集名称（缺省 agent_task）")
    ev.add_argument("--input", default="", help="候选原料 JSON 文件（数组或 {extracts:[...]}）；缺省用当前草稿")
    ev.add_argument("--output", default="", help="可选：报告落盘路径（.md 写 Markdown，其余写 JSON）")


def cmd_extraction(args) -> dict:
    from extraction import eval as extraction_eval
    from extraction import schema as extraction_schema
    from extraction import scoring as extraction_scoring
    from extraction import store as extraction_store

    action = getattr(args, "extraction_action", None)
    fix = "python scripts/ontologyctl.py extraction --help"
    try:
        domain, package = _materials_local_target(args)
        ontology_id = extraction_store.identity(domain)
        if action == "rescore":
            reason = str(getattr(args, "reason", "") or "").strip()
            if not reason:
                return cli_contract.fail(
                    "INVALID_ARGUMENT", "rescore 需要非空的 --reason（触发原因会写进 rescored 事件）",
                    fix=fix,
                )
            spec = extraction_schema.load_spec(package)
            result = extraction_scoring.rescore(
                ontology_id,
                package_dir=package,
                spec=spec,
                reason=reason,
                actor_type="human",
                actor="cli",
                extract_ids=list(getattr(args, "extract_ids", []) or []) or None,
            )
            return {
                "ok": True, "channel": "local", "domain": domain,
                "ontology_id": ontology_id, **result,
            }
        if action == "stats":
            result = extraction_store.stats(ontology_id)
            return {"ok": True, "channel": "local", "domain": domain, "ontology_id": ontology_id, **result}
        if action == "eval":
            input_path = str(getattr(args, "input", "") or "").strip()
            if input_path:
                from pathlib import Path

                path = Path(input_path)
                if not path.is_file():
                    return cli_contract.fail(
                        "NOT_FOUND", f"候选原料文件不存在：{input_path}",
                        fix="检查 --input 路径后重试",
                    )
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    return cli_contract.fail(
                        "INVALID_ARGUMENT", f"候选原料文件不是合法 JSON：{exc}", fix=fix,
                    )
                if isinstance(raw, dict):
                    candidates = raw.get("extracts") or raw.get("items") or []
                elif isinstance(raw, list):
                    candidates = raw
                else:
                    candidates = []
            else:
                candidates = extraction_store.read(ontology_id).get("extracts") or []
            report = extraction_eval.run_benchmark(
                candidates,
                name=str(getattr(args, "benchmark", "agent_task") or "agent_task"),
                package_dir=package,
            )
            output_path = None
            output = str(getattr(args, "output", "") or "").strip()
            if output:
                output_path = str(extraction_eval.write_report(report, output))
            return {
                "ok": True,
                "channel": "local",
                "domain": domain,
                "ontology_id": ontology_id,
                "passed": bool(report.get("passed")),
                "report": report,
                "output": output_path,
            }
        return cli_contract.fail(
            "UNSUPPORTED_KIND", f"不支持的 extraction 操作：{action}", fix=fix,
        )
    except extraction_eval.EvalError as exc:
        return cli_contract.fail("INVALID_ARGUMENT", str(exc), fix=fix)
    except extraction_schema.ExtractionError as exc:
        code = "NOT_FOUND" if exc.code == "NOT_FOUND" else "INVALID_ARGUMENT"
        return cli_contract.fail(code, str(exc), fix=fix, hint=f"code={exc.code}")
    except FileNotFoundError as exc:
        return cli_contract.fail(
            "DOMAIN_NOT_FOUND", str(exc), fix="python scripts/ontologyctl.py domain list",
        )
    except ValueError as exc:
        return cli_contract.fail("INVALID_ARGUMENT", str(exc), fix=fix)


def _add_advice_actions(parser, common) -> None:
    parser.description = (
        "改进建议只读入口：list / show。提交、预检、处置、审批走工作台或 MCP——"
        "CLI 的 actor 是自报字符串，写动作会让「人审核」失去含义。"
    )
    asub = parser.add_subparsers(dest="advice_action", required=True)
    lst = asub.add_parser(
        "list", parents=[common],
        help="列出改进建议（默认字段：id,title,category,review,status,preflight_ok,updated_at）",
    )
    lst.add_argument("--review", default="",
                     help="按审核态过滤：none / pending / approved / rejected")
    lst.add_argument("--status", default="", help="按运营态过滤：draft / applied / archived")
    lst.add_argument("--category", default="",
                     help="按类别过滤：axiom / terminology / instance / hygiene / other")
    lst.add_argument("--request-status", dest="request_status", default="",
                     help="按请求状态过滤：pending / answered / withdrawn（缺省 pending + answered）")
    lst.add_argument("--no-requests", action="store_true",
                     help="不返回请求任务单（默认返回）")
    lst.add_argument("--limit", type=_nonneg_int, default=None,
                     help="最多返回多少条（缺省 20；0 = 不限）")
    lst.add_argument(
        "--fields", default="",
        help="逗号分隔字段；all = 全字段；"
             "缺省 id,title,category,review,status,preflight_ok,updated_at",
    )
    lst.add_argument("--local", action="store_true", help="读本机建议资产（不依赖服务）")
    show = asub.add_parser("show", parents=[common], help="查看单条建议（默认全字段）")
    show.add_argument("proposal_id", help="建议 id（如 P1）")
    show.add_argument("--fields", default="",
                      help="逗号分隔字段；all = 全字段（缺省全字段）")
    show.add_argument("--local", action="store_true", help="读本机建议资产（不依赖服务）")


def _artifact_ontology_id(args) -> str:
    explicit = str(getattr(args, "ontology_id", "") or "").strip()
    if explicit:
        return explicit
    from domains.registry import get_config

    name = get_config().effective_default()
    if not name:
        raise ValueError("未指定 --ontology-id，且当前配置没有默认领域")
    return name


def cmd_artifact(args) -> dict:
    """独立产物仓（#501）：本地导出 / manifest / 独立重放。"""
    from cq import artifact_repo

    action = getattr(args, "artifact_action", None)
    try:
        ontology_id = _artifact_ontology_id(args)
        onto = getattr(args, "onto", None)
        if action == "export":
            if getattr(args, "all", False) or not str(getattr(args, "round", "") or "").strip():
                result = artifact_repo.export_all(
                    ontology_id, onto_path=onto, trigger="cli",
                )
            else:
                result = artifact_repo.export_round(
                    ontology_id, args.round, onto_path=onto, trigger="cli",
                )
            return {"ok": True, **result}
        if action in {"rebuild", "export-all"}:
            return {
                "ok": True,
                **artifact_repo.export_all(ontology_id, onto_path=onto, trigger="cli"),
            }
        if action == "manifest":
            return {
                "ok": True,
                "ontology_id": ontology_id,
                "manifest": artifact_repo.read_manifest(ontology_id),
            }
        if action == "replay":
            result = artifact_repo.replay_subject(ontology_id, args.subject)
            if getattr(args, "verify", False):
                result = {
                    **result,
                    "verify": artifact_repo.verify_subject(ontology_id, args.subject),
                }
            return {"ok": bool(result.get("found")), **result}
        return cli_contract.fail(
            "UNSUPPORTED_KIND",
            f"不支持的 artifact 操作：{action}",
            fix="python scripts/ontologyctl.py artifact --help",
        )
    except ValueError as exc:
        return cli_contract.fail(
            "NOT_FOUND", str(exc),
            fix="python scripts/ontologyctl.py artifact manifest",
        )
    except OSError as exc:
        return cli_contract.fail("INTERNAL", str(exc), hint="检查产物仓目录权限")


def _release_package_name(package) -> str:
    """领域包声明的 `NAME`；读不到退回目录名（只读，不 import 包代码）。"""
    import ast
    from pathlib import Path

    root = Path(package)
    try:
        tree = ast.parse((root / "__init__.py").read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return root.name
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "NAME":
                value = node.value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    return value.value
    return root.name


def _package_plugin_api(package) -> str:
    """包内声明的 `PLUGIN_API`；只读 AST，不 import 包代码。"""
    import ast
    from pathlib import Path

    try:
        tree = ast.parse((Path(package) / "__init__.py").read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return ""
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == "PLUGIN_API":
                value = node.value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    return value.value
    return ""


def _package_onto(package) -> str:
    """包内本体：先读 config.json 的 onto_file，再退回唯一 *.owl。"""
    import json
    from pathlib import Path

    root = Path(package)
    try:
        data = json.loads((root / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    declared = data.get("onto_file") if isinstance(data, dict) else None
    if declared:
        candidate = root / str(declared)
        if candidate.is_file():
            return str(candidate)
    owls = sorted(p for p in root.glob("*.owl") if p.is_file())
    return str(owls[0]) if len(owls) == 1 else ""


def _release_paths(args) -> tuple[str, object, str, str]:
    """解析领域名、包目录、本体、题库；`--package` 优先于 `--domain`。"""
    from pathlib import Path

    explicit_pkg = getattr(args, "package", None)
    if explicit_pkg:
        package = Path(explicit_pkg).expanduser().resolve()
        if not package.is_dir():
            raise ValueError(f"领域包目录不存在：{package}")
        name = getattr(args, "domain", None) or _release_package_name(package)
        onto = getattr(args, "onto", None) or _package_onto(package)
        cq = getattr(args, "cq", None) or str(package / "cq_tests.json")
        return name, package, str(onto or ""), str(cq)

    cfg = _load_cfg(args)
    name = getattr(args, "domain", None) or cfg.effective_default() or ""
    if not name:
        raise ValueError("未指定领域，且配置里没有默认领域；请传 --domain <name>")
    package = Path(cfg.domain_dir(name))
    onto = getattr(args, "onto", None) or None
    if not onto:
        from domains import package_onto_path

        onto = package_onto_path(name, settings=cfg)
    cq = getattr(args, "cq", None) or str(package / "cq_tests.json")
    return name, package, str(onto or ""), str(cq)



def _release_create(args) -> dict:
    from domains import release

    name, package, onto, cq = _release_paths(args)
    plugin_api = getattr(args, "plugin_api", "") or ""
    if not plugin_api:
        plugin_api = _package_plugin_api(package)
    if not plugin_api:
        try:
            from domains.registry import load_domain_module

            plugin_api = str(getattr(load_domain_module(name), "PLUGIN_API", "") or "")
        except Exception:  # noqa: BLE001 —— 契约版本只是清单字段
            plugin_api = ""
    override = getattr(args, "manifest", None)
    entry = release.create_release(
        args.version,
        domain=name,
        plugin_api=plugin_api,
        onto_path=onto,
        cq_path=cq,
        package=package,
        previous=getattr(args, "previous", None),
        manifest_path_override=override,
    )
    target = release.manifest_path(override, domain=name, package=package)
    return {"ok": True, **entry, "manifest": str(target)}


def _release_locator(args) -> tuple[str, object]:
    """只读命令的定位：显式 `--manifest` 且没给 domain/package 时不必解析领域。"""
    override = getattr(args, "manifest", None)
    if override and not getattr(args, "domain", None) and not getattr(args, "package", None):
        return "", None
    name, package, _onto, _cq = _release_paths(args)
    return name, package


def _release_list(args) -> dict:
    from domains import release

    name, package = _release_locator(args)
    override = getattr(args, "manifest", None)
    data = release.load_manifest(override, domain=name, package=package)
    return {
        "ok": True,
        "manifest": str(release.manifest_path(override, domain=name, package=package)),
        "releases": release.release_sequence(data),
        "latest": release.latest_release(data),
    }


def _release_show(args) -> dict:
    from domains import release

    override = getattr(args, "manifest", None)
    version = getattr(args, "version", "") or ""
    if version:
        name, package = _release_locator(args)
        data = release.load_manifest(override, domain=name, package=package)
        found = next(
            (
                item for item in data.get("releases") or []
                if str(item.get("version") or "") == version
            ),
            None,
        )
        if found is None:
            return cli_contract.fail(
                "NOT_FOUND",
                f"发布版本不存在：{version}",
                fix="python scripts/ontologyctl.py release list",
            )
        return {"ok": True, "release": found}
    name, package, onto, cq = _release_paths(args)
    return {
        "ok": True,
        "status": release.release_status(
            domain=name, onto_path=onto, cq_path=cq,
            path=override, package=package,
        ),
    }


def _release_diff(args) -> dict:
    from domains import release

    name, package = _release_locator(args)
    try:
        data = release.load_manifest(
            getattr(args, "manifest", None), domain=name, package=package,
        )
        result = release.diff_releases(args.old, args.new, data)
    except ValueError as exc:
        return cli_contract.fail(
            "NOT_FOUND", str(exc),
            fix="python scripts/ontologyctl.py release list",
        )
    return {"ok": True, **result}


def _release_system(args) -> dict:
    from domains import release

    entry = release.create_system_release(
        args.version,
        previous=getattr(args, "previous", None),
        git_ref=getattr(args, "git_ref", "") or "",
        note=getattr(args, "note", "") or "",
        manifest_path_override=getattr(args, "manifest", None),
    )
    return {
        "ok": True,
        **entry,
        "manifest": str(release.manifest_path(getattr(args, "manifest", None))),
    }


def cmd_release(args) -> dict:
    action = getattr(args, "release_action", None)
    try:
        if action == "create":
            return _release_create(args)
        if action == "list":
            return _release_list(args)
        if action == "show":
            return _release_show(args)
        if action == "diff":
            return _release_diff(args)
        if action == "system":
            return _release_system(args)
        return cli_contract.fail(
            "UNSUPPORTED_KIND",
            f"不支持的 release 操作：{action}",
            fix="python scripts/ontologyctl.py release --help",
        )
    except ValueError as exc:
        return cli_contract.fail(
            "NOT_FOUND", str(exc),
            fix="python scripts/ontologyctl.py release list",
        )
    except OSError as exc:
        return cli_contract.fail("INTERNAL", str(exc), hint="检查发布清单路径权限")


def _cq_workspace(name: str) -> str:
    root = os.environ.get("ONTOLOGY_WORKSPACES_ROOT", "").strip()
    base = root or os.path.join(PROJECT_ROOT, "data", "workspaces")
    return os.path.join(base, name)


def _cq_engine(onto: str, package=None):
    from pathlib import Path

    from domains.registry import engine_for_domain

    # #606：与 API / MCP 同一个构造助手，题集 fixtures 在物化前注入。
    engine = engine_for_domain(
        onto_path=onto,
        package_dir=Path(package) if package is not None else None,
    )
    if package is not None:
        rules = sorted(str(path) for path in (Path(package) / "rules").glob("*.ttl"))
        if rules:
            engine.set_rule_paths(rules)
            engine.reparse()
    return engine


def _cq_export_ci(args) -> dict:
    from pathlib import Path

    from cq import ci

    cfg = _load_cfg(args)
    name = getattr(args, "domain", None) or cfg.effective_default() or ""
    if not name:
        raise ValueError("未指定领域，且配置里没有默认领域；请传 --domain <name>")
    package = Path(cfg.domain_dir(name))
    seed = package / "cq_tests.json"
    data = ci.read_seed(seed if seed.is_file() else None)
    exported = ci.export_to_package(package, data)
    result = {"ok": True, "domain": name, "export": exported, "run": None}
    if not getattr(args, "no_run", False):
        from domains import package_onto_path

        onto = package_onto_path(name, settings=cfg)
        run = ci.run_payload(_cq_engine(onto, package), exported["payload"])
        path = ci.write_run(_cq_workspace(name), run)
        result["run"] = {**run, "path": str(path)}
    return result


def _cq_writeback(args) -> dict:
    import json as _json
    from pathlib import Path

    from cq import cq_store
    from domains import fixation, package_onto_path

    cfg = _load_cfg(args)
    name = getattr(args, "domain", None) or cfg.effective_default() or ""
    if not name:
        raise ValueError("未指定领域，且配置里没有默认领域；请传 --domain <name>")
    package = Path(cfg.domain_dir(name))
    # #644：回写候选的落点必须是**源码包**（`examples/<name>/cq_tests.json`），
    # 不是运行态副本 `domains/<name>/`——否则批准后成果落进副本，重装即丢。
    # 来源优先 `--source`，其次安装记录里的 source；都没有就如实报错，不去猜。
    source_arg = getattr(args, "source", None)
    source_dir = Path(source_arg).expanduser() if source_arg else None
    if source_dir is None:
        try:
            from domains.registry import installed_record

            record = installed_record(name, settings=cfg) or {}
        except Exception:  # noqa: BLE001
            record = {}
        if record.get("source"):
            source_dir = Path(str(record["source"])).expanduser()
    if source_dir is None or not source_dir.is_dir():
        raise ValueError(
            "找不到领域包源码目录"
            + (f"：{source_dir}" if source_dir is not None else "")
            + "。请传 --source <源码包目录>，或在安装记录里有来源；"
            "训练成果只回流源码，不写运行态副本。"
        )
    seed_path = source_dir / "cq_tests.json"
    seed = {}
    if seed_path.is_file():
        seed = _json.loads(seed_path.read_text(encoding="utf-8"))
    data = cq_store.read_set(name, seed_path if seed_path.is_file() else None)
    view = cq_store.build_view(
        _cq_engine(package_onto_path(name, settings=cfg), package), data
    )
    # #569：毕业判定来自视图，但回写候选优先带**原始题**（事实字段），
    # 只把 `graduated` 标记附上；字段投影统一由 fixation 按 CASE_FIELDS 做。
    raw_by_id = {
        str(case.get("id") or ""): case
        for case in data.get("cases") or []
        if isinstance(case, dict) and case.get("id")
    }
    graduated_cases = []
    for view_case in view.get("cases") or []:
        if not view_case.get("graduated"):
            continue
        case_id = str(view_case.get("id") or "")
        raw = dict(raw_by_id.get(case_id) or view_case)
        raw["graduated"] = True
        graduated_cases.append(raw)
    candidate = fixation.graduation_candidate(
        domain=name,
        source_dir=source_dir,
        seed_path=seed_path,
        seed=seed,
        graduated_cases=graduated_cases,
    )
    return {
        "ok": True,
        "candidate": candidate,
        "summary": fixation.summary(),
        "next": f"人工确认：ontologyctl domain candidates approve {candidate['id']}",
    }


def _cq_repair_seed(args) -> dict:
    from pathlib import Path

    from cq import cq_store

    cfg = _load_cfg(args)
    name = getattr(args, "domain", None) or cfg.effective_default() or ""
    if not name:
        raise ValueError("未指定领域，且配置里没有默认领域；请传 --domain <name>")
    seed_path = Path(cfg.domain_dir(name)) / "cq_tests.json"
    if not seed_path.is_file():
        raise ValueError(f"种子文件不存在：{seed_path}")
    result = cq_store.repair_seed_file(
        seed_path, dry_run=bool(getattr(args, "dry_run", False)),
    )
    return {"ok": True, "domain": name, **result}


# ---------------------------------------------------------------- 只读命令（#585）
#
# 为什么 CLI 只有读与单题跑：CLI 的 `actor` 是自报字符串，建题 / 处置 /
# 审批 / 建议提交一旦开放，「人审核」就退化成「任何脚本自称是人」。
# 现有 `export-ci` / `writeback` / `repair-seed` 写的是工程留痕、毕业候选
# 与迁移产物，不是人做出的判定，不在禁令内。

CQ_CASE_FIELDS = ("id", "short_id", "status", "cq", "rule", "located", "answerable")
CQ_CASE_SHOW_FIELDS = CQ_CASE_FIELDS + ("regression", "review")
# `/cq/set` 每题 19 字段（含派生视图）；--fields 的合法清单以此为准，
# 本地通道缺的派生字段以 null 补齐，不删键。
CQ_CASE_AVAILABLE = (
    "id", "short_id", "cq", "expected_type", "status", "requirement",
    "regression", "rule", "coverage_cache", "review", "source_id",
    "located", "answerable", "graduated", "blockers", "missing",
    "dispositions", "location", "assertion_summary", "source", "intent_pending",
)
ADVICE_FIELDS = (
    "id", "title", "category", "review", "status", "preflight_ok", "updated_at",
)
ADVICE_AVAILABLE = (
    "id", "title", "category", "category_label", "review", "status", "revision",
    "created_by", "created_at", "updated_at", "round_id", "request_id", "why",
    "expected", "risk", "preflight_ok", "preflight_at",
)
# 四态 → 退出码（#585）：not_tested / cannot_tell 归 2，不归 1——
# 「断言缺失」不是「本体错了」，混成 1 会让 CI 把「没写断言」报成「回归失败」。
CQ_STATE_EXIT = {"pass": 0, "fail": 1, "not_tested": 2, "cannot_tell": 2}


def _nonneg_int(value: str) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"需要非负整数，收到 {value!r}")
    if number < 0:
        raise argparse.ArgumentTypeError(f"需要非负整数（0 = 不限），收到 {value!r}")
    return number


def _is_domain_missing(exc: BaseException) -> bool:
    try:
        from domains.registry import DomainNotFoundError
    except Exception:  # noqa: BLE001 —— 导入失败不该掩盖原始异常
        return False
    return isinstance(exc, DomainNotFoundError)


def _run_read_command(fix: str, fn, args) -> dict:
    """只读命令的异常收敛：参数错误 → 5；本机缺领域 → 5；其余交给入口。"""
    try:
        return fn(args)
    except ValueError as exc:
        return cli_contract.fail("INVALID_ARGUMENT", str(exc), fix=fix)
    except Exception as exc:  # noqa: BLE001
        if _is_domain_missing(exc):
            return cli_contract.fail(
                "DOMAIN_NOT_FOUND", str(exc),
                fix="python scripts/ontologyctl.py domain use <name>",
                hint="本机没有可用的默认领域包：先安装，或用 domain use 指定",
            )
        raise


def _http_failure(resp: dict, *, fix: str, hint: str | None = None,
                  not_found_terms: tuple[str, ...] = ()) -> dict:
    """把 `_http` 失败响应转成契约失败形状（区分不可达 / 不存在 / 4xx / 5xx）。"""
    status = int(resp.get("status") or 0)
    detail = _resp_error(resp)
    if status == 0:
        return cli_contract.fail(
            "ENV_UNREACHABLE", detail, fix="make run",
            hint="服务不可达：检查 make run 或 DOUBAO_API_BASE；只读本地数据可加 --local",
        )
    if status == 404 or any(term and term in detail for term in not_found_terms):
        return cli_contract.fail(
            "NOT_FOUND", detail, fix=fix, hint=hint,
            http_status=status, channel="http",
        )
    code = "HTTP_REJECTED" if status >= 500 else "INVALID_ARGUMENT"
    return cli_contract.fail(
        code, detail, fix=fix, hint=hint, http_status=status, channel="http",
    )


def _local_handle():
    """本机当前领域句柄（与服务端同一套解析：配置 → 默认领域）。"""
    from domains.manager import DomainManager

    return DomainManager().current()


def _cq_local_identity():
    """与 `api/main.py:_cq_identity` 同源：领域名 + 包内 cq_tests.json。

    自己拼路径的后果很具体：导入态会读到空集——导入的本体用工作区 id 存题。
    """
    from pathlib import Path

    from cq import cq_store

    handle = _local_handle()
    module_file = getattr(handle.module, "__file__", None)
    seed = Path(module_file).parent / "cq_tests.json" if module_file else None
    return handle, cq_store.identity_for(handle.name, seed)


def _local_case_records(data: dict) -> list[dict]:
    """把存储里的原始题补成与视图同形的记录（派生字段显式置 null）。"""
    from cq import cq_store

    records: list[dict] = []
    for index, case in enumerate(data.get("cases") or []):
        if not isinstance(case, dict):
            continue
        records.append({
            **case,
            "short_id": str(case.get("short_id") or cq_store.short_id_for(index + 1)),
            # 与 build_view 同一归一化口径，不另造词表。
            "status": cq_store._display_status(case.get("status")),
            "expected_type": cq_store._display_expected_type(case.get("expected_type")),
            "source_id": str(case.get("source_id") or "legacy"),
            # 本地不跑定位 / 缓存判定：字段在、值为 null，不删键。
            "located": None,
            "answerable": None,
        })
    return records


def _local_case_counts(records: list[dict]) -> dict:
    by_status: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for item in records:
        status = str(item.get("status") or "unset")
        by_status[status] = by_status.get(status, 0) + 1
        expected = str(item.get("expected_type") or "unknown")
        by_type[expected] = by_type.get(expected, 0) + 1
    return {
        "total": len(records),
        "by_status": dict(sorted(by_status.items())),
        "by_type": dict(sorted(by_type.items())),
        # 派生视图字段本地不可得：显式 null，不假装等价。
        "located": None,
        "answerable": None,
        "gap": None,
    }


def _cq_case_filters(args, *, local: bool) -> dict:
    """解析并校验过滤参数；词表取自 cq.constants（不另造第三份）。"""
    from cq.constants import (
        EXPECTED_TYPE_VALUES,
        REVIEW_STATES,
        STATUS_CONTRACT_VALUES,
    )

    status = str(getattr(args, "status", "") or "").strip()
    review = str(getattr(args, "review", "") or "").strip()
    expected_type = str(getattr(args, "expected_type", "") or "").strip()
    if status and status not in STATUS_CONTRACT_VALUES:
        raise ValueError(
            f"--status 非法：{status!r}；只接受 {' / '.join(STATUS_CONTRACT_VALUES)}"
        )
    if review and review not in REVIEW_STATES:
        raise ValueError(
            f"--review 非法：{review!r}；只接受 {' / '.join(REVIEW_STATES)}"
        )
    if expected_type and expected_type not in EXPECTED_TYPE_VALUES:
        raise ValueError(
            f"--type 非法：{expected_type!r}；只接受 {' / '.join(EXPECTED_TYPE_VALUES)}"
        )
    answerable = getattr(args, "answerable", None)
    unlocated = bool(getattr(args, "unlocated", False))
    for option, used in (
        ("--answerable", answerable is not None),
        ("--unlocated", unlocated),
    ):
        if used and local:
            raise ValueError(
                f"{option} 需要派生视图（located / answerable），--local 不可得；"
                "去掉 --local 再过滤"
            )
    return {
        "status": status,
        "review": review,
        "expected_type": expected_type,
        "answerable": None if answerable is None else answerable == "yes",
        "unlocated": unlocated,
    }


def _case_review_state(item: dict) -> str:
    review = item.get("review") if isinstance(item.get("review"), dict) else {}
    if not review.get("required"):
        return "none"
    return str(review.get("state") or "none")


def _filter_cases(records: list[dict], *, status: str, review: str,
                  expected_type: str, answerable: bool | None,
                  unlocated: bool = False) -> list[dict]:
    matched = []
    for item in records:
        if status and str(item.get("status") or "") != status:
            continue
        if expected_type and str(item.get("expected_type") or "") != expected_type:
            continue
        if review and _case_review_state(item) != review:
            continue
        # `is not`：本地派生字段为 None，不能与 False 混淆。
        if answerable is not None and item.get("answerable") is not answerable:
            continue
        # 同上：`is False` 才是「服务端明确说未定位」，None（--local）不该被放进来。
        if unlocated and item.get("located") is not False:
            continue
        matched.append(item)
    return matched


def _cq_cases_dispatch(args) -> dict:
    action = getattr(args, "cases_action", None)
    if action == "list":
        return _cq_cases_list(args)
    if action == "show":
        return _cq_cases_show(args)
    return cli_contract.fail(
        "UNSUPPORTED_KIND", f"不支持的 cq cases 操作：{action}",
        fix="python scripts/ontologyctl.py cq cases --help",
    )


def _cq_cases_list(args) -> dict:
    local = bool(getattr(args, "local", False))
    filters = _cq_case_filters(args, local=local)
    if local:
        _handle, (ontology_id, seed) = _cq_local_identity()
        from cq import cq_store

        records = _local_case_records(cq_store.get_set(ontology_id, seed))
        counts = _local_case_counts(records)
        channel, derived = "local", False
    else:
        resp = _http("GET", "/api/domains/current/cq/set")
        if int(resp.get("status") or 0) != 200:
            return _http_failure(
                resp, fix="make run",
                hint="cq cases list 读服务端当前 CQ 集；只读本机数据可加 --local",
            )
        body = resp.get("body") or {}
        ontology_id = str(body.get("ontology_id") or "")
        records = [item for item in (body.get("cases") or []) if isinstance(item, dict)]
        counts = body.get("summary") or {}
        channel, derived = "http", True

    matched = _filter_cases(records, **filters)
    picked, fields = cli_contract.select_fields(
        matched, getattr(args, "fields", ""), CQ_CASE_FIELDS,
        available=CQ_CASE_AVAILABLE,
    )
    page, meta = cli_contract.paginate(picked, getattr(args, "limit", None))
    result = {
        "ok": True,
        "channel": channel,
        "ontology_id": ontology_id,
        "derived": derived,
        "fields": fields,
        "counts": counts,
        **meta,
        "cases": page,
    }
    # 空集是事实，但必须说明是哪份身份为空：否则 `total:0` 与「题集本来就空」
    # 无法区分，而 ENV_UNREACHABLE 的 hint 恰恰指引用户改用 --local。
    if local and not records:
        result["hint"] = (
            f"本地 CQ 集为空：存储身份 {ontology_id} 下没有 cq_set.json（或其中没有题目）。"
            "导入态尚未建题时属正常；若预期有题，确认 HTTP 服务与 --local 指向同一副本"
            "（data/workspaces/_current.json 与服务的 cwd）。"
        )
    elif filters["answerable"] is not None and counts.get("answerable") == 0:
        # 两个口径被读成一个：answerable=结论有无，counts.gap=定位有无。
        result["hint"] = (
            "全部题目尚无结论（coverage_cache.conclusion 全 0），"
            "所以 --answerable 两侧都是这个结果；要抓未定位题请用 --unlocated"
        )
    return result


def _cq_cases_show(args) -> dict:
    case_id = str(getattr(args, "case_id", "") or "").strip()
    if not case_id:
        raise ValueError("请给出题目 id（如 Q03）")
    local = bool(getattr(args, "local", False))
    if local:
        _handle, (ontology_id, seed) = _cq_local_identity()
        from cq import cq_store

        records = _local_case_records(cq_store.get_set(ontology_id, seed))
        channel, derived = "local", False
    else:
        resp = _http("GET", "/api/domains/current/cq/set")
        if int(resp.get("status") or 0) != 200:
            return _http_failure(
                resp, fix="make run",
                hint="cq cases show 读服务端当前 CQ 集；只读本机数据可加 --local",
            )
        body = resp.get("body") or {}
        ontology_id = str(body.get("ontology_id") or "")
        records = [item for item in (body.get("cases") or []) if isinstance(item, dict)]
        channel, derived = "http", True

    match = next(
        (item for item in records if str(item.get("id") or "") == case_id), None,
    )
    if match is None:
        if local and not records:
            # 空存储时「用 cq cases list 查 id」会绕回同一通道的另一个空集。
            return _case_not_found(
                case_id, channel=channel,
                hint=f"本地存储身份 {ontology_id} 下没有 cq_set.json（或其中没有题目），"
                     "不是 id 写错；"
                     "换 HTTP 通道或确认两份副本是否一致",
            )
        return _case_not_found(case_id, channel=channel)
    picked, fields = cli_contract.select_fields(
        [match], getattr(args, "fields", ""), CQ_CASE_SHOW_FIELDS,
        available=CQ_CASE_AVAILABLE,
    )
    return {
        "ok": True,
        "channel": channel,
        "ontology_id": ontology_id,
        "derived": derived,
        "fields": fields,
        "case": picked[0],
    }


def _case_not_found(case_id: str, *, channel: str,
                    http_status: int | None = None, detail: str = "",
                    hint: str = "") -> dict:
    return cli_contract.fail(
        "NOT_FOUND", detail or f"题目不存在：{case_id}",
        fix="python scripts/ontologyctl.py cq cases list",
        hint=hint or "用 cq cases list 查可用题目 id",
        http_status=http_status, channel=channel,
    )


def _cq_regression_dispatch(args) -> dict:
    action = getattr(args, "regression_action", None)
    if action == "run":
        return _cq_regression_run(args)
    return cli_contract.fail(
        "UNSUPPORTED_KIND", f"不支持的 cq regression 操作：{action}",
        fix="python scripts/ontologyctl.py cq regression --help",
    )


def _cq_regression_payload(case_id: str, result: dict, *, channel: str,
                           http_status: int | None = None,
                           excluded: bool = False, reason: str = "") -> dict:
    """四态 → 退出码；`fail` 是业务失败（没有 error_code），缺断言才是 UNDECIDABLE。"""
    state = str(result.get("state") or "cannot_tell")
    payload = {
        "ok": state == "pass",
        "exit_code": CQ_STATE_EXIT.get(state, 2),
        "error_code": None,
        "channel": channel,
        "http_status": http_status,
        **result,
        "case_id": case_id,
        "excluded_from_formal": bool(excluded),
        "excluded_reason": (
            reason or "该题审核已驳回，正式回归会排除它；本次结果只用于调试"
        ) if excluded else "",
    }
    if state == "fail":
        payload.update({
            "error": f"回归未通过（state=fail）：{case_id}",
            "fix": f"python scripts/ontologyctl.py cq regression run --case {case_id} --pretty",
            "hint": result.get("hint") or "对照 detail 里的 expect / actual 定位",
        })
    elif state in ("not_tested", "cannot_tell"):
        payload.update({
            "error_code": "UNDECIDABLE",
            "error": f"无法判定（state={state}）：{case_id}",
            "fix": f"python scripts/ontologyctl.py cq cases show {case_id}",
            "hint": result.get("hint") or (
                "该题没有 regression{query, expect} 断言"
                if state == "not_tested" else "断言执行出错：看 detail.error"
            ),
        })
    return payload


def _cq_regression_run(args) -> dict:
    case_id = str(getattr(args, "case_id", "") or "").strip()
    if not case_id:
        raise ValueError("请用 --case 指定题目 id（如 Q03）")
    if getattr(args, "local", False):
        from cq import cq_runner, cq_store

        handle, (ontology_id, seed) = _cq_local_identity()
        data = cq_store.get_set(ontology_id, seed)
        case = next(
            (item for item in data.get("cases") or []
             if isinstance(item, dict) and str(item.get("id") or "") == case_id),
            None,
        )
        if case is None:
            return _case_not_found(case_id, channel="local")
        # 与端点同一函数，不在 CLI 另写判分。
        result = cq_runner.run_case(handle.engine, case)
        review = case.get("review") if isinstance(case.get("review"), dict) else {}
        excluded = bool(review.get("required")) and str(review.get("state") or "") == "rejected"
        return _cq_regression_payload(
            case_id, result, channel="local", excluded=excluded,
        )

    import urllib.parse

    resp = _http(
        "POST",
        "/api/domains/current/cq/cases/"
        f"{urllib.parse.quote(case_id, safe='')}/regression/run",
    )
    status = int(resp.get("status") or 0)
    if status == 0:
        return _http_failure(
            resp, fix="make run",
            hint="单题回归需要服务在跑；只读本机数据可加 --local",
        )
    if status == 404:
        return _case_not_found(
            case_id, channel="http", http_status=404, detail=_resp_error(resp),
        )
    if status != 200:
        return _http_failure(
            resp, fix="make run",
            hint="单题回归需要服务在跑；只读本机数据可加 --local",
        )
    body = resp.get("body") or {}
    return _cq_regression_payload(
        case_id, body, channel="http", http_status=200,
        excluded=bool(body.get("excluded_from_formal")),
        reason=str(body.get("excluded_reason") or ""),
    )


def _advice_filters(args) -> dict:
    """四个过滤参数原样透传；词表来自 advice.store（与 MCP / 服务端同一套）。"""
    from advice import store as advice_store

    filters = {
        "review": str(getattr(args, "review", "") or "").strip(),
        "status": str(getattr(args, "status", "") or "").strip(),
        "category": str(getattr(args, "category", "") or "").strip(),
        "request_status": str(getattr(args, "request_status", "") or "").strip(),
    }
    for key, allowed in (
        ("review", advice_store.REVIEW_STATES),
        ("status", advice_store.STATUSES),
        ("category", advice_store.CATEGORIES),
        ("request_status", advice_store.REQUEST_STATUSES),
    ):
        value = filters[key]
        if value and value not in allowed:
            option = "--" + key.replace("_", "-")
            raise ValueError(
                f"{option} 非法：{value!r}；只接受 {' / '.join(allowed)}"
            )
    return filters


def _advice_dispatch(args) -> dict:
    action = getattr(args, "advice_action", None)
    if action == "list":
        return _advice_list(args)
    if action == "show":
        return _advice_show(args)
    return cli_contract.fail(
        "UNSUPPORTED_KIND", f"不支持的 advice 操作：{action}",
        fix="python scripts/ontologyctl.py advice --help",
    )


def _advice_local_identity() -> tuple[object, str]:
    from advice import context as advice_context

    handle = _local_handle()
    return handle, advice_context.identity(handle.name)


def _advice_list(args) -> dict:
    filters = _advice_filters(args)
    local = bool(getattr(args, "local", False))
    if local:
        from advice import store as advice_store

        _handle, ontology_id = _advice_local_identity()
        body = advice_store.view(ontology_id, **filters)
        channel = "local"
    else:
        import urllib.parse

        query = urllib.parse.urlencode({k: v for k, v in filters.items() if v})
        path = "/api/domains/current/advice" + (f"?{query}" if query else "")
        resp = _http("GET", path)
        if int(resp.get("status") or 0) != 200:
            return _http_failure(
                resp, fix="make run",
                hint="advice list 读服务端当前本体的建议；只读本机数据可加 --local",
            )
        body = resp.get("body") or {}
        ontology_id = str(body.get("ontology_id") or "")
        channel = "http"

    proposals = [item for item in (body.get("proposals") or []) if isinstance(item, dict)]
    picked, fields = cli_contract.select_fields(
        proposals, getattr(args, "fields", ""), ADVICE_FIELDS,
        available=ADVICE_AVAILABLE,
    )
    page, meta = cli_contract.paginate(picked, getattr(args, "limit", None))
    result = {
        "ok": True,
        "channel": channel,
        "ontology_id": ontology_id,
        "fields": fields,
        "counts": body.get("counts") or {},
        **meta,
        "proposals": page,
    }
    if not getattr(args, "no_requests", False):
        # 待响应请求单就是智能体的待办队列；默认返回，--no-requests 才关。
        result["requests"] = list(body.get("requests") or [])
    if body.get("updated_at") is not None:
        result["updated_at"] = body.get("updated_at")
    if local and not (body.get("counts") or {}).get("total"):
        # counts.total 是过滤前总数：过滤成空是正常结果，不冒充「本地没有资产」。
        result["hint"] = (
            f"本地建议资产为空：存储身份 {ontology_id} 下没有 ontology_proposals.json（或其中没有建议）。"
            "导入态尚未提建议时属正常；若预期有建议，确认 HTTP 服务与 --local 指向同一副本"
            "（data/workspaces/_current.json 与服务的 cwd）。"
        )
    return result


def _advice_not_found(proposal_id: str, message: str, *, channel: str,
                      http_status: int | None = None, hint: str = "") -> dict:
    return cli_contract.fail(
        "NOT_FOUND", message or f"改进建议不存在：{proposal_id}",
        fix="python scripts/ontologyctl.py advice list",
        hint=hint or (
            "建议 id 用 advice list 查；请求单 id 请用 advice list --request-status pending"
        ),
        http_status=http_status, channel=channel,
    )


def _advice_show(args) -> dict:
    proposal_id = str(getattr(args, "proposal_id", "") or "").strip()
    if not proposal_id:
        raise ValueError("请给出建议 id（如 P1）")
    local = bool(getattr(args, "local", False))
    if local:
        from advice import disposition as advice_disposition
        from advice import store as advice_store

        _handle, ontology_id = _advice_local_identity()
        try:
            data = advice_store.detail(ontology_id, proposal_id)
        except ValueError as exc:
            hint = ""
            if not (advice_store.read(ontology_id).get("proposals") or []):
                hint = (
                    f"本地存储身份 {ontology_id} 下没有 ontology_proposals.json（或其中没有建议），"
                    "不是 id 写错；换 HTTP 通道或确认两份副本是否一致"
                )
            return _advice_not_found(
                proposal_id, str(exc), channel="local", hint=hint,
            )
        body = {
            **data,
            "actions": advice_disposition.actions_for(data.get("proposal") or {}),
        }
        channel = "local"
    else:
        import urllib.parse

        resp = _http(
            "GET",
            "/api/domains/current/advice/"
            f"{urllib.parse.quote(proposal_id, safe='')}",
        )
        status = int(resp.get("status") or 0)
        if status != 200:
            detail = _resp_error(resp)
            if status in (400, 404) and "不存在" in detail:
                return _advice_not_found(
                    proposal_id, detail, channel="http", http_status=status,
                )
            return _http_failure(
                resp, fix="make run",
                hint="advice show 读服务端当前本体的建议；只读本机数据可加 --local",
            )
        body = resp.get("body") or {}
        ontology_id = str(body.get("ontology_id") or "")
        channel = "http"

    proposal = body.get("proposal") if isinstance(body.get("proposal"), dict) else {}
    available = sorted(proposal)
    picked, fields = cli_contract.select_fields(
        [proposal], getattr(args, "fields", ""), available, available=available,
    )
    result = {
        "ok": True,
        "channel": channel,
        "ontology_id": body.get("ontology_id") or ontology_id,
        "fields": fields,
        "proposal": picked[0],
    }
    if "actions" in body:
        result["actions"] = body["actions"]
        # 四动作是给工作台 / MCP 的；CLI 没有处置入口，别让智能体继续找。
        result["hint"] = "处置动作（采纳 / 退回 / 拒绝 / 暂缓）走工作台或 MCP，CLI 只读"
    return result


def _add_rules_actions(parser, common) -> None:
    parser.description = (
        "规则登记与覆盖对账（只读）：check 核验包内 rules/manifest.json，"
        "coverage 输出「规则 × 例类」矩阵与两套覆盖口径。"
    )
    rsub = parser.add_subparsers(dest="rules_action", required=True)
    check = rsub.add_parser(
        "check", parents=[common],
        help="四查 manifest：声明 vs 文件 / ref 落点 / produces 定义 / 依赖顺序",
    )
    check.add_argument("--domain", dest="name", default=None,
                       help="领域名（缺省当前默认领域）")
    check.add_argument("--from", dest="src", default=None,
                       help="领域包目录（只读；优先于 --domain，不必先安装）")
    cov = rsub.add_parser(
        "coverage", parents=[common],
        help="规则 × 例类矩阵、覆盖口径与缺口（默认不判达标）",
    )
    cov.add_argument("--domain", dest="name", default=None,
                     help="领域名（缺省当前默认领域）")
    cov.add_argument("--from", dest="src", default=None,
                     help="领域包目录（只读；优先于 --domain，不必先安装）")
    cov.add_argument(
        "--min-coverage", dest="min_coverage", default=None,
        help="达标阈值，形如 any_positive=0.8 / all_three=1.0（缺省不判达标）",
    )


def _rules_target(args):
    """解析 rules 命令的领域：``--from`` 目录优先，其次 ``--domain`` / 当前默认。

    复用 ``_resolve_domain_target(prefer_src=True)``，与 ``domain check`` 同一套
    路径解析；无默认领域时保留 #590 的退出码 3（环境没配好），但错误码统一为
    ``DOMAIN_NOT_FOUND`` 并指向 ``domain list``。
    """
    from domains.registry import DomainNotFoundError

    try:
        name, pkg, _cfg = _resolve_domain_target(args, prefer_src=True)
    except ValueError as exc:
        raise DomainNotFoundError(str(exc)) from exc
    return name, pkg


def _rules_coverage(pkg, name: str, args) -> dict:
    from domains import rules_catalog

    result = rules_catalog.coverage_rules(pkg, domain=name)
    spec = getattr(args, "min_coverage", None)
    if spec is None:
        return result

    key, sep, raw = str(spec).partition("=")
    key = key.strip()
    if not sep or key not in ("any_positive", "all_three"):
        raise ValueError(
            "--min-coverage 应形如 any_positive=0.8 / all_three=1.0"
            "（口径只有 any_positive / all_three）"
        )
    try:
        required = float(raw)
    except ValueError as exc:
        raise ValueError(f"--min-coverage 的阈值不是数字：{raw!r}") from exc
    if not 0.0 <= required <= 1.0:
        raise ValueError("--min-coverage 阈值必须在 0 与 1 之间（含边界）")

    actual = float(result["coverage"][key]["ratio"])
    met = actual >= required
    result["min_coverage"] = {
        "metric": key,
        "required": required,
        "actual": actual,
        "met": met,
    }
    if not met:
        result["ok"] = False
        result["exit_code"] = cli_contract.EXIT_FAIL
        result["hint"] = "覆盖未达标：先补题集再跑；缺哪条规则看 gaps"
    return result


def _rules_dispatch(args) -> dict:
    from domains import rules_catalog
    from domains.registry import DomainNotFoundError

    try:
        name, pkg = _rules_target(args)
    except DomainNotFoundError as exc:
        if "未指定领域" in str(exc):
            return {
                **cli_contract.fail(
                    "DOMAIN_NOT_FOUND", str(exc),
                    fix="python scripts/ontologyctl.py domain list",
                    hint="先安装领域包，或用 --domain / --from 指定",
                ),
                # #590 约定：缺省领域不可用是环境问题，退 3。
                "exit_code": cli_contract.EXIT_ENV_UNREACHABLE,
            }
        raise
    if args.rules_action == "check":
        result = rules_catalog.check_rules(pkg, domain=name)
        if not result["ok"]:
            result.update({
                "error_code": "INCONSISTENT",
                "exit_code": cli_contract.EXIT_FAIL,
                "fix": "python scripts/ontologyctl.py rules check --from " + str(pkg),
                "hint": "清单与文件不一致：修 manifest 或补规则文件；"
                        "coverage 仍可运行（结果仅供参考）",
            })
        return result
    if args.rules_action == "coverage":
        return _rules_coverage(pkg, name, args)
    return cli_contract.fail(
        "UNSUPPORTED_KIND",
        f"不支持的 rules 操作：{args.rules_action}",
        fix="python scripts/ontologyctl.py rules --help",
    )


def cmd_rules(args) -> dict:
    return _run_read_command(
        "python scripts/ontologyctl.py rules --help",
        _rules_dispatch, args,
    )


def _add_verdict_actions(parser, common) -> None:
    parser.description = (
        "结论类型学对账（只读）：校验三处判据结论的取值是否都在统一映射表内，"
        "并扫描存量事件里映射不到的判据结论。"
    )
    vsub = parser.add_subparsers(dest="verdict_action", required=True)
    check = vsub.add_parser(
        "check", parents=[common],
        help="扫描工作区 JSONL 里的 criterion_result.result，列出映射表外的取值",
    )
    check.add_argument(
        "--root", default=None,
        help="工作区根目录（缺省 data/workspaces，可用 ONTOLOGY_WORKSPACES_ROOT 覆盖）",
    )


def _verdict_check(args) -> dict:
    from cq import verdict_taxonomy
    from cq.constants import CRITERION_RESULTS

    result = verdict_taxonomy.scan_criterion_results(getattr(args, "root", None))
    result["known_results"] = list(CRITERION_RESULTS)
    result["unified_verdicts"] = list(verdict_taxonomy.UNIFIED_VERDICTS)
    result["ok"] = result["offender_count"] == 0
    if not result["ok"]:
        result.update({
            "error_code": "INCONSISTENT",
            "exit_code": cli_contract.EXIT_FAIL,
            "hint": "存量事件里有映射表之外的判据结论：核对来源或补映射；"
                    "不要为了对齐而静默改写历史事件",
        })
    return result


def cmd_verdict(args) -> dict:
    return _run_read_command(
        "python scripts/ontologyctl.py verdict --help",
        _verdict_check, args,
    )


def cmd_advice(args) -> dict:
    return _run_read_command(
        "python scripts/ontologyctl.py advice --help",
        _advice_dispatch, args,
    )


def cmd_cq(args) -> dict:
    action = getattr(args, "cq_action", None)
    if action == "cases":
        return _run_read_command(
            "python scripts/ontologyctl.py cq cases --help",
            _cq_cases_dispatch, args,
        )
    if action == "regression":
        return _run_read_command(
            "python scripts/ontologyctl.py cq regression --help",
            _cq_regression_dispatch, args,
        )
    try:
        if action == "export-ci":
            return _cq_export_ci(args)
        if action == "writeback":
            return _cq_writeback(args)
        if action == "repair-seed":
            return _cq_repair_seed(args)
        return cli_contract.fail(
            "UNSUPPORTED_KIND",
            f"不支持的 cq 操作：{action}",
            fix="python scripts/ontologyctl.py cq --help",
        )
    except ValueError as exc:
        return cli_contract.fail(
            "INVALID_ARGUMENT", str(exc),
            fix="python scripts/ontologyctl.py domain list",
        )
    except OSError as exc:
        return cli_contract.fail("INTERNAL", str(exc), hint="检查领域包与工作区目录权限")


def _candidates_list(args) -> dict:
    from domains import fixation

    return {"ok": True, **fixation.summary()}


def _candidates_approve(args) -> dict:
    from domains import fixation

    try:
        result = fixation.approve(
            args.candidate_id,
            actor=getattr(args, "actor", None) or "human",
            install=not getattr(args, "no_install", False),
            verify_seed=getattr(args, "verify_seed", False),
        )
    except fixation.FixationError as exc:
        return cli_contract.fail(
            "CONFLICT", str(exc),
            fix="python scripts/ontologyctl.py domain candidates list",
        )
    return {"ok": True, **result}


def _candidates_reject(args) -> dict:
    from domains import fixation

    try:
        item = fixation.reject(args.candidate_id, actor=getattr(args, "actor", None) or "human")
    except fixation.FixationError as exc:
        return cli_contract.fail(
            "CONFLICT", str(exc),
            fix="python scripts/ontologyctl.py domain candidates list",
        )
    return {"ok": True, "candidate": item}


def cmd_candidates(args) -> dict:
    action = getattr(args, "candidates_action", None)
    if action == "list":
        return _candidates_list(args)
    if action == "approve":
        return _candidates_approve(args)
    if action == "reject":
        return _candidates_reject(args)
    return cli_contract.fail(
        "UNSUPPORTED_KIND",
        f"不支持的 candidates 操作：{action}",
        fix="python scripts/ontologyctl.py domain candidates --help",
    )


def _add_cards_actions(parser, common) -> None:
    """#632：能力卡静态文档（本地只读；REST / MCP / Web 同源）。"""
    parser.description = (
        "能力卡静态文档：list 列出六条能力线，show 查看单卡（含定义 / 验收口径 / 示例指令 / "
        "最小调用序列）。本地只读、不依赖服务；show --prompt 输出示例指令到 stdout 供管道复制。"
    )
    csub = parser.add_subparsers(dest="cards_action", required=True)
    lst = csub.add_parser("list", parents=[common], help="列出能力卡（可按能力线过滤）")
    lst.add_argument(
        "--category", default="",
        help="按能力线过滤：modeling / materials / extraction / cq / quality / service",
    )
    show = csub.add_parser("show", parents=[common], help="查看单张能力卡（id / 中文名 / category）")
    show.add_argument("name", help="能力卡 id / 中文名 / category（如 modeling-advice）")
    show.add_argument(
        "--prompt", action="store_true",
        help="只把示例指令输出到 stdout（纯文本，支持管道 / 复制即走）",
    )


def cmd_cards(args) -> dict:
    import capability_cards

    action = getattr(args, "cards_action", None)
    fix = "python scripts/ontologyctl.py cards list"
    try:
        if action == "list":
            data = capability_cards.list_cards(getattr(args, "category", "") or "")
            return {"ok": True, "channel": "local", **data}
        if action == "show":
            key = str(getattr(args, "name", "") or "").strip()
            try:
                card = capability_cards.get_card(key)
            except KeyError:
                return cli_contract.fail(
                    "NOT_FOUND",
                    f"能力卡不存在：{key}；可用：{', '.join(capability_cards.card_names())}",
                    fix=fix,
                )
            doc = capability_cards.load()
            return {
                "ok": True,
                "channel": "local",
                "version": doc["version"],
                "card": card,
            }
        return cli_contract.fail(
            "UNSUPPORTED_KIND", f"不支持的 cards 操作：{action}", fix=fix,
        )
    except ValueError as exc:
        return cli_contract.fail("INVALID_ARGUMENT", str(exc), fix=fix)


SUBCOMMANDS = {
    "status": (cmd_status, "聚合 health + 本体状态 + MCP 探测；--require 指定参与判定的依赖（缺省 api,ontology）"),
    "reload": (cmd_reload, "API reload + MCP 热重载（Unix 走 SIGHUP；Windows 报 unsupported）"),
    "commit": (cmd_commit, "本体变更入 git 并打 tag（需 -m 提交信息）"),
    "diff": (cmd_diff, "未提交变更预览（服务 changelog + git status）"),
    "rollback": (cmd_rollback, "git checkout 本体文件并 reload（可指定 tag）"),
    "log": (cmd_log, "git log（本体相关）+ 服务 changelog + tags"),
    "domain": (cmd_domain, "领域包管理：install / ensure / list / uninstall / use / doctor / check / scaffold / replay / candidates"),
    "artifact": (cmd_artifact, "独立产物仓：export --round R [--all] / manifest / rebuild / replay --subject S [--verify]"),
    "release": (cmd_release, "发布账本：create / list / show / diff（领域包内）/ system（系统索引）"),
    "cq": (cmd_cq, "CQ 工程：cases 读 / regression 单题跑 / export-ci / writeback / repair-seed（后三者是工程留痕与迁移，不是人判定）"),
    "advice": (cmd_advice, "改进建议：list / show（只读；提交与处置走工作台或 MCP）"),
    "materials": (cmd_materials, "资料管理：add / list / read / search / convert（第 14 组子命令）"),
    "extraction": (cmd_extraction, "语义抽取与原料评分：rescore / stats / eval（第 15 组子命令）"),
    "rules": (cmd_rules, "规则登记与覆盖对账，只读：check 核验 manifest / coverage 出覆盖矩阵"),
    "verdict": (cmd_verdict, "结论类型学对账，只读：check 扫描存量判据结论，列出映射表外的取值"),
    "cards": (cmd_cards, "能力卡静态文档：list / show <name>（show --prompt 输出示例指令，本地只读）"),
}


def _add_artifact_actions(parser, common) -> None:
    asub = parser.add_subparsers(dest="artifact_action", required=True)
    for name, help_ in (
        ("export", "导出指定轮次；--all 或省略 --round 时从运行态全量重建"),
        ("rebuild", "从运行态全量重建产物仓（每轮一个切片）"),
        ("manifest", "读取产物仓 manifest（只读）"),
        ("replay", "仅从产物仓按 subject 独立重放"),
    ):
        child = asub.add_parser(name, help=help_, parents=[common])
        child.add_argument("--ontology-id", default="", help="本体身份（缺省取当前默认领域）")
        child.add_argument("--onto", default=None, help="覆盖本体快照来源文件")
        if name == "export":
            child.add_argument("--round", default="", help="要补导的轮次号")
            child.add_argument("--all", action="store_true", help="全量重建（忽略 --round）")
        if name == "replay":
            child.add_argument("--subject", required=True, help="subject 标识（决策 / 行动 / 建议 / 题目 id）")
            child.add_argument("--verify", action="store_true", help="同时对比运行态投影")


def main() -> int:
    common = cli_contract.CliArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true",
                        help="兼容别名（默认已输出 JSON）")
    common.add_argument("--pretty", "-p", action="store_true",
                        help="缩进美化输出（人工阅读；机器请用默认单行）")
    common.add_argument("--debug", action="store_true",
                        help="未捕获异常时打印完整堆栈（默认只输出 INTERNAL 错误壳）")
    ap = cli_contract.CliArgumentParser(
        description="本体服务运维 CLI（REQ-04/REQ-07）",
        parents=[common],
        epilog=cli_contract.EXIT_LEGEND,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, (_, help_) in SUBCOMMANDS.items():
        p = sub.add_parser(name, help=help_, parents=[common])
        if name == "status":
            p.add_argument(
                "--require", default="api,ontology",
                help="参与判定的依赖，逗号分隔：api,ontology,mcp,consistency；"
                     "none=只出报告不判定（缺省 api,ontology）",
            )
        if name == "commit":
            p.add_argument("-m", "--message", required=True, help="提交信息")
        if name == "rollback":
            p.add_argument("tag", nargs="?", default=None, help="回滚目标 tag（缺省最近本体 tag）")
        if name == "domain":
            _add_domain_actions(p, common)
        if name == "artifact":
            _add_artifact_actions(p, common)
        if name == "release":
            _add_release_actions(p, common)
        if name == "cq":
            _add_cq_actions(p, common)
        if name == "advice":
            _add_advice_actions(p, common)
        if name == "materials":
            _add_materials_actions(p, common)
        if name == "extraction":
            _add_extraction_actions(p, common)
        if name == "rules":
            _add_rules_actions(p, common)
        if name == "verdict":
            _add_verdict_actions(p, common)
        if name == "cards":
            _add_cards_actions(p, common)
    args = ap.parse_args()

    fn = SUBCOMMANDS[args.cmd][0]
    try:
        result = fn(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 —— 入口收敛，traceback 不上屏
        if getattr(args, "debug", False):
            traceback.print_exc()
        result = cli_contract.fail(
            "INTERNAL",
            f"{type(exc).__name__}: {exc}",
            hint="加 --debug 查看完整堆栈",
        )
    if (
        getattr(args, "cmd", None) == "cards"
        and getattr(args, "cards_action", None) == "show"
        and getattr(args, "prompt", False)
        and result.get("ok")
    ):
        card = result.get("card") if isinstance(result.get("card"), dict) else {}
        sys.stdout.write(str(card.get("example_prompt") or "") + "\n")
    else:
        cli_contract.emit(result, pretty=getattr(args, "pretty", False))
    return cli_contract.exit_code(result)


if __name__ == "__main__":
    sys.exit(main())
