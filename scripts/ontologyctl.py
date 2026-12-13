#!/usr/bin/env python3
"""本体服务运维 CLI（003 批次 REQ-04/REQ-07：统一管理命令）。

聚合 REST API（正式变更入口）+ git（版本管理/回滚）+ MCP（进程探测/热重载触发）。

用法（在项目根执行）:
    .venv/bin/python scripts/ontologyctl.py status                  # 服务 + 本体 + MCP 状态
    .venv/bin/python scripts/ontologyctl.py reload                  # API reload + MCP kill -HUP
    .venv/bin/python scripts/ontologyctl.py commit -m "新增合规任务" # 本体变更入 git + tag
    .venv/bin/python scripts/ontologyctl.py diff                    # 未提交变更预览
    .venv/bin/python scripts/ontologyctl.py rollback [tag]          # 回滚本体文件并 reload
    .venv/bin/python scripts/ontologyctl.py log                     # git log + changelog
默认输出单行 JSON，`--pretty` / `-p` 缩进美化；`--json` 是兼容别名（默认已输出 JSON）。
失败写 stdout 统一形状 `{"ok":false,"error_code":…,"error":…,"fix":…}`，退出码见 `--help` 末尾。

约定：
    API_BASE          环境变量 DOUBAO_API_BASE（默认 http://127.0.0.1:8000）
    权威源            ONTOLOGY_GIT_ROOT（git 仓库根，默认 = 脚本所在目录的上级 = 项目根）
    MCP 进程          pgrep -f mcp/mcp_server.py + 端口 9000 探测（只读，不依赖服务）
"""

import argparse
import json
import os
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


def _run(cmd: list, cwd=GIT_ROOT) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    return p.returncode, (p.stdout or p.stderr).strip()


def _mcp_probe() -> dict:
    """MCP 进程与端口状态（只读探测）。"""
    rc, out = _run(["pgrep", "-f", MCP_MARKER])
    pids = out.splitlines() if rc == 0 and out else []
    port_rc, _ = _run(["lsof", "-iTCP:%d" % MCP_PORT, "-sTCP:LISTEN"])
    return {"running": bool(pids), "pids": pids[:5], "port": MCP_PORT, "port_listening": port_rc == 0}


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
    if mcp["running"]:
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
    """卸载：先整体移到 backups/ 再删记录——装错了还能拿回来。"""
    import shutil
    from pathlib import Path

    from domains.installer import unique_backup_path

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

    # #579：与 install 共用唯一化命名——同一秒内 install + uninstall 不会撞目录。
    backup = unique_backup_path(Path(PROJECT_ROOT) / "backups" / "domains", name)
    shutil.move(str(pkg), str(backup))
    meta = Path(cfg.root) / ".installed" / f"{name}.json"
    if meta.is_file():
        meta.unlink()
    return {
        "ok": True,
        "uninstalled": name,
        "backup": str(backup),
        "default": cfg.effective_default(),
        "installed_domains": cfg.installed(),
    }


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


def cmd_domain(args) -> dict:
    """领域包管理：install / ensure / list / uninstall / use / doctor / check / scaffold / replay。"""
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
    csub.add_parser("list", help="待确认清单（三类候选汇总）", parents=[common])
    cap = csub.add_parser("approve", help="人工批准：写源码后尝试重装", parents=[common])
    cap.add_argument("candidate_id", help="候选 id（c-...）")
    cap.add_argument("--actor", default="human", help="批准人（写入审计字段）")
    cap.add_argument("--no-install", action="store_true", help="只写源码，不自动重装")
    cap.add_argument("--verify-seed", action="store_true", help="毕业题回写后核对种子题目 id")
    crej = csub.add_parser("reject", help="拒绝候选（不写源码）", parents=[common])
    crej.add_argument("candidate_id", help="候选 id（c-...）")
    crej.add_argument("--actor", default="human", help="操作人")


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
    csub = parser.add_subparsers(dest="cq_action", required=True)
    export = csub.add_parser("export-ci", help="导出固定落点并执行，写 CI 留痕", parents=[common])
    export.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    export.add_argument("--no-run", action="store_true", help="只导出，不执行")
    wb = csub.add_parser("writeback", help="生成毕业题回写候选（不写种子）", parents=[common])
    wb.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    wb.add_argument("--source", default=None, help="源码包目录（缺省运行态包目录）")
    rep = csub.add_parser(
        "repair-seed", help="迁移存量污染种子：删除派生视图字段（只删已知派生字段）",
        parents=[common],
    )
    rep.add_argument("--domain", default=None, help="领域名（缺省当前默认领域）")
    rep.add_argument("--dry-run", action="store_true", help="只报告将删除的字段，不改文件")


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

    from reasoner.engine import OntologyEngine

    engine = OntologyEngine(onto)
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
    seed_path = package / "cq_tests.json"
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
        source_dir=getattr(args, "source", None) or package,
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


def cmd_cq(args) -> dict:
    action = getattr(args, "cq_action", None)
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


SUBCOMMANDS = {
    "status": (cmd_status, "聚合 health + 本体状态 + MCP 探测；--require 指定参与判定的依赖（缺省 api,ontology）"),
    "reload": (cmd_reload, "API reload + MCP kill -HUP 热重载"),
    "commit": (cmd_commit, "本体变更入 git 并打 tag（需 -m 提交信息）"),
    "diff": (cmd_diff, "未提交变更预览（服务 changelog + git status）"),
    "rollback": (cmd_rollback, "git checkout 本体文件并 reload（可指定 tag）"),
    "log": (cmd_log, "git log（本体相关）+ 服务 changelog + tags"),
    "domain": (cmd_domain, "领域包管理：install / ensure / list / uninstall / use / doctor / check / scaffold / replay / candidates"),
    "artifact": (cmd_artifact, "独立产物仓：export --round R [--all] / manifest / rebuild / replay --subject S [--verify]"),
    "release": (cmd_release, "发布账本：create / list / show / diff（领域包内）/ system（系统索引）"),
    "cq": (cmd_cq, "CQ 工程：export-ci（导出并执行）/ writeback（回写候选）/ repair-seed（迁移污染种子）"),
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
    cli_contract.emit(result, pretty=getattr(args, "pretty", False))
    return cli_contract.exit_code(result)


if __name__ == "__main__":
    sys.exit(main())
