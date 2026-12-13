#!/usr/bin/env python3
"""本体推理查询 CLI（双通道：HTTP API / 内嵌引擎）。

领域子命令（语义配置化，默认绑定「智能体任务编排」本体）:
    python query.py capability_match --task t_login_dev
    python query.py orchestrate      --task t_feature
    python query.py assign           --task t_compliance_dev --agent junior_dev
    python query.py create           --name t_chat_task --capabilities Coding --constraints ComplianceRequirement --risk 5
                                     # classify 是它的旧名（等价）；字段名取决于领域 ENTITY_SCHEMA
    python query.py consistency
    python query.py explain
    python query.py ontology

通用子命令（L1：与本体定义无关，任意 .owl 可用）:
    python query.py query-sparql  --sparql "SELECT ?a ?t WHERE { ?a <...can_execute> ?t }"
    python query.py individuals   --class Agent
    python query.py classes
    python query.py types         --individual dev_agent
    python query.py property      --subject dev_agent --property has_capability
    python query.py infer

通道选择:
    默认先走 HTTP（DOUBAO_API_BASE，默认 http://127.0.0.1:8000），**只有连不上**时
    才回退内嵌引擎（结果里 `channel` 标记实际通道）；服务端 4xx/5xx 不回退。
    --http 强制 HTTP（失败即报错）；--local 强制内嵌引擎（不依赖服务）。

失败形状（stdout，退出码见 --help）:
    {"ok": false, "error_code": "...", "error": "...", "fix": "...", "hint": null, ...}
"""

import argparse
import os
import sys
import traceback
import urllib.error

# ---------- 路径 ----------
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPTS_DIR)   # 仓库根目录
# 本体路径不再写死：由运行态配置（domains.root + default）解析，
# 与 API / MCP 用同一套判据——否则 CLI 会悄悄查另一个领域的本体。
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import cli_contract  # noqa: E402 —— 依赖上面的 sys.path 补充

API_BASE = os.environ.get("DOUBAO_API_BASE", "http://127.0.0.1:8000").rstrip("/")

# 旧子命令（薄封装，保留给既有文档与脚本）。
LEGACY_KINDS = (
    "capability_match", "orchestrate", "assign", "create", "classify",
    "consistency", "explain", "ontology",
)
# 通用层（L1，与本体定义无关）。
GENERIC_KINDS = (
    "query-sparql", "individuals", "classes", "types", "property", "infer",
)
KNOWN_KINDS = LEGACY_KINDS + GENERIC_KINDS


class DomainMismatch(Exception):
    """`--http` 指定的领域与服务端当前领域不一致（不回退、不冒充）。"""

    def __init__(self, requested: str, server: str):
        super().__init__(f"服务当前领域为 {server}，--domain 指定 {requested}")
        self.requested = requested
        self.server = server


# ---------- HTTP 通道 ----------
def _http_call(method: str, path: str, payload: dict | None = None) -> dict:
    import json
    import urllib.request

    url = f"{API_BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _server_domain() -> str | None:
    """读服务端当前领域；连不上或服务端报错都返回 None（由后续调用决定走向）。"""
    try:
        body = _http_call("GET", "/api/health")
    except Exception:  # noqa: BLE001 —— 探活失败不阻塞主请求的错误分类
        return None
    return str(body.get("domain") or "") or None


