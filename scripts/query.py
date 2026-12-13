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

能力发现与通用调用（B：换领域不再靠猜）:
    python query.py capabilities                      # 当前领域能做什么（kind + 槽位状态）
    python query.py schema                            # 新建实体该填哪些字段
    python query.py call --kind <k> --params '<json>' # 通用只读能力入口
    python query.py call --kind assign --params '{"task":"t","agent":"a"}' --apply  # 变更能力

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
# 能力发现与通用调用（#583 B）。
CLI_KINDS = ("capabilities", "schema", "call")
KNOWN_KINDS = LEGACY_KINDS + GENERIC_KINDS + CLI_KINDS

# B1：能力清单是 CLI 契约，只投影固定字段——guide 增字段不自动透出。
CAPABILITY_HINT = (
    "调用：query.py call --kind <k> --params '<json>'；实体字段：query.py schema"
)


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


def _health() -> dict | None:
    """服务端 health body；连不上返回 None（调用方决定走向）。"""
    try:
        return _http_call("GET", "/api/health")
    except Exception:  # noqa: BLE001 —— 探活失败不阻塞主请求的错误分类
        return None


def _server_domain() -> str | None:
    """读服务端当前领域；连不上或服务端报错都返回 None（由后续调用决定走向）。"""
    body = _health()
    if not body:
        return None
    return str(body.get("domain") or "") or None


class _CapabilityRequest:
    """与框架 `CapabilityQueryRequest` 同形的轻量请求（只 `.kind` / `.params`）。

    CLI 本地通道不引入 FastAPI / pydantic：处理器只读这两个属性，与框架一致。
    """

    def __init__(self, kind: str, params: dict):
        self.kind = kind
        self.params = params


def _http_capability(kind: str, params: dict, *, apply: bool,
                     persist: bool = False) -> dict:
    """HTTP 能力入口：读走 capabilities/query，写走 capabilities/apply。"""
    payload = {"kind": kind, "params": params}
    if apply:
        payload["persist"] = bool(persist)
        return _http_call("POST", "/api/domains/current/capabilities/apply", payload)
    return _http_call("POST", "/api/domains/current/capabilities/query", payload)


def http_query(kind: str, args) -> dict:
    if kind == "ontology":
        return _http_call("GET", "/api/domains/current/ontology")
    if kind == "consistency":
        return _http_call("POST", "/api/domains/current/consistency")
    if kind == "explain":
        return _http_call("POST", "/api/domains/current/explain")
    if kind in ("capability_match", "orchestrate"):
        # 旧子命令是薄封装：组 payload 后交给同一个能力入口。
        return _http_capability(kind, {"task": args.task}, apply=False)
    if kind == "assign":
        # 写端点与读端点物理分离：assign 会改图，走 capabilities/apply。
        return _http_capability(
            kind, {"task": args.task, "agent": args.agent}, apply=True,
        )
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


def _local_capability(kind: str, params: dict, *, apply: bool) -> dict:
    """本地能力分派（与服务端同一套签名）。

    依次尝试：
      1. 领域注册的 `QUERY_HANDLERS` / `APPLY_HANDLERS`（签名 `(adapter, request)`）；
      2. 适配器上的同名方法（`consistency` / `explain` / `graph_export` / `create`
         这类框架 / 领域动作没有注册处理器）——无参调用，stderr 标注「已降级」；
      3. 都没有 → 带可用清单的 `ValueError`（入口转 `UNSUPPORTED_KIND`，退 5）。
    """
    from ontology_plugin_sdk.protocol import apply_handlers, query_handlers

    ad = _adapter()
    query_table = query_handlers(ad)
    apply_table = apply_handlers(ad)

    if apply:
        if kind in query_table and kind not in apply_table:
            raise ValueError(
                f"{kind} 是只读能力，请去掉 --apply（或改用 capabilities/query）"
            )
        table = apply_table
    else:
        if kind in apply_table and kind not in query_table:
            raise ValueError(
                f"{kind} 是变更能力，请加 --apply（或改用 capabilities/apply）"
            )
        table = query_table

    handler = table.get(kind)
    if handler is not None:
        return handler(ad, _CapabilityRequest(kind, params))

    method = getattr(ad, kind, None)
    if callable(method):
        print(
            f"[info] {kind} 未注册处理器，已按同名方法调用（params 作为单参传入）",
            file=sys.stderr,
        )
        result = method(params) if params else method()
        return result

    declared = getattr(ad, "CAPABILITIES", None)
    available = sorted(set(table) | set(declared or ()))
    label = "变更" if apply else "只读"
    raise ValueError(
        f"不支持的能力名: {kind}；本地{label}可用：{available or '（无）'}"
    )


