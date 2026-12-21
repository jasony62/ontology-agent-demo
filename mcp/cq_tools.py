"""CQ 集 MCP 工具面（#171 / #172 / #174 / #175）：独立于领域包，随本体走。

挂在 `/mcp/cq`，只依赖 `get_engine()` 与 `get_cq_context()`（ontology_id + 播种
文件），不需要 `domains/<name>/mcp.py`。错误统一为
`{ok: false, error: {code, message}}`，不裸抛 `str(exc)`。

身份：默认取 `get_cq_context()`（与 REST 共用 #164 的 `identity_for`）；
所有工具也接受可选 `ontology_id` 显式覆盖。覆盖值只允许当前身份、已存在的
工作区 id 或当前领域名——不接受任意路径，避免 `../` 逃逸。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from api import workspaces
from cq import agenda, assertion_namespace, cq_runner, cq_store, prompts_store, requirements as requirements_store, training_log, training_service
from cq import coverage as cq_mention_coverage
from cq.constants import EXPECTED_TYPES
from ontology_plugin_sdk.cq import gen, tbox
from reasoner.cq_locate import locate_cq
from reasoner.engine import SparqlTimeoutError

_SAFE_ID = re.compile(r"^[\w-]+$")
# #440：actor 是调用方自报的角色（管家 / 出题官 …），只校验格式、不做白名单，
# 新增角色不该改代码；语义类仍是 agent，不开放 actor_type。
_ACTOR = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_ACTOR_HINT = "actor 只接受小写字母开头、最长 32 位的 [a-z0-9_-]（如 guanjia / chutiguan）"


def _error(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "message": message}, **extra}


def _actor_name(actor: str) -> tuple[str, dict | None]:
    """空值回落 mcp（旧客户端行为不变）；非法格式返回结构化 invalid_actor。"""
    value = str(actor or "").strip()
    if not value:
        return "mcp", None
    if not _ACTOR.match(value):
        return "", _error("invalid_actor", _ACTOR_HINT)
    return value, None


def _round_name(round_id: str) -> tuple[str, dict | None]:
    """#446：轮次标识与事件流同尺子；空值表示未归属，不报错。"""
    try:
        return training_log.validate_round_id(round_id), None
    except ValueError as exc:
        return "", _error("invalid_round_id", str(exc))


def _write_error(exc: Exception, code: str) -> dict:
    """#285：审核门禁拒绝保持结构化 code，便于智能体区分「待审核」与普通非法值。"""
    if isinstance(exc, cq_store.ReviewPendingError):
        payload = exc.payload()
        return _error(payload["code"], payload["message"],
                      blocking=payload["blocking"], total_pending=payload["total_pending"])
    return _error(code, str(exc))


def _extra_terms(engine) -> set[str] | None:
    """从当前本体导出质检锚点术语（类/属性短名，与出题指引同源）。"""
    if engine is None or not hasattr(engine, "g"):
        return None
    schema = tbox.schema_map(engine)
    return {item["name"] for item in schema["classes"]} | set(schema["properties"])