def http_query(kind: str, args) -> dict:
    if kind == "ontology":
        return _http_call("GET", "/api/domains/current/ontology")
    if kind == "consistency":
        return _http_call("POST", "/api/domains/current/consistency")
    if kind == "explain":
        return _http_call("POST", "/api/domains/current/explain")
    if kind in ("capability_match", "orchestrate"):
        # 只读能力只需 task；顶层不再有 task / agent，能力参数一律进 params。
        payload = {"kind": kind, "params": {"task": args.task}}
        return _http_call("POST", "/api/domains/current/capabilities/query", payload)
    if kind == "assign":
        # 写端点与读端点物理分离：assign 会改图，走 capabilities/apply。
        payload = {"kind": kind, "params": {"task": args.task, "agent": args.agent}}
        return _http_call("POST", "/api/domains/current/capabilities/apply", payload)
    if kind in ("create", "classify"):
        # 通用实体创建：payload 的形状由领域 ENTITY_SCHEMA 声明，
        # CLI 这几个开关只是 agent_task 这一种领域的便利包装。
        return _http_call("POST", "/api/domains/current/entities", {
            "payload": {
                "name": args.name,
                "capabilities": args.capabilities,
                "constraints": args.constraints,
                "risk_level": args.risk,
            },
        })
    # 通用接口（L1）
    if kind == "query-sparql":
        return _http_call("POST", "/api/query", {"sparql": args.sparql})
    if kind == "individuals":
        return _http_call("POST", "/api/individuals", {"class_name": args.class_name})
    if kind == "classes":
        return _http_call("POST", "/api/classes")
    if kind == "types":
        return _http_call("POST", "/api/types", {"individual": args.individual})
    if kind == "property":
        return _http_call("POST", "/api/property", {"subject": args.subject, "property": args.property})
    if kind == "infer":
        return _http_call("POST", "/api/infer")
    raise ValueError(
        f"未知查询类型: {kind}；可用：{', '.join(KNOWN_KINDS)}"
    )


# ---------- 内嵌引擎通道（零服务依赖） ----------
_M = None


def _manager():
    """领域运行态：默认领域由配置决定，可用 --domain 覆盖。"""
    global _M
    if _M is None:
        sys.path.insert(0, ROOT_DIR)
        from domains import DomainManager

        _M = DomainManager()
    return _M


def _engine():
    # 直接使用仓库内通用引擎（reasoner/engine.py，单一事实源）
    return _manager().engine


def _adapter():
    # 领域适配器：动态加载（与服务端同一套代码）
    return _manager().adapter


def local_query(kind: str, args) -> dict:
    eng = _engine()
    ad = _adapter()
    if kind == "capability_match":
        return ad.capability_match(ad.NS[args.task])
    if kind == "orchestrate":
        return ad.orchestrate(ad.NS[args.task])
    if kind == "assign":
        return ad.assign(ad.NS[args.task], ad.NS[args.agent])
    if kind in ("create", "classify"):
        return ad.create({
            "name": args.name,
            "capabilities": args.capabilities,
            "constraints": args.constraints,
            "risk_level": args.risk,
        })
    if kind == "consistency":
        return ad.consistency()
    if kind == "explain":
        return ad.explain()
    if kind == "ontology":
        return ad.graph_export()
    # 通用接口（L1）
    if kind == "query-sparql":
        result = eng.query_sparql(args.sparql)
        return result if isinstance(result, dict) else {"results": result}
    if kind == "individuals":
        return {"class": args.class_name, "individuals": eng.individuals(args.class_name)}
    if kind == "classes":
        return {"classes": eng.classes()}
    if kind == "types":
        return {"individual": args.individual, "types": eng.types_of(args.individual)}
    if kind == "property":
        return {"subject": args.subject, "property": args.property,
                "values": eng.property_values(args.subject, args.property)}
    if kind == "infer":
        return eng.infer()
    raise ValueError(
        f"未知查询类型: {kind}；可用：{', '.join(KNOWN_KINDS)}"
    )


# ---------- 通道选择 ----------
def _local_domain(requested: str | None) -> str | None:
    """加载（或读取）本地领域，返回其内部标识；失败交给入口分类。"""
    if requested:
        handle = _manager().activate(requested)
    else:
        handle = _manager().current()
    return getattr(handle, "name", requested)