def _capabilities_http() -> dict:
    """B1 HTTP：从 `GET /api/domains/current/guide` 取能力，只投影固定字段。"""
    guide = _http_call("GET", "/api/domains/current/guide")
    runtime = guide.get("runtime") or {}
    slots = [
        {
            "capability": item.get("capability"),
            "state": item.get("state"),
            "reason": item.get("reason"),
            "note": item.get("note"),
        }
        for item in (guide.get("capability_slots") or [])
        if isinstance(item, dict)
    ]
    contract = (_health() or {}).get("contract") or {}
    return {
        "ok": True,
        "source": "http",
        "domain": guide.get("domain"),
        "mode": guide.get("mode"),
        "query_kinds": list(runtime.get("query_kinds") or []),
        "apply_kinds": list(runtime.get("apply_kinds") or []),
        "slots": slots,
        "dangling": list(contract.get("dangling") or []),
        "hint": CAPABILITY_HINT,
    }


def _capabilities_local(domain_name: str | None) -> dict:
    """B1 本地：读处理器表；拿不到状态与说明就明说 `slots=null`，不编。"""
    from ontology_plugin_sdk.protocol import (
        apply_handlers,
        dangling_capabilities,
        query_handlers,
    )

    ad = _adapter()
    return {
        "ok": True,
        "source": "local",
        "domain": domain_name,
        "mode": "domain",
        "query_kinds": sorted(query_handlers(ad)),
        "apply_kinds": sorted(apply_handlers(ad)),
        "slots": None,
        "dangling": dangling_capabilities(ad),
        "hint": CAPABILITY_HINT,
    }


def _schema_http() -> dict:
    """B2 HTTP：转发 `GET /api/domains/current/entities/schema`。"""
    result = _http_call("GET", "/api/domains/current/entities/schema")
    if isinstance(result, dict):
        result.setdefault("source", "http")
    return result


def _schema_local(domain_name: str | None) -> dict:
    """B2 本地：校验 `adapter.ENTITY_SCHEMA` 后输出字段形状。"""
    from ontology_plugin_sdk.protocol import (
        entity_schema,
        supports,
        validate_entity_schema,
    )

    ad = _adapter()
    raw = entity_schema(ad)
    if raw is None:
        return {
            "creatable": False,
            "source": "local",
            "domain": domain_name,
            "reason": {
                "code": "no_entity_schema",
                "message": "当前领域未声明 ENTITY_SCHEMA，不提供通用创建",
                "why": "字段形状属于领域；没有声明就无法给出可校验的字段。",
            },
        }
    schema = validate_entity_schema(raw)
    return {
        "creatable": supports(ad, "create"),
        "source": "local",
        "domain": domain_name,
        **schema,
    }


def _parse_params(raw: str | None) -> dict:
    """解析 `--params`（JSON 对象，缺省空字典）。"""
    import json

    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"--params 不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(
            f"--params 应为 JSON 对象，实际 {type(data).__name__}；"
            '例如 --params \'{"task":"t_login_dev"}\''
        )
    return data


def _call_http(args) -> dict:
    """B3 HTTP：`call` 走读 / 写能力端点；`--persist` 只对变更通道有意义。"""
    params = _parse_params(args.params)
    if args.persist and not args.apply:
        raise ValueError("--persist 只能与 --apply 一起使用")
    if args.apply:
        print(
            "[info] 变更通道会改图，不保证幂等；--persist 才落盘",
            file=sys.stderr,
        )
    return _http_capability(
        args.cap_kind, params, apply=args.apply, persist=args.persist,
    )


def _call_local(args) -> dict:
    """B3 本地：走领域处理器表；`--persist` 由领域处理器决定（只提示）。"""
    params = _parse_params(args.params)
    if args.persist and not args.apply:
        raise ValueError("--persist 只能与 --apply 一起使用")
    if args.apply:
        print("[info] 变更通道会改图，不保证幂等", file=sys.stderr)
    if args.persist:
        print(
            "[info] --persist 仅在 HTTP 变更通道生效；本地落盘由领域处理器决定",
            file=sys.stderr,
        )
    return _local_capability(args.cap_kind, params, apply=args.apply)