def register_tools(server, get_engine, get_cq_context) -> None:
    """注册 CQ 工具；get_cq_context() → (ontology_id, seed_path|None)。"""

    # #245：播种来源指纹由宿主注入；MCP 进程与 REST 各注册一次，互不依赖。
    cq_store.set_fingerprint_provider(
        lambda: cq_store.ontology_fingerprint(get_engine())
    )

    def resolve(ontology_id: str = "") -> tuple[str, Path | None]:
        """解析目标身份；显式覆盖必须落在已知工作区或当前身份上。"""
        default_id, seed = get_cq_context()
        wanted = str(ontology_id or "").strip()
        if not wanted or wanted == default_id:
            return default_id, seed
        if not _SAFE_ID.match(wanted):
            raise ValueError(f"非法 ontology_id：{wanted}")
        if workspaces.meta_path(wanted).is_file():
            return wanted, None
        raise ValueError(f"未知 ontology_id：{wanted}（既不是当前身份，也不是已导入工作区）")

    def namespace_error(cases) -> dict | None:
        """#350：写入前拦下「断言前缀不属于当前本体」的题，避免注定不可答。"""
        problem = assertion_namespace.first_mismatch(get_engine(), cases)
        if not problem:
            return None
        return _error(
            "namespace_mismatch", problem["message"],
            namespace=problem["namespace"], expected=problem["expected"],
            case_id=problem["case_id"], examples=problem["examples"],
        )

    @server.tool(description=(
        "读取当前 CQ 集与概览（承诺 / 已定位 / 可答 / 缺口、两档覆盖率）。"
        "format=json（默认）或 cq-test（rdf-construct 兼容 YAML）。"))
    def cq_set_read(format: str = "json", ontology_id: str = "") -> dict:
        try:
            target, seed = resolve(ontology_id)
            data = cq_store.get_set(target, seed)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("read_failed", str(exc))
        if format == "cq-test":
            return {"ok": True, "ontology_id": target, "format": "cq-test",
                    "content": cq_store.export_cq_test(data)}
        if format != "json":
            return _error("bad_format", f"不支持的格式：{format}")
        # #194：pending_decisions / cases[].intent_pending 只在读接口层合并；
        # 原始 cq_set.json 不写这两个视图字段。
        return {"ok": True, "ontology_id": target,
                **training_service.set_view(get_engine(), target, seed)}

    @server.tool(description=(
        "CQ 依据定位（只读、不落库）：基于当前本体词表做最长字典匹配，返回"
        "anchors / anchor_sources / coverage（no_anchors｜gap｜scattered｜has_candidates）/"
        "evidence 明细 / counts / hint，与 REST POST /cq/locate 一致。"))
    def cq_locate(cq: str, ontology_id: str = "") -> dict:
        try:
            target, _ = resolve(ontology_id)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        if not str(cq or "").strip():
            return _error("invalid_case", "CQ 题干不能为空")
        try:
            result = locate_cq(get_engine(), cq)
        except SparqlTimeoutError as exc:
            return _error(
                "query_timeout", str(exc),
                kind=exc.kind, limit_ms=exc.limit_ms,
            )
        except ValueError as exc:
            return _error("invalid_case", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("locate_failed", str(exc))
        # 与 REST 结构一致；额外给 evidence_count，便于智能体只看条数
        return {"ok": True, "ontology_id": target,
                "evidence_count": result["counts"]["total"], **result}

    @server.tool(description=(
        "整集写入 CQ：传 suite+cases 直接覆盖；传 content（cq_set.json 文本）"
        "则按导入规则校验后覆盖。两种方式都原子写并记审计。"))
    def cq_set_write(suite: str = "", cases: list[dict] | None = None,
                     content: str = "", sources: list[dict] | None = None,
                     actor: str = "", round_id: str = "",
                     ontology_id: str = "") -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        round_name, round_error = _round_name(round_id)
        if round_error:
            return round_error
        try:
            target, seed = resolve(ontology_id)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        # #350：整集写入同样要过命名空间预检；content 解析失败交给 import_set 报格式错。
        draft_cases = cases or []
        if content.strip():
            try:
                parsed = json.loads(content)
            except (TypeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                draft_cases = parsed.get("cases") or []
        guard = namespace_error(draft_cases)
        if guard:
            return guard
        try:
            if content.strip():
                data = cq_store.import_set(
                    target, content.encode("utf-8"), actor_type="agent", actor=actor_name,
                    round_id=round_name, seed_path=seed,
                )
            else:
                payload = {"suite": suite, "cases": cases or []}
                # #437：不传 sources 时沿用磁盘登记；显式传 [] 才清空。
                if sources is not None:
                    payload["sources"] = sources
                data = cq_store.save_set(
                    target, payload,
                    actor_type="agent", actor=actor_name, action="save",
                    round_id=round_name, seed_path=seed,
                )
        except ValueError as exc:
            return _write_error(exc, "invalid_set")
        except Exception as exc:  # noqa: BLE001
            return _error("write_failed", str(exc))
        return {"ok": True, "ontology_id": target,
                "suite": data.get("suite") or "", "cases": len(data.get("cases") or [])}

    @server.tool(description=(
        "新增或更新单题：case 含 cq；带 id 且已存在则更新，否则新增（自动分配 id）。"))
    def cq_case_upsert(
        case: dict, actor: str = "", round_id: str = "", ontology_id: str = "",
    ) -> dict:
        if not isinstance(case, dict):
            return _error("invalid_case", "case 必须是对象")
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        round_name, round_error = _round_name(round_id)
        if round_error:
            return round_error
        try:
            target, _ = resolve(ontology_id)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        guard = namespace_error(case)
        if guard:
            return guard
        try:
            case_id = str(case.get("id") or "")
            # #462：读 exists 与写回是同一次读-改-写，必须与其它写路径共用工作区锁。
            with cq_store.ontology_lock(target):
                data = cq_store.get_set(target)
                exists = bool(case_id) and any(
                    str(item.get("id") or "") == case_id for item in data.get("cases") or []
                )
                item = (
                    cq_store.update_case(
                        target, case_id, case, actor_type="agent", actor=actor_name,
                        round_id=round_name,
                    ) if exists else cq_store.add_case(
                        target, case, actor_type="agent", actor=actor_name,
                        round_id=round_name,
                    )
                )
        except ValueError as exc:
            return _write_error(exc, "invalid_case")
        except Exception as exc:  # noqa: BLE001
            return _error("write_failed", str(exc))
        # #197：服务端可见的出题 / 放行动作自动留痕（技能侧不必上报）
        training_service.auto_case_event(
            target, str(item.get("id") or ""),
            added=not exists, status=str(item.get("status") or ""),
            actor=actor_name, round_id=round_name,
        )
        result = {"ok": True, "ontology_id": target, "case": item,
                  "action": "update" if exists else "add"}
        # #464：传了不存在的 id 时 upsert 会静默走新增，调用方只看 ok 会误以为更新成功。
        if case_id and not exists:
            result["id_not_found"] = (
                f"传入的 id「{case_id}」在当前题集中不存在，已按新增处理"
            )
        return result

    @server.tool(description="按稳定 id 删除单题。")
    def cq_case_remove(
        case_id: str, actor: str = "", round_id: str = "", ontology_id: str = "",
    ) -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        round_name, round_error = _round_name(round_id)
        if round_error:
            return round_error
        try:
            target, _ = resolve(ontology_id)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        try:
            removed = cq_store.delete_case(
                target, case_id, actor_type="agent", actor=actor_name,
                round_id=round_name,
            )
        except ValueError as exc:
            return _error("not_found", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("write_failed", str(exc))
        return {"ok": True, "ontology_id": target, "deleted": removed}

    @server.tool(description=(
        "CQ 出题 + 质检合一：draft 为空时返回出题指引（focus 可选）；"
        "传 draft（CQ 字符串或 {cq, anchor_terms} 数组）时对草稿做确定性质检。"))
    def cq_author(focus: str | None = None, draft: list | None = None,
                  ontology_id: str = "") -> dict:
        try:
            target, _ = resolve(ontology_id)  # 身份校验；出题/质检用当前内存引擎
            # #318：配比 / 措辞 / 停用词取工作区配置（领域包 → 框架默认兜底）；
            # 锚点术语仍由运行时本体提供，不读配置里的手写表。
            try:
                prompts = prompts_store.load(target)
            except ValueError as exc:
                return _error("invalid_prompts", str(exc))
            # #306：出题要求与 prompts 一样按工作区存；坏文件按空清单处理。
            # #510：两级合并 + 加载上限，超限如实回传而不静默截断。
            guidance = requirements_store.guidance(target)
            loaded = guidance["items"]
            engine = get_engine()
            if draft:
                return {"ok": True, "result": gen.validate_cqs(
                    draft, prompts=prompts, bank_path=None,
                    extra_terms=_extra_terms(engine),
                    allow_declared_anchors=True,
                    requirements=loaded,
                )}
            guide = gen.guide_cq_generation(
                prompts=prompts, engine=engine, focus=focus, requirements=loaded,
                requirements_total=guidance["total"],
                requirements_limit=guidance["limit"],
            )
            # #175：SDK 默认文案指向已随 #172 收敛掉的 validate_cqs；
            # 改指本端点真实存在的 cq_validate，避免智能体按指引落空。
            guide["next_step"] = "将 LLM 输出交给 cq_validate 质检；通过后 cq_case_upsert 入题"
            return {"ok": True, "result": guide}
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("author_failed", str(exc))

    @server.tool(description=(
        "CQ 质检（只读、不落库）：逐条检查题型是否为 CQ4OE 四类、锚点是否命中当前"
        "本体词表（零证据给 warn）、是否与现有集或本批内重复；返回每条"
        "{ok, reasons, warnings, anchors, coverage, evidence} 与汇总。"))
    def cq_validate(cases: list, ontology_id: str = "") -> dict:
        if not isinstance(cases, list):
            return _error("invalid_cases", "cases 必须是数组")
        try:
            target, seed = resolve(ontology_id)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        try:
            existing = cq_store.get_set(target, seed)
        except Exception as exc:  # noqa: BLE001
            return _error("read_failed", str(exc))

        engine = get_engine()
        # #509：逐题机检人沉淀的出题要求；只出「疑似违反」告警，不影响 ok。
        req_guidance = requirements_store.guidance(target)
        req_items = req_guidance["items"]
        existing_norm: dict[str, str | None] = {}
        for item in existing.get("cases") or []:
            norm = gen.normalize(str(item.get("cq") or ""))
            if norm:
                existing_norm.setdefault(norm, item.get("id"))

        seen: dict[str, int] = {}
        results = []
        for index, raw in enumerate(cases):
            if isinstance(raw, dict):
                text = str(raw.get("cq") or "").strip()
                expected_type = str(raw.get("expected_type") or "").strip()
            else:
                text = str(raw or "").strip()
                expected_type = ""

            reasons: list[str] = []
            warnings: list[str] = []
            if not text:
                reasons.append("题干为空")
            if not expected_type:
                reasons.append("缺少题型（expected_type）")
            elif expected_type not in EXPECTED_TYPES:
                reasons.append(
                    f"题型 {expected_type!r} 不属于 CQ4OE 四类：{' / '.join(EXPECTED_TYPES)}"
                )

            norm = gen.normalize(text) if text else ""
            if norm and norm in existing_norm:
                reasons.append(f"与现有 CQ 集重复（id={existing_norm[norm] or '未知'}）")
            elif norm and norm in seen:
                reasons.append(f"与本批第 {seen[norm] + 1} 题重复")
            if norm:
                seen.setdefault(norm, index)

            location = None
            if text:
                try:
                    location = locate_cq(engine, text)
                except SparqlTimeoutError as exc:
                    return _error(
                        "query_timeout", str(exc),
                        kind=exc.kind, limit_ms=exc.limit_ms,
                    )
                except ValueError as exc:
                    reasons.append(str(exc))
                except Exception as exc:  # noqa: BLE001
                    return _error("validate_failed", str(exc))
                if location:
                    if location["coverage"] == "no_anchors":
                        warnings.append("题干没有命中任何本体术语，无法定位承载条目")
                    elif location["counts"]["total"] == 0:
                        warnings.append("有锚点但 0 条证据（coverage=gap）")

            for finding in gen.check_requirements(text, req_items):
                warnings.append(finding["message"])

            results.append({
                "cq": text,
                "expected_type": expected_type or None,
                "ok": not reasons,
                "reasons": reasons,
                "warnings": warnings,
                "anchors": (location or {}).get("anchors", []),
                "coverage": (location or {}).get("coverage"),
                "evidence": ((location or {}).get("counts") or {}).get("total", 0),
            })

        failed = sum(1 for item in results if not item["ok"])
        return {
            "ok": failed == 0,
            "ontology_id": target,
            "summary": {"total": len(results), "ok": len(results) - failed, "failed": failed},
            "requirements": {
                "loaded": req_guidance["loaded"],
                "total": req_guidance["total"],
                "limit": req_guidance["limit"],
                "truncated": req_guidance["truncated"],
                "notice": req_guidance["notice"],
            },
            "results": results,
        }

    @server.tool(description=(
        "TBox 建模指引 + 校验合一：ttl 为空时按 cqs 返回生成指令；"
        "传 ttl 时做 L1–L5 校验。"))
    def cq_to_schema(cqs: list[str], ttl: str = "", ontology_id: str = "") -> dict:
        try:
            resolve(ontology_id)
            engine = get_engine()
            if ttl.strip():
                return {"ok": True, "result": tbox.validate_tbox_draft(ttl, cqs=cqs)}
            return {"ok": True, "result": tbox.guide_tbox_draft(engine, cqs)}
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("schema_failed", str(exc))

    @server.tool(description=(
        "对当前 CQ 集执行回归（当前内存引擎，LLM-free）。want=json 返回结构化结果；"
        "want=junit / cq-test 返回对应文本。会写 runs/、回写 coverage_cache 与指标。"))
    def cq_regression(want: str = "json", actor: str = "", round_id: str = "",
                      ontology_id: str = "") -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        round_name, round_error = _round_name(round_id)
        if round_error:
            return round_error
        try:
            target, seed = resolve(ontology_id)
            data = cq_store.get_set(target, seed)
            run = cq_runner.run_suite(
                get_engine(), data.get("cases") or [], suite=str(data.get("suite") or ""),
            )
            run["actor_type"] = "agent"
            # #448：断言官的自报角色要落进 run；回归事件与指标都从这里取值。
            run["actor"] = actor_name
            # #446：run 与 regression_run 事件同值，按轮回读两处都命中。
            if round_name:
                run["round_id"] = round_name
            run_path = cq_store.save_run(target, run)
            cq_store.record_run_cache(target, run)
            # #197：回归落盘自动留痕
            training_service.auto_regression_event(
                target, run, f"runs/{run_path.name}")
            if run["total"] > 0:
                cq_store.record_metric(target, "cq_evaluated_real", {
                    "actor_type": "agent", "actor": actor_name,
                    "coverage_real": run["coverage_real"],
                    "trend_delta": None, "total": run["total"], "pass": run["pass"],
                }, round_id=round_name)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("run_failed", str(exc))
        if want == "junit":
            return {"ok": True, "ontology_id": target, "format": "junit",
                    "content": cq_store.export_junit(run)}
        if want == "cq-test":
            return {"ok": True, "ontology_id": target, "format": "cq-test",
                    "content": cq_store.export_cq_test(data)}
        if want != "json":
            return _error("bad_format", f"不支持的格式：{want}")
        return {"ok": True, "ontology_id": target, **run}

    @server.tool(description=(
        "读取 CQ 变更审计：时间倒序，支持 limit / offset / case_id 过滤。"))
    def cq_audit(limit: int = 50, offset: int = 0, case_id: str = "",
                 ontology_id: str = "") -> dict:
        try:
            target, _ = resolve(ontology_id)
            entries = cq_store.read_audit(
                target, limit=limit, offset=offset, case_id=case_id or None,
            )
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("audit_failed", str(exc))
        return {"ok": True, "ontology_id": target, "entries": entries}

    @server.tool(description=(
        "唯一决策入口（#195 / #212）：action=ask 提问 / feedback 反馈 / withdraw 自答撤问。"
        "反馈可带结构化结论（adopt / reject / defer）、依据来源（self / expert）与授权确认"
        "（authorized），不设状态参数，状态由事件流读时投影；ask 类别固定五类，"
        "选项≥2 且推荐项属于选项。"))
    def cq_decision(
        action: str,
        kind: str = "",
        question: str = "",
        options: list[str] | None = None,
        recommended: str = "",
        reason: str = "",
        background: str = "",
        context: str = "",
        case_id: str = "",
        decision_id: str = "",
        feedback_text: str = "",
        option: str = "",
        follow_up_with: str = "",
        conclusion: str = "",
        basis: str = "",
        authorized: bool | None = None,
        method: str = "",
        actor: str = "",
        round_id: str = "",
        ontology_id: str = "",
    ) -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        round_name, round_error = _round_name(round_id)
        if round_error:
            return round_error
        try:
            target, _ = resolve(ontology_id)
            if action == "ask":
                payload = {
                    "kind": kind, "question": question, "options": options or [],
                    "recommended": recommended, "reason": reason,
                    "background": background, "context": context,
                    "round_id": round_name,
                }
                if case_id:
                    payload["case_id"] = case_id
            elif action == "feedback":
                payload = {
                    "decision_id": decision_id,
                    "feedback_text": feedback_text,
                    "option": option,
                    "follow_up_with": follow_up_with,
                    "conclusion": conclusion,
                    "basis": basis,
                    "round_id": round_name,
                }
                if authorized is not None:
                    payload["authorized"] = authorized
            elif action == "withdraw":
                payload = {
                    "decision_id": decision_id, "method": method,
                    "round_id": round_name,
                }
            else:
                return _error("invalid_action", f"未知动作 {action!r}")
            result = training_service.decide(
                target, action, payload,
                actor_type="agent", actor=actor_name, source="agent_relay",
            )
        except training_service.TrainingError as exc:
            return _error(exc.code, str(exc))
        except ValueError as exc:
            return _error("invalid_event", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("decision_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}

    @server.tool(description=(
        "题干提及覆盖（#215）：哪些类/属性被至少一道 CQ 题干字面提到、哪些从未"
        "被提到；返回 elements / uncovered / unmatched_anchors。只读、不落盘，"
        "只统计字面提及，不代表解答依赖（公理级 provenance 不在本工具范围）。"))
    def cq_coverage(ontology_id: str = "") -> dict:
        try:
            target, seed = resolve(ontology_id)
            result = cq_mention_coverage.coverage(get_engine(), target, seed)
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("coverage_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}

    @server.tool(description=(
        "决策议程（#207）：从 CQ 集现场生成待决事项——未锚定题 / 质检问题 / "
        "回归失败 / 覆盖缺口 / 冗余，每条含业务话背景、问题、选项、推荐项与理由。"
        "只读、不落盘；前端只消费 cq_resume 合并后的 pending_decisions。"))
    def cq_agenda(limit: int = agenda.AGENDA_LIMIT, ontology_id: str = "") -> dict:
        try:
            target, seed = resolve(ontology_id)
            items = agenda.build_agenda(
                get_engine(), target, seed, limit=limit,
            )
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("agenda_failed", str(exc))
        return {"ok": True, "ontology_id": target, "count": len(items), "items": items}

    @server.tool(description=(
        "标记决策回写的机器行动完成（#238）：action_id + status=done/failed/cancelled；"
        "完成后该行动从 cq_resume.next_actions 消失，形成闭环④⑤。"))
    def cq_action_complete(action_id: str, status: str = "done", note: str = "",
                           actor: str = "", ontology_id: str = "") -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        try:
            target, _ = resolve(ontology_id)
            result = training_service.training_write(
                target, "action_completed",
                {"action_id": action_id, "status": status, "note": note},
                actor_type="agent", actor=actor_name,
            )
        except training_service.TrainingError as exc:
            return _error(exc.code, str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("action_complete_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}

    @server.tool(description=(
        "训练现场自举（#196）：状态摘要 / 上次回归 / 待决 / 待跟进 / 待跟进行动 / 熔断 / 迭代 / "
        "意图标记 + 决策议程 + context_gaps（G1–G7）+ next_suggested。depth=full 时附历史。"))
    def cq_resume(depth: str = "snapshot", since: str = "",
                  kinds: list[str] | None = None, limit: int = 200,
                  ontology_id: str = "") -> dict:
        try:
            target, seed = resolve(ontology_id)
            result = training_service.resume(
                get_engine(), target, seed,
                depth=depth, since=since, kinds=kinds, limit=limit,
            )
        except training_service.TrainingError as exc:
            return _error(exc.code, str(exc))
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("resume_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}

    @server.tool(description=(
        "训练时间线（#197）：聚合训练事件 + 变更审计 + 回归历史 + 迭代档案，"
        "支持 since / kinds / limit（默认 200，上限 1000）。只读、不落盘。"))
    def cq_timeline(since: str = "", kinds: list[str] | None = None,
                    limit: int = 200, round_id: str = "",
                    ontology_id: str = "") -> dict:
        try:
            target, _ = resolve(ontology_id)
            result = training_service.timeline(
                target, since=since, kinds=kinds, limit=limit, round_id=round_id,
            )
        except training_service.TrainingError as exc:
            return _error(exc.code, str(exc))
        except ValueError as exc:
            return _error("invalid_ontology", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("timeline_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}

    @server.tool(description=(
        "通用训练留痕（#197）：写观测 / 证据族事件；大体积 evidence 先落 "
        "evidence/<事件编号>.json，事件行只含引用。决策生命周期事件请走 cq_decision。"))
    def cq_training_write(event: str, content: dict | None = None,
                          evidence: dict | None = None,
                          actor: str = "", ontology_id: str = "") -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        try:
            target, _ = resolve(ontology_id)
            result = training_service.training_write(
                target, event, content, evidence,
                actor_type="agent", actor=actor_name,
            )
        except training_service.TrainingError as exc:
            return _error(exc.code, str(exc))
        except ValueError as exc:
            return _error("invalid_event", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("write_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}

    @server.tool(description=(
        "迭代档案写入（#199）：iterations/<id>.json 含业务话翻译 / 变更清单 / "
        "闸门快照 / TTL；同时记 iteration_started / gate_result / applied / accepted。"))
    def cq_iteration_write(
        business_translation: str,
        changes: list | None = None,
        gate_snapshot: dict | None = None,
        ttl: str = "",
        status: str = "applied",
        actor: str = "",
        round_id: str = "",
        ontology_id: str = "",
    ) -> dict:
        actor_name, actor_error = _actor_name(actor)
        if actor_error:
            return actor_error
        round_name, round_error = _round_name(round_id)
        if round_error:
            return round_error
        try:
            target, _ = resolve(ontology_id)
            result = training_service.iteration_write(
                target,
                business_translation=business_translation,
                changes=changes or [],
                gate_snapshot=gate_snapshot or {},
                ttl=ttl,
                status=status,
                round_id=round_name,
                actor_type="agent", actor=actor_name,
            )
        except training_service.TrainingError as exc:
            return _error(exc.code, str(exc))
        except ValueError as exc:
            return _error("invalid_event", str(exc))
        except Exception as exc:  # noqa: BLE001
            return _error("iteration_failed", str(exc))
        return {"ok": True, "ontology_id": target, **result}


__all__ = ["register_tools"]