def _run(args) -> tuple[dict, str | None, str]:
    """执行一次查询，返回 `(result, domain, channel)`。

    通道纪律（#583 A3/A4/A5）：
      * 只有 `URLError` / `ConnectionError`（真连不上）才回退本地；
      * `HTTPError` 4xx/5xx 不回退，交给入口按服务端 detail 报错；
      * `--domain` 与服务端当前领域不一致时，默认走本地而不是冒充；
      * `--http` 不加载本地领域：服务能回答就不该要求本机也装一份。
    """
    kind = args.kind

    if args.local:
        domain_name = _local_domain(args.domain)
        return local_query(kind, args), domain_name, "local"

    if args.http:
        server = _server_domain()
        if args.domain and server and server != args.domain:
            raise DomainMismatch(args.domain, server)
        return http_query(kind, args), args.domain or server, "http"

    # 自动：服务在跑就先问服务端当前是谁，避免「拿 A 的结果贴 B 的标签」。
    server = _server_domain()
    if args.domain and server and server != args.domain:
        print(
            f"[info] 服务当前领域为 {server}，已按 {args.domain} 走本地引擎",
            file=sys.stderr,
        )
        return local_query(kind, args), _local_domain(args.domain), "local"

    try:
        return http_query(kind, args), args.domain or server, "http"
    except urllib.error.HTTPError:
        raise                     # 服务端明确拒绝：不回退
    except (urllib.error.URLError, ConnectionError) as exc:
        print(f"[info] HTTP 通道不可用（{exc}），回退内嵌引擎", file=sys.stderr)
        return local_query(kind, args), _local_domain(args.domain), "local"


def _failure_for_http(exc: urllib.error.HTTPError) -> dict:
    """HTTPError → 统一失败壳；能力名错误细分为 UNSUPPORTED_KIND。"""
    info = cli_contract.classify_http(exc)
    detail = str(info.get("detail") or info.get("message") or "")
    status = info.get("status")
    if status == 400 and ("不支持的能力名" in detail or "是变更能力" in detail):
        return cli_contract.fail(
            "UNSUPPORTED_KIND",
            detail,
            fix="python scripts/query.py capabilities",
            hint="先查当前领域可用能力，再换 --kind 或换领域",
            http_status=status,
            channel="http",
        )
    return cli_contract.fail(
        "HTTP_REJECTED",
        detail,
        fix=f"curl -s {API_BASE}/api/health",
        hint="服务端拒绝了请求；error 里是服务端 detail 原文，不回退本地",
        http_status=status,
        channel="http",
    )