def local_query(kind: str, args) -> dict:
    eng = _engine()
    if kind in ("capability_match", "orchestrate"):
        return _local_capability(kind, {"task": args.task}, apply=False)
    if kind == "assign":
        return _local_capability(
            kind, {"task": args.task, "agent": args.agent}, apply=True,
        )
    if kind in ("create", "classify"):
        return _local_capability("create", {
            "name": args.name,
            "capabilities": args.capabilities,
            "constraints": args.constraints,
            "risk_level": args.risk,
        }, apply=True)
    if kind == "consistency":
        return _local_capability("consistency", {}, apply=False)
    if kind == "explain":
        return _local_capability("explain", {}, apply=False)
    if kind == "ontology":
        return _local_capability("graph_export", {}, apply=False)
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


def _http_mode(kind: str, args) -> dict:
    """按子命令选择 HTTP 走向（能力发现 / schema / 通用调用 / 旧子命令）。"""
    if kind == "capabilities":
        return _capabilities_http()
    if kind == "schema":
        return _schema_http()
    if kind == "call":
        return _call_http(args)
    return http_query(kind, args)


def _local_mode(kind: str, args, domain_name: str | None) -> dict:
    """按子命令选择本地走向；能力发现 / schema 明说「拿不到状态」。"""
    if kind == "capabilities":
        return _capabilities_local(domain_name)
    if kind == "schema":
        return _schema_local(domain_name)
    if kind == "call":
        return _call_local(args)
    return local_query(kind, args)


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
        return _local_mode(kind, args, domain_name), domain_name, "local"

    if args.http:
        server = _server_domain()
        if args.domain and server and server != args.domain:
            raise DomainMismatch(args.domain, server)
        return _http_mode(kind, args), args.domain or server, "http"

    # 自动：服务在跑就先问服务端当前是谁，避免「拿 A 的结果贴 B 的标签」。
    server = _server_domain()
    if args.domain and server and server != args.domain:
        print(
            f"[info] 服务当前领域为 {server}，已按 {args.domain} 走本地引擎",
            file=sys.stderr,
        )
        domain_name = _local_domain(args.domain)
        return _local_mode(kind, args, domain_name), domain_name, "local"

    try:
        return _http_mode(kind, args), args.domain or server, "http"
    except urllib.error.HTTPError:
        raise                     # 服务端明确拒绝：不回退
    except (urllib.error.URLError, ConnectionError) as exc:
        print(f"[info] HTTP 通道不可用（{exc}），回退内嵌引擎", file=sys.stderr)
        domain_name = _local_domain(args.domain)
        return _local_mode(kind, args, domain_name), domain_name, "local"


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

    # 能力发现与通用调用（#583 B）
    sub.add_parser(
        "capabilities", parents=[common],
        help="当前领域能做什么（query_kinds / apply_kinds / 槽位状态）",
    )
    sub.add_parser(
        "schema", parents=[common],
        help="当前领域的实体字段形状（新建实体该填什么）",
    )
    p = sub.add_parser(
        "call", parents=[common],
        help="通用能力入口：按 --kind 调只读 / 变更能力",
    )
    p.add_argument("--kind", dest="cap_kind", required=True,
                   help="能力名；可用值见 query.py capabilities")
    p.add_argument("--params", default="{}",
                   help="能力参数 JSON（缺省 {}），键名由当前能力定义")
    p.add_argument("--apply", action="store_true",
                   help="走变更通道（会改图，不保证幂等）")
    p.add_argument("--persist", action="store_true",
                   help="变更落盘（仅 HTTP --apply 生效；需与 --apply 同用）")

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
            if (
                "未知查询类型" in message
                or "不支持的能力名" in message
                or "是变更能力" in message
                or "是只读能力" in message
            ):
                payload = cli_contract.fail(
                    "UNSUPPORTED_KIND",
                    message,
                    fix="python scripts/query.py capabilities",
                    hint="先查当前领域可用能力，再换 --kind 或换领域",
                )
            else:
                payload = cli_contract.fail(
                    "INVALID_ARGUMENT", message,
                    fix="python scripts/query.py --help",
                )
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