# ---------- 入口 ----------
def main() -> int:
    common = cli_contract.CliArgumentParser(add_help=False)
    common.add_argument("--http", action="store_true", help="强制 HTTP 通道（失败即报错）")
    common.add_argument("--local", action="store_true", help="强制内嵌引擎通道（不依赖服务）")
    common.add_argument("--json", action="store_true", help="兼容别名（默认已输出 JSON）")
    common.add_argument("--pretty", "-p", action="store_true",
                        help="缩进美化输出（人工阅读；机器请用默认单行）")
    common.add_argument("--debug", action="store_true", help="未捕获异常时打印完整堆栈")

    class QueryParser(cli_contract.CliArgumentParser):
        def error(self, message: str) -> None:  # noqa: D401 —— 覆盖父类
            if "--domain" in message:
                message = f"{message}（--domain 需写在子命令之前）"
            super().error(message)

    parser = QueryParser(
        description="调用领域本体的推理引擎（领域由运行态配置决定）",
        parents=[common],
        epilog=cli_contract.EXIT_LEGEND,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--domain", default=None,
                        help="领域包标识（缺省取配置 domains.default；需写在子命令之前）")
    sub = parser.add_subparsers(dest="kind", required=True)

    for name in ("capability_match", "orchestrate"):
        p = sub.add_parser(
            name, parents=[common],
            help=f"{'能力匹配' if name == 'capability_match' else '任务编排'}",
        )
        p.add_argument("--task", "-t", required=True, help="任务个体短名，如 t_login_dev / t_feature")
        p.add_argument("--agent", "-a", default="", help="（assign 用）智能体短名")

    p = sub.add_parser("assign", parents=[common], help="任务分配 + R4 合规冲突检测")
    p.add_argument("--task", "-t", required=True)
    p.add_argument("--agent", "-a", required=True, help="智能体短名，如 dev_agent / junior_dev")

    p = sub.add_parser(
        "create", aliases=["classify"], parents=[common],
        help="按领域 schema 新建实体（classify 为旧名，等价）",
    )
    p.add_argument("--name", "-n", default="t_chat_task", help="新任务名（自动去重）")
    p.add_argument("--capabilities", nargs="+", default=["Coding"], help="所需能力类名，如 Coding")
    p.add_argument("--constraints", nargs="+", default=[], help="约束类名，如 ComplianceRequirement")
    p.add_argument("--risk", "-r", type=int, default=5, help="风险等级 1-5")

    for name in ("consistency", "explain", "ontology"):
        sub.add_parser(
            name, parents=[common],
            help={"consistency": "一致性/合规冲突检查",
                  "explain": "最近一次推理的推导链",
                  "ontology": "本体结构（图谱数据）"}[name],
        )

    # 通用接口（L1，与本体定义无关）
    p = sub.add_parser("query-sparql", parents=[common], help="SPARQL 查询")
    p.add_argument("--sparql", required=True, help="SPARQL SELECT 语句")

    p = sub.add_parser("individuals", parents=[common], help="指定类的个体列表")
    p.add_argument("--class", dest="class_name", required=True, help="类短名，如 Agent / Task / Capability")

    sub.add_parser("classes", parents=[common], help="全部类层次")

    p = sub.add_parser("types", parents=[common], help="个体的推理后类型")
    p.add_argument("--individual", "-i", required=True, help="个体短名，如 dev_agent")

    p = sub.add_parser("property", parents=[common], help="主体-属性取值")
    p.add_argument("--subject", "-s", required=True, help="主体短名")
    p.add_argument("--property", "-P", required=True, help="属性短名，如 has_capability")

    sub.add_parser("infer", parents=[common], help="重新执行推理并返回统计")

    args = parser.parse_args()

    domain_name = getattr(args, "domain", None)
    channel = "none"
    try:
        result, domain_name, channel = _run(args)
    except DomainMismatch as exc:
        payload = cli_contract.fail(
            "CONFLICT",
            f"DOMAIN_MISMATCH：服务当前领域为 {exc.server}，--domain 指定 {exc.requested}",
            fix=f"python scripts/query.py --domain {exc.requested} <子命令> --local",
            hint="或重启服务并把默认领域切到请求的领域；--http 不回退到另一个领域",
        )
        payload["exit_code"] = cli_contract.EXIT_USAGE
        cli_contract.emit(payload, pretty=args.pretty)
        return payload["exit_code"]
    except urllib.error.HTTPError as exc:
        payload = _failure_for_http(exc)
        cli_contract.emit(payload, pretty=args.pretty)
        return cli_contract.exit_code(payload)
    except (urllib.error.URLError, ConnectionError) as exc:
        info = cli_contract.classify_http(exc)
        payload = cli_contract.fail(
            "ENV_UNREACHABLE",
            f"无法连接 {API_BASE}：{info['message']}",
            fix="make run",
            hint="服务未启动时可用 --local 走内嵌引擎",
        )
        cli_contract.emit(payload, pretty=args.pretty)
        return cli_contract.exit_code(payload)
    except Exception as exc:  # noqa: BLE001 —— 入口收敛，traceback 不上屏
        if any(base.__name__ == "DomainNotFoundError" for base in type(exc).__mro__):
            payload = cli_contract.fail(
                "DOMAIN_NOT_FOUND",
                str(exc),
                fix="python scripts/ontologyctl.py domain list",
                hint="换 --domain 或先安装该领域包",
            )
        elif isinstance(exc, AttributeError):
            payload = cli_contract.fail(
                "UNSUPPORTED_KIND",
                f"{type(exc).__name__}: {exc}",
                fix="python scripts/query.py capabilities",
                hint="当前领域没有这个能力；换子命令或换领域",
            )
        elif isinstance(exc, ValueError):
            message = str(exc)
            code = "UNSUPPORTED_KIND" if "未知查询类型" in message else "INVALID_ARGUMENT"
            payload = cli_contract.fail(code, message, fix="python scripts/query.py --help")
        else:
            if args.debug:
                traceback.print_exc()
            payload = cli_contract.fail(
                "INTERNAL",
                f"{type(exc).__name__}: {exc}",
                hint="加 --debug 查看完整堆栈",
            )
        cli_contract.emit(payload, pretty=args.pretty)
        return cli_contract.exit_code(payload)

    if isinstance(result, dict):
        result = {"domain": domain_name, "channel": channel, **result}
    cli_contract.emit(result, pretty=args.pretty)
    return cli_contract.exit_code(result if isinstance(result, dict) else {"ok": True})


if __name__ == "__main__":
    sys.exit(main())
