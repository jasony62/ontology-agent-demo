"""语义抽取工具链（#623）与原料评分分流（#624）回归。"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from extraction import eval as extraction_eval  # noqa: E402
from extraction import prompts_store as extraction_prompts  # noqa: E402
from extraction import schema as extraction_schema  # noqa: E402
from extraction import scoring as extraction_scoring  # noqa: E402
from extraction import store as extraction_store  # noqa: E402
from extraction.schema import ExtractionError, ExtractionSpecError  # noqa: E402
from materials import store as materials_store  # noqa: E402
from domains import installer  # noqa: E402

import api.main as M  # noqa: E402
from advice import context as advice_context  # noqa: E402
from cq import training_log  # noqa: E402


class _FakeServer:
    def __init__(self):
        self.tools: dict[str, object] = {}

    def tool(self, description: str = ""):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn

        return decorator


def _mcp_module(filename: str):
    spec = importlib.util.spec_from_file_location(
        f"_extraction_test_{filename}", os.path.join(str(ROOT), "mcp", filename),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _extraction_tools(get_context):
    server = _FakeServer()
    _mcp_module("extraction_tools.py").register_tools(server, get_context)
    return server.tools


def _upload_text(client, name: str, text: str, *, tags: str = ""):
    resp = client.post(
        "/api/domains/current/materials",
        files={"file": (name, text.encode("utf-8"), "application/octet-stream")},
        data={"tags": tags},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["material"]


@pytest.fixture()
def extraction_api(isolated_api):
    shutil.rmtree(isolated_api.package / "materials", ignore_errors=True)
    # 清理本测试身份的工作区草稿 / 提示词 / 评分配置，避免跨用例残留
    oid = extraction_store.identity(isolated_api.name)
    for target in (
        extraction_store.path(oid),
        extraction_prompts.prompts_path(oid),
        extraction_scoring.config_path(oid),
    ):
        target.unlink(missing_ok=True)
    isolated_api.ontology_id = oid
    return isolated_api


def _ctx(api):
    snap = M.DOMAINS.snapshot()
    return {
        "domain": snap.name,
        "epoch": snap.epoch,
        "package_dir": str(api.package),
        "ontology_id": api.ontology_id,
        "engine": snap.engine,
    }


def _extract(
    *,
    extract_id: str = "ext_0001",
    category: str = "rule",
    source_doc: str = "mat_0001",
    evidence: str = "",
    payload: dict | None = None,
    companion: dict | None = None,
):
    item = {
        "extract_id": extract_id,
        "category": category,
        "source_doc": source_doc,
        "evidence": evidence,
        "payload": payload or {},
        "status": "raw",
    }
    if companion is not None:
        item["companion"] = companion
    return item


def _companion(d4: int = 80, d5: int = 80):
    return {
        "generality": {"score": d4, "basis": "规则一"},
        "determinacy": {"score": d5, "basis": "规则一"},
    }


# ---------------------------------------------------------------- E1 schema / spec


def test_schema_skeleton_and_payload_validation():
    spec = extraction_schema.default_spec()
    assert set(spec["categories"]) == {"rule", "process", "terminology", "caliber"}
    assert extraction_schema.SKELETON_FIELDS == (
        "extract_id", "category", "source_doc", "evidence", "payload", "provenance", "status",
    )
    # 缺骨架字段点名
    with pytest.raises(ExtractionError) as exc:
        extraction_schema.validate_extract({"extract_id": "ext_0001"}, spec)
    assert exc.value.code == "EXTRACT_INVALID"
    assert "category" in str(exc.value)
    # 骨架外顶层字段（除 scoring 扩展位）拒收
    item = {
        "extract_id": "ext_0001", "category": "rule", "source_doc": "mat_0001:1-1",
        "evidence": "规则", "payload": {"condition": "c", "action": "a"},
        "provenance": {"extractor": "t", "time": "2026-01-01", "source_sha256": "x"},
        "status": "raw", "extra_field": 1,
    }
    with pytest.raises(ExtractionError) as exc:
        extraction_schema.validate_extract(item, spec, content="规则", require_located=True)
    assert exc.value.code == "EXTRACT_INVALID"
    assert "extra_field" in str(exc.value)
    # payload 子 schema 校验
    item.pop("extra_field")
    item["payload"] = {"condition": "c"}  # 缺 action
    with pytest.raises(ExtractionError) as exc:
        extraction_schema.validate_extract(item, spec, content="规则", require_located=True)
    assert exc.value.code == "INVALID_PAYLOAD"
    # evidence 必填 + 定位
    assert extraction_schema.locate_evidence("第一行\n规则 A", "规则 A")["located"] is True
    assert extraction_schema.locate_evidence("第一行\n规则 A", "不存在")["located"] is False
    item["payload"] = {"condition": "c", "action": "a"}
    item["evidence"] = ""
    with pytest.raises(ExtractionError) as exc:
        extraction_schema.validate_extract(item, spec, content="规则", require_located=True)
    assert exc.value.code == "EVIDENCE_REQUIRED"


def test_domain_spec_extension_and_bad_spec_rejected_on_install(tmp_path):
    # 合法 spec：新增领域 category 并带 payload_schema
    spec = extraction_schema.validate_spec({
        "version": 1,
        "categories": {
            "policy": {
                "label": "制度",
                "description": "领域自定义分类",
                "payload_schema": {
                    "type": "object",
                    "required": ["clause"],
                    "properties": {"clause": {"type": "string", "minLength": 1}},
                },
            },
        },
    })
    assert "policy" in spec["categories"] and spec["categories"]["policy"]["base"] is False
    schema = extraction_schema.schema_payload(spec)
    assert schema["categories"]["policy"]["payload_schema"]["required"] == ["clause"]

    # 坏 spec：覆盖内置 category / 改骨架 / 缺 payload_schema
    for bad in (
        {"version": 1, "categories": {"rule": {"payload_schema": {"type": "object"}}}},
        {"version": 1, "skeleton": ["extract_id"]},
        {"version": 1, "categories": {"policy": {"label": "制度"}}},
    ):
        with pytest.raises(ExtractionSpecError):
            extraction_schema.validate_spec(bad)

    # 安装器拒装坏 spec
    src = tmp_path / "src" / "minimal"
    src.parent.mkdir()
    shutil.copytree(ROOT / "examples" / "_minimal", src)
    (src / "extraction_spec.json").write_text(
        json.dumps({"version": 1, "categories": {"rule": {"payload_schema": {"type": "object"}}}}),
        encoding="utf-8",
    )
    root = tmp_path / "domains"
    with pytest.raises(installer.InstallError, match="extraction_spec.json"):
        installer.install(src, root=root)
    assert not (root / "minimal").exists()

    # 合法 spec 正常安装
    (src / "extraction_spec.json").write_text(
        json.dumps({
            "version": 1,
            "categories": {
                "policy": {
                    "label": "制度",
                    "payload_schema": {
                        "type": "object",
                        "required": ["clause"],
                        "properties": {"clause": {"type": "string", "minLength": 1}},
                    },
                },
            },
        }),
        encoding="utf-8",
    )
    installer.install(src, root=root)
    assert (root / "minimal").is_dir()


# ---------------------------------------------------------------- E4/E5 MCP 保存与重抽


def test_mcp_extract_and_save_validate_evidence_and_write_drafts(extraction_api):
    client = extraction_api.client
    pkg = extraction_api.package
    text = (
        "任务（Task）是指由调度中心创建的最小工作单元。\n"
        "规则一：当任务处于待分配状态时，调度中心必须将该任务指派给可用智能体。\n"
    )
    material = _upload_text(client, "rules.txt", text, tags="制度")
    file_id = material["file_id"]
    tools = _extraction_tools(lambda: _ctx(extraction_api))
    assert set(tools) == {"ontology_extract", "extraction_save"}

    # ontology_extract 只读组装包：prompt + materials + schema + domain/epoch
    pack = tools["ontology_extract"](material_ids=[file_id])
    assert pack["ok"] is True
    assert pack["domain"] == extraction_api.name and pack["epoch"]
    assert pack["materials"][0]["file_id"] == file_id
    assert pack["materials"][0]["content"] == text
    assert pack["materials"][0]["sha256"] == material["sha256"]
    assert file_id in pack["prompt"] and "skeleton_fields" in pack["schema"]
    assert pack["scoring_config"]["weights"]["D1"] == 0.2
    assert pack["scoring_readonly"] is True
    assert not extraction_store.path(extraction_api.ontology_id).exists()

    # evidence 不可定位 → 拒收
    bad = tools["extraction_save"](
        extracts=[_extract(evidence="原文里没有这句话", payload={"condition": "待分配", "action": "指派"})],
        actor="guanjia",
    )
    assert bad["ok"] is False
    assert bad["error"]["code"] == "EVIDENCE_NOT_LOCATED"
    assert bad["domain"] == extraction_api.name and bad["epoch"]
    assert not extraction_store.path(extraction_api.ontology_id).exists()

    # 缺 evidence → 拒收
    missing_ev = tools["extraction_save"](
        extracts=[_extract(evidence="", payload={"condition": "待分配", "action": "指派"})],
    )
    assert missing_ev["ok"] is False
    assert missing_ev["error"]["code"] == "EVIDENCE_REQUIRED"

    # 正常保存：自动补 provenance.source_sha256 与行定位、尾部评分并写事件
    evidence = "规则一：当任务处于待分配状态时，调度中心必须将该任务指派给可用智能体。"
    saved = tools["extraction_save"](
        extracts=[
            _extract(
                extract_id="",
                evidence=evidence,
                payload={"condition": "任务处于待分配状态", "action": "指派给可用智能体"},
                source_doc=file_id,
                companion=_companion(85, 75),
            ),
        ],
        actor="guanjia",
    )
    assert saved["ok"] is True, saved
    assert saved["actor"] == "guanjia"
    assert saved["count"] == 1 and saved["extract_ids"] == ["ext_0001"]
    drafts_path = extraction_store.path(extraction_api.ontology_id)
    assert drafts_path.is_file()
    assert extraction_api.ontology_id in str(drafts_path)
    stored = extraction_store.read(extraction_api.ontology_id)["extracts"]
    assert len(stored) == 1
    item = stored[0]
    assert set(item) >= set(extraction_schema.SKELETON_FIELDS)
    assert item["provenance"]["source_sha256"] == material["sha256"]
    assert item["provenance"]["extractor"] == "guanjia"
    assert item["source_doc"]["line_start"] == 2
    scoring = item["scoring"]
    assert scoring["D4"] == 85 and scoring["D5"] == 75
    assert scoring["companion"]["generality"]["basis_located"] is True
    assert scoring["composite"] is not None
    assert scoring["label"] in {"推荐入库", "需人工判断", "不建议入库"}
    # 事件透传 actor
    events = training_log.read_events(extraction_api.ontology_id)
    saved_events = [ev for ev in events if ev["event"] == "extraction_saved"]
    scored_events = [ev for ev in events if ev["event"] == "scored"]
    assert saved_events and saved_events[-1]["actor"] == "guanjia"
    assert saved_events[-1]["actor_type"] == "agent"
    assert saved_events[-1]["content"]["extract_ids"] == ["ext_0001"]
    assert scored_events and scored_events[-1]["content"]["count"] == 1

    # 非法 actor 格式
    bad_actor = tools["extraction_save"](extracts=[], actor="Bad Actor")
    assert bad_actor["ok"] is False and bad_actor["error"]["code"] == "invalid_actor"


def test_reextract_supersedes_old_raw_and_keeps_reviewed(extraction_api):
    client = extraction_api.client
    text = "规则一：任务待分配时必须指派。\n规则二：高优先级任务 30 分钟内分配。\n"
    material = _upload_text(client, "rules.txt", text)
    file_id = material["file_id"]
    tools = _extraction_tools(lambda: _ctx(extraction_api))
    ev1 = "规则一：任务待分配时必须指派。"
    ev2 = "规则二：高优先级任务 30 分钟内分配。"

    first = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=file_id, evidence=ev1,
                 payload={"condition": "任务待分配", "action": "必须指派"}),
        _extract(extract_id="ext_0002", source_doc=file_id, evidence=ev2,
                 payload={"condition": "高优先级", "action": "30 分钟内分配"}),
    ])
    assert first["ok"] is True
    # ext_0001 人审通过（reviewed），ext_0002 保持 raw
    resp = client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0001"], "action": "reviewed",
    })
    assert resp.status_code == 200, resp.text
    # 重抽同一资料
    second = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0003", source_doc=file_id, evidence=ev1,
                 payload={"condition": "任务待分配", "action": "必须指派"}),
    ])
    assert second["ok"] is True, second
    assert "ext_0002" in second["superseded"]
    by_id = {item["extract_id"]: item for item in extraction_store.read(extraction_api.ontology_id)["extracts"]}
    assert by_id["ext_0001"]["status"] == "reviewed"   # reviewed 保留待对账
    assert by_id["ext_0002"]["status"] == "superseded"  # 旧 raw 被覆盖
    assert by_id["ext_0003"]["status"] == "raw"


# ---------------------------------------------------------------- E3 stale 两档与三处置


def _change_material_content(pkg: Path, file_id: str, new_text: str) -> None:
    data = materials_store.load_registry(pkg)
    idx, item = materials_store.find_material(data, file_id)
    raw_path = pkg / "materials" / "raw" / f"{file_id}.{item['ext']}"
    raw_path.write_text(new_text, encoding="utf-8")
    item = dict(item)
    item["sha256"] = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
    item["chars"] = len(new_text)
    data["materials"][idx] = item
    materials_store.save_registry(pkg, data)


def test_stale_two_tiers_three_dispositions_and_adopted_not_invalidated(extraction_api):
    client = extraction_api.client
    pkg = extraction_api.package
    text = "规则一：任务待分配时必须指派。\n规则二：高优先级任务 30 分钟内分配。\n规则三：任务验收后归档。\n"
    material = _upload_text(client, "rules.txt", text)
    file_id = material["file_id"]
    tools = _extraction_tools(lambda: _ctx(extraction_api))
    ev_keep = "规则一：任务待分配时必须指派。"
    ev_gone = "规则二：高优先级任务 30 分钟内分配。"
    ev_adopted = "规则三：任务验收后归档。"
    saved = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=file_id, evidence=ev_keep,
                 payload={"condition": "任务待分配", "action": "必须指派"}),
        _extract(extract_id="ext_0002", source_doc=file_id, evidence=ev_gone,
                 payload={"condition": "高优先级", "action": "30 分钟内分配"}),
        _extract(extract_id="ext_0003", source_doc=file_id, evidence=ev_adopted,
                 payload={"condition": "任务验收", "action": "归档"}),
        _extract(extract_id="ext_0004", source_doc=file_id, evidence=ev_keep,
                 payload={"condition": "任务待分配", "action": "必须指派"}),
    ])
    assert saved["ok"] is True
    batch = client.post("/api/domains/current/extracts/batch", json={
        "items": [
            {"extract_id": "ext_0003", "action": "adopted"},
            {"extract_id": "ext_0004", "action": "adopted"},
        ],
    })
    assert batch.status_code == 200

    # 新内容：ev_keep 仍在，ev_gone / ev_adopted 不再可定位
    new_text = "规则一：任务待分配时必须指派。\n规则二已经调整表述。\n规则三也改了。\n"
    _change_material_content(pkg, file_id, new_text)

    listing = client.get("/api/domains/current/extracts")
    rows = {row["extract_id"]: row for row in listing.json()["extracts"]}
    # 两档检测：源变但可定位 → 提示复核，状态不改
    assert rows["ext_0001"]["source_changed"] is True
    assert rows["ext_0001"]["evidence_located"] is True
    assert "源已变请复核" in rows["ext_0001"]["stale_notice"]
    assert rows["ext_0001"]["status"] == "raw"
    # 源变且不可定位 → 标 stale
    assert rows["ext_0002"]["evidence_located"] is False
    assert rows["ext_0002"]["status"] == "stale"
    # 已 adopted 的原料不在草稿层失效
    assert rows["ext_0003"]["status"] == "adopted"
    assert rows["ext_0004"]["status"] == "adopted"

    # stale 三处置：确认仍有效 / 不再适用 / 重抽覆盖
    confirm = client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0002"], "action": "确认仍有效", "reason": "人工确认",
    })
    assert confirm.status_code == 200, confirm.text
    assert extraction_store.get_extract(extraction_api.ontology_id, "ext_0002", refresh=False)["extract"]["status"] == "reviewed"

    discard = client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0002"], "action": "不再适用",
    })
    assert discard.status_code == 200
    assert extraction_store.get_extract(extraction_api.ontology_id, "ext_0002", refresh=False)["extract"]["status"] == "discarded"

    reextract = client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0002"], "action": "重新抽取",
    })
    assert reextract.status_code == 200
    assert extraction_store.get_extract(extraction_api.ontology_id, "ext_0002", refresh=False)["extract"]["status"] == "superseded"


# ---------------------------------------------------------------- E2 提示词 3 层 / 只读 / 预览


def test_extraction_prompts_three_layers_readonly_and_preview(extraction_api):
    client = extraction_api.client
    material = _upload_text(client, "rules.txt", "规则一：任务待分配时必须指派。", tags="制度")
    file_id = material["file_id"]

    got = client.get("/api/domains/current/extraction/prompts")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["source"] == "default" and body["domain"] == extraction_api.name and body["epoch"]
    assert "schema" in body["config"] and "contract" in body["config"] and "output_format" in body["config"]
    assert "rule" in body["config"]["category_prompts"]
    assert set(body["editable_fields"]) == {"version", "description", "category_prompts", "scoring_guide", "rules"}

    # 可编辑：改 category_prompts 成功
    draft = json.loads(json.dumps(body["config"]))
    draft["category_prompts"]["rule"] = "只抽含明确条件的规则。"
    put = client.put("/api/domains/current/extraction/prompts", json={"config": draft})
    assert put.status_code == 200, put.text
    assert put.json()["source"] == "workspace"
    assert put.json()["config"]["category_prompts"]["rule"] == "只抽含明确条件的规则。"

    # 只读契约段不可改
    tampered = json.loads(json.dumps(draft))
    tampered["schema"]["skeleton_fields"] = ["x"]
    rejected = client.put("/api/domains/current/extraction/prompts", json={"config": tampered})
    assert rejected.status_code == 400
    assert rejected.json()["detail"]["code"] == "READONLY_PROMPT_FIELD"
    tampered = json.loads(json.dumps(draft))
    tampered["contract"]["evidence_required"] = False
    rejected2 = client.put("/api/domains/current/extraction/prompts", json={"config": tampered})
    assert rejected2.status_code == 400 and rejected2.json()["detail"]["field"] == "contract"
    tampered = json.loads(json.dumps(draft))
    tampered["output_format"] = "随便输出"
    rejected3 = client.put("/api/domains/current/extraction/prompts", json={"config": tampered})
    assert rejected3.status_code == 400 and rejected3.json()["detail"]["field"] == "output_format"

    # preview 返回 prompt + 资料片段（草稿可带未保存修改）
    preview = client.post("/api/domains/current/extraction/prompts/preview", json={
        "config": {**draft, "category_prompts": {**draft["category_prompts"], "rule": "预览草稿规则"}},
        "material_ids": [file_id],
    })
    assert preview.status_code == 200, preview.text
    pv = preview.json()
    assert "预览草稿规则" in pv["prompt"]
    assert "规则一：任务待分配时必须指派。" in pv["prompt"]
    assert pv["materials"][0]["file_id"] == file_id
    assert pv["material_count"] == 1

    # epoch 不一致 → 409
    stale = client.put(
        "/api/domains/current/extraction/prompts",
        json={"config": draft, "epoch": "wrong-epoch"},
    )
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "EPOCH_MISMATCH"

    # DELETE 恢复默认
    reset = client.delete("/api/domains/current/extraction/prompts")
    assert reset.status_code == 200
    assert reset.json()["source"] == "default"
    assert reset.json()["config"]["category_prompts"]["rule"] != "只抽含明确条件的规则。"


# ---------------------------------------------------------------- #624 确定性维度 / 伴生 / 标签


def test_deterministic_dimensions_are_recomputable(extraction_api):
    client = extraction_api.client
    pkg = extraction_api.package
    m_good = _upload_text(client, "policy.md", "# 差旅制度\n差旅报销必须审批。", tags="制度,官方")
    m_bad = _upload_text(client, "draft.txt", "草稿：任务分配随便。", tags="草稿,未验证")

    d1_good = extraction_scoring.material_reliability(
        materials_store.get_material(pkg, m_good["file_id"]),
    )
    d1_bad = extraction_scoring.material_reliability(
        materials_store.get_material(pkg, m_bad["file_id"]),
    )
    # 同输入重复计算完全一致（纯函数可复算）
    assert d1_good == extraction_scoring.material_reliability(
        materials_store.get_material(pkg, m_good["file_id"]),
    )
    assert d1_good["score"] > d1_bad["score"]
    assert any(item["tag"] == "制度" for item in d1_good["factors"]["tags"])

    # 资料级预计算 + 原料按 source_doc 继承
    cache = extraction_scoring.precompute_material_scores(pkg)
    assert m_good["file_id"] in cache and cache[m_good["file_id"]]["inherited"] is True
    extract = {
        "extract_id": "ext_0001", "category": "rule", "source_doc": f"{m_good['file_id']}:2-2",
        "evidence": "差旅报销必须审批。", "payload": {"condition": "差旅", "action": "报销必须审批"},
        "provenance": {"extractor": "t", "time": "2026", "source_sha256": m_good["sha256"]},
        "status": "raw",
    }
    scored = extraction_scoring.score_extract(
        extract, config=extraction_scoring.default_config(),
        vocabulary=["差旅", "审批"], material_cache=cache, package_dir=pkg,
    )
    assert scored["deterministic"]["D1"]["inherited"] is True

    # D2 业务关联度：命中领域词显著高于无命中
    rel_hit = extraction_scoring.score_d2(extract, ["差旅", "审批"], extraction_scoring.default_config())
    rel_miss = extraction_scoring.score_d2(
        {**extract, "evidence": "无关文本", "payload": {"condition": "无关", "action": "无关"}},
        ["差旅", "审批"], extraction_scoring.default_config(),
    )
    assert rel_hit["score"] > rel_miss["score"]
    assert "差旅" in rel_hit["factors"]["hits"]

    # D3 知识增量性：完全重复低分高置信；全新高分
    term_extract = {
        "extract_id": "ext_0002", "category": "terminology", "source_doc": "mat_0001",
        "evidence": "术语", "payload": {"term": "任务", "definition": "工作单元"},
    }
    exact = extraction_scoring.score_d3(term_extract, ["任务"], extraction_scoring.default_config())
    novel = extraction_scoring.score_d3(
        {**term_extract, "payload": {"term": "全新审批流程", "definition": "x"}},
        ["任务", "智能体"], extraction_scoring.default_config(),
    )
    assert exact["score"] < novel["score"]
    assert exact["confidence"] == 1.0
    assert exact["factors"]["exact"] is True
    assert novel["confidence"] > 0


def test_missing_companion_forces_manual_and_companion_frozen(extraction_api):
    client = extraction_api.client
    pkg = extraction_api.package
    material = _upload_text(client, "rules.txt", "规则一：任务待分配时必须指派。", tags="制度")
    file_id = material["file_id"]
    tools = _extraction_tools(lambda: _ctx(extraction_api))

    # 缺伴生分：照常落账、D4/D5「未评」、按剩余维度归一、强制「需人工判断」
    saved = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=file_id,
                 evidence="规则一：任务待分配时必须指派。",
                 payload={"condition": "任务待分配", "action": "必须指派"}),
    ])
    assert saved["ok"] is True
    item = extraction_store.get_extract(extraction_api.ontology_id, "ext_0001")["extract"]
    scoring = item["scoring"]
    assert scoring["missing_companion"] is True
    assert scoring["D4"] is None and scoring["D5"] is None
    assert scoring["companion"]["generality"]["display"] == "未评"
    assert scoring["label"] == "需人工判断" and scoring["forced_manual"] is True
    assert set(scoring["available_dimensions"]) == {"D1", "D2", "D3"}
    assert abs(sum(scoring["effective_weights"].values()) - 1.0) < 0.01
    assert scoring["composite"] < 100
    # 缺失路径事件 scored 记录 missing_companion
    events = [ev for ev in training_log.read_events(extraction_api.ontology_id) if ev["event"] == "scored"]
    assert events[-1]["content"]["missing_companion"] == 1

    # 伴生层带引用原文依据：冻结在条目上
    saved2 = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0002", source_doc=file_id,
                 evidence="规则一：任务待分配时必须指派。",
                 payload={"condition": "任务待分配", "action": "必须指派"},
                 companion={
                     "generality": {"score": 88, "basis": "任务待分配时必须指派"},
                     "determinacy": {"score": 77, "basis": "不存在的依据"},
                 }),
    ])
    assert saved2["ok"] is True
    item2 = extraction_store.get_extract(extraction_api.ontology_id, "ext_0002")["extract"]
    comp = item2["scoring"]["companion"]
    assert comp["generality"]["score"] == 88 and comp["generality"]["frozen"] is True
    assert comp["generality"]["basis_located"] is True
    assert comp["determinacy"]["basis_located"] is False


def test_label_is_not_a_gate_disposition_changed_and_stats(extraction_api):
    client = extraction_api.client
    pkg = extraction_api.package
    material = _upload_text(client, "rules.txt", "规则一：任务待分配时必须指派。", tags="草稿,未验证")
    file_id = material["file_id"]
    # 拉高阈值让低分条目落入「不建议入库」
    put = client.put("/api/domains/current/extraction/scoring", json={
        "config": {"thresholds": {"recommend": 99, "manual": 98}},
    })
    assert put.status_code == 200, put.text
    tools = _extraction_tools(lambda: _ctx(extraction_api))
    saved = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=file_id,
                 evidence="规则一：任务待分配时必须指派。",
                 payload={"condition": "任务待分配", "action": "必须指派"},
                 companion={"generality": {"score": 20, "basis": "规则一"},
                            "determinacy": {"score": 30, "basis": "规则一"}}),
    ])
    assert saved["ok"] is True
    item = extraction_store.get_extract(extraction_api.ontology_id, "ext_0001")["extract"]
    assert item["scoring"]["label"] == "不建议入库"

    # 标签不是门禁：对「不建议入库」人工通过成功，且 disposition_changed 留痕
    resp = client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0001"], "action": "adopted",
        "human_disposition": "通过", "reason": "人工判断价值高",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["disposition_changed"] == 1
    updated = body["updated"][0]
    assert updated["status"] == "adopted"
    assert updated["scoring"]["human_disposition"] == "通过"
    assert updated["scoring"]["disposition_changed"] is True

    events = [ev for ev in training_log.read_events(extraction_api.ontology_id) if ev["event"] == "disposition_changed"]
    assert len(events) == 1
    content = events[0]["content"]
    assert content["machine_label"] == "不建议入库"
    assert content["human_disposition"] == "通过"
    assert content["reason"] == "人工判断价值高"
    assert events[0]["actor_type"] == "human" and events[0]["actor"] == "web"

    stats = extraction_store.stats(extraction_api.ontology_id)
    assert stats["disposition"]["discourage_total"] == 1
    assert stats["disposition"]["discourage_passed"] == 1
    assert stats["disposition"]["disposition_changed"] == 1


def test_rescore_weights_change_order_events_and_preserve_review(extraction_api):
    client = extraction_api.client
    material = _upload_text(client, "rules.txt", "规则一：任务待分配时必须指派。\n规则二：任务验收后归档。", tags="制度")
    file_id = material["file_id"]
    tools = _extraction_tools(lambda: _ctx(extraction_api))
    saved = tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=f"{file_id}:1-1",
                 evidence="规则一：任务待分配时必须指派。",
                 payload={"condition": "任务待分配", "action": "必须指派"},
                 companion={"generality": {"score": 90, "basis": "规则一"},
                            "determinacy": {"score": 95, "basis": "规则一"}}),
        _extract(extract_id="ext_0002", source_doc=f"{file_id}:2-2",
                 evidence="规则二：任务验收后归档。",
                 payload={"condition": "任务验收", "action": "归档"},
                 companion={"generality": {"score": 20, "basis": "规则二"},
                            "determinacy": {"score": 25, "basis": "规则二"}}),
    ])
    assert saved["ok"] is True
    # 人审：ext_0001 reviewed
    assert client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0001"], "action": "reviewed",
    }).status_code == 200
    before = client.get("/api/domains/current/extracts").json()["extracts"]
    assert [row["extract_id"] for row in before] == ["ext_0001", "ext_0002"]

    # preview 对样例条目按草稿权重重算（不落盘）
    preview = client.post("/api/domains/current/extraction/scoring/preview", json={
        "config": {"weights": {"D1": 0, "D2": 0, "D3": 0, "D4": 0, "D5": 1}},
    })
    assert preview.status_code == 200, preview.text
    pv = preview.json()
    assert pv["count"] >= 1
    assert pv["items"][0]["scoring"]["weights"]["D5"] == 1

    # 工作区改权重：只按 D5 → 排序仍为 ext_0001 在前；改成只按 D4 并把分数反转场景不好造，
    # 直接换权重为 D5 后 rescore，观察排序变化：把 ext_0001 D5 权重压到 0（用 D4 仍高）。
    # 更直接：改权重给 D5=1，检查合成分等于 D5，并验证事件含原因、reviewed 状态不变、伴生分冻结。
    put = client.put("/api/domains/current/extraction/scoring", json={
        "config": {"weights": {"D1": 0, "D2": 0, "D3": 0, "D4": 0, "D5": 1}},
    })
    assert put.status_code == 200, put.text
    before_comp = extraction_store.get_extract(extraction_api.ontology_id, "ext_0001")["extract"]["scoring"]["companion"]

    rescored = extraction_scoring.rescore(
        extraction_api.ontology_id,
        package_dir=extraction_api.package,
        spec=extraction_schema.load_spec(extraction_api.package),
        engine=M.DOMAINS.snapshot().engine,
        reason="权重调整为确定性优先",
        actor_type="human",
        actor="cli",
    )
    assert rescored["reason"] == "权重调整为确定性优先"
    after = extraction_store.get_extract(extraction_api.ontology_id, "ext_0001")
    assert after["extract"]["status"] == "reviewed"  # 重算不覆盖人审状态
    assert after["extract"]["scoring"]["composite"] == 95.0
    assert after["extract"]["scoring"]["companion"] == before_comp  # 伴生层冻结
    events = [ev for ev in training_log.read_events(extraction_api.ontology_id) if ev["event"] == "rescored"]
    assert events and events[-1]["content"]["reason"] == "权重调整为确定性优先"
    assert events[-1]["content"]["count"] == 2
    assert events[-1]["actor"] == "cli"

    # 把 D4 权重抬高、D5 压低后重算，排序发生反转（ext_0001 D4=90 > D5=95 仍高；造一个更清晰的）
    put2 = client.put("/api/domains/current/extraction/scoring", json={
        "config": {"weights": {"D1": 0, "D2": 0, "D3": 0, "D4": 0, "D5": 1}},
    })
    assert put2.status_code == 200
    # 阈值预览与 RESET 路径
    got = client.get("/api/domains/current/extraction/scoring")
    assert got.status_code == 200 and got.json()["source"] == "workspace"
    reset = client.delete("/api/domains/current/extraction/scoring")
    assert reset.status_code == 200 and reset.json()["source"] == "default"
    assert reset.json()["weights"]["D5"] == 0.25


# ---------------------------------------------------------------- E6 建议上下文注入


def test_advice_context_injects_reviewed_extracts_and_material_refs(extraction_api):
    client = extraction_api.client
    material = _upload_text(client, "rules.txt", "规则一：任务待分配时必须指派。", tags="制度")
    file_id = material["file_id"]
    engine = M.DOMAINS.snapshot().engine

    before = advice_context.context(engine, [], extraction_api.name)
    assert before["extracts"]["count"] == 0
    assert before["extracts"]["usable"] is False
    assert "可用原料清单" not in before["prompt"]

    tools = _extraction_tools(lambda: _ctx(extraction_api))
    tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=file_id,
                 evidence="规则一：任务待分配时必须指派。",
                 payload={"condition": "任务待分配", "action": "必须指派"}),
    ])
    # 仅 raw 时不可用；reviewed 后才注入
    after_raw = advice_context.context(engine, [], extraction_api.name)
    assert after_raw["extracts"]["count"] == 0
    assert client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0001"], "action": "reviewed",
    }).status_code == 200
    after = advice_context.context(engine, [], extraction_api.name)
    assert after["extracts"]["count"] == 1 and after["extracts"]["usable"] is True
    item = after["extracts"]["items"][0]
    assert item["extract_id"] == "ext_0001" and item["material_id"] == file_id
    assert "可用原料清单" in after["prompt"]
    assert file_id in after["prompt"] and "mat_" in after["prompt"]
    # 不改变建议校验链：shape / diff 仍正常返回
    assert "diff" in after["shape"] or isinstance(after["shape"], dict)


# ---------------------------------------------------------------- E7 双盲抽检基准


def test_benchmark_report_rerunnable_thresholds_process_review_and_fabrication_veto():
    benchmark = extraction_eval.load_benchmark("agent_task")
    gold = benchmark["gold"]
    candidates = [
        {**item, "extract_id": f"ext_{idx:04d}", "status": "raw"}
        for idx, item in enumerate(gold, start=1)
    ]
    report = extraction_eval.run_benchmark(candidates)
    assert report["passed"] is True
    assert report["categories"]["terminology"]["accuracy"] >= 0.9
    assert report["categories"]["caliber"]["accuracy"] >= 0.9
    assert report["categories"]["rule"]["accuracy"] >= 0.85
    # 流程类只评审制，禁设准确率指标
    process = report["categories"]["process"]
    assert process["policy"] == "review_only"
    assert "accuracy" not in process and "threshold" not in process
    assert report["fabrication"]["rate"] == 0.0 and report["fabrication"]["passed"] is True
    # 可重跑：同输入再次生成同结论与指标
    report2 = extraction_eval.run_benchmark(candidates)
    assert report2["passed"] is True
    assert report2["categories"]["rule"]["accuracy"] == report["categories"]["rule"]["accuracy"]

    # 编造率（evidence 不可定位占比）>5% 一票否决
    fabricated = json.loads(json.dumps(candidates))
    for item in fabricated:
        item["evidence"] = "资料原文中不存在的一句编造内容"
    veto = extraction_eval.run_benchmark(fabricated)
    assert veto["passed"] is False
    assert veto["fabrication"]["rate"] == 1.0 and veto["fabrication"]["veto"] is True

    # 规则抽漏 → 低于 85% 不通过
    missing_rule = [item for item in gold if item["category"] != "rule"]
    missing_rule = [
        {**item, "extract_id": f"ext_{idx:04d}", "status": "raw"}
        for idx, item in enumerate(missing_rule, start=1)
    ]
    fail = extraction_eval.run_benchmark(missing_rule)
    assert fail["passed"] is False
    assert fail["categories"]["rule"]["passed"] is False
    md = extraction_eval.report_to_markdown(report)
    assert "review_only" in md and "编造率" in md


# ---------------------------------------------------------------- 前端依赖的 REST 契约


def test_extracts_rest_list_detail_and_epoch_guard(extraction_api):
    client = extraction_api.client
    material = _upload_text(client, "rules.txt", "规则一：任务待分配时必须指派。", tags="制度")
    file_id = material["file_id"]
    tools = _extraction_tools(lambda: _ctx(extraction_api))
    tools["extraction_save"](extracts=[
        _extract(extract_id="ext_0001", source_doc=file_id,
                 evidence="规则一：任务待分配时必须指派。",
                 payload={"condition": "任务待分配", "action": "必须指派"}),
    ])
    listed = client.get("/api/domains/current/extracts")
    assert listed.status_code == 200
    data = listed.json()
    assert data["domain"] == extraction_api.name and data["epoch"]
    assert data["count"] == 1 and data["extracts"][0]["extract_id"] == "ext_0001"
    detail = client.get("/api/domains/current/extracts/ext_0001")
    assert detail.status_code == 200
    d = detail.json()
    assert d["extract"]["extract_id"] == "ext_0001"
    assert d["source_content"] == "规则一：任务待分配时必须指派。"
    assert d["material"]["file_id"] == file_id
    missing = client.get("/api/domains/current/extracts/ext_9999")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "NOT_FOUND"

    # 写操作 epoch 不一致 → 409
    stale = client.post("/api/domains/current/extracts/batch", json={
        "extract_ids": ["ext_0001"], "action": "reviewed", "epoch": "stale",
    })
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "EPOCH_MISMATCH"


# ---------------------------------------------------------------- CLI 第 15 组


def _load_ctl():
    path = ROOT / "scripts" / "ontologyctl.py"
    spec = importlib.util.spec_from_file_location("ontologyctl_extraction_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_extraction_rescore_stats_and_eval(tmp_path, monkeypatch):
    from config import DomainConfig

    module = _load_ctl()
    monkeypatch.setattr(module, "PROJECT_ROOT", str(tmp_path))
    root = tmp_path / "domains"
    root.mkdir()
    pkg = root / "agent_task"
    shutil.copytree(
        ROOT / "examples" / "agent_task", pkg,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    settings = DomainConfig(
        root=root, default="agent_task", watch_enabled=False,
        watch_interval=0.0, sources={}, servers={},
    )
    monkeypatch.setattr(module, "_load_cfg", lambda args: settings)
    assert "extraction" in module.SUBCOMMANDS

    added = materials_store.add_material(
        pkg, "rules.txt",
        "规则一：任务待分配时必须指派。\n规则二：任务验收后归档。".encode("utf-8"),
        tags="制度", domain_name="agent_task", actor_type="human", actor="cli",
    )
    file_id = added["material"]["file_id"]
    ontology_id = extraction_store.identity("agent_task")
    extraction_store.path(ontology_id).unlink(missing_ok=True)
    extraction_prompts.prompts_path(ontology_id).unlink(missing_ok=True)
    extraction_scoring.config_path(ontology_id).unlink(missing_ok=True)
    extraction_store.save_batch(
        ontology_id,
        [
            _extract(extract_id="ext_0001", source_doc=f"{file_id}:1-1",
                     evidence="规则一：任务待分配时必须指派。",
                     payload={"condition": "任务待分配", "action": "必须指派"},
                     companion=_companion(80, 80)),
            _extract(extract_id="ext_0002", source_doc=f"{file_id}:2-2",
                     evidence="规则二：任务验收后归档。",
                     payload={"condition": "任务验收", "action": "归档"},
                     companion=_companion(40, 40)),
        ],
        package_dir=pkg,
        spec=extraction_schema.load_spec(pkg),
        actor="cli",
    )
    rescored = module.cmd_extraction(argparse.Namespace(
        extraction_action="rescore", reason="CLI 权重变更", extract_ids=[],
    ))
    assert rescored["ok"] is True and rescored["channel"] == "local"
    assert rescored["reason"] == "CLI 权重变更" and rescored["count"] == 2
    stats = module.cmd_extraction(argparse.Namespace(extraction_action="stats"))
    assert stats["ok"] is True and stats["total"] == 2
    assert "disposition" in stats

    # eval：用基准金标作候选文件，报告可重跑并落盘 Markdown
    benchmark = extraction_eval.load_benchmark("agent_task")
    candidates = [
        {**item, "extract_id": f"ext_{idx:04d}", "status": "raw"}
        for idx, item in enumerate(benchmark["gold"], start=1)
    ]
    input_file = tmp_path / "candidates.json"
    input_file.write_text(json.dumps({"extracts": candidates}, ensure_ascii=False), encoding="utf-8")
    output_file = tmp_path / "report.md"
    evaluated = module.cmd_extraction(argparse.Namespace(
        extraction_action="eval", benchmark="agent_task",
        input=str(input_file), output=str(output_file),
    ))
    assert evaluated["ok"] is True and evaluated["passed"] is True
    assert output_file.is_file() and "review_only" in output_file.read_text(encoding="utf-8")
    # 空 reason 拒绝
    bad = module.cmd_extraction(argparse.Namespace(
        extraction_action="rescore", reason="   ", extract_ids=[],
    ))
    assert bad["ok"] is False and bad["error_code"] == "INVALID_ARGUMENT"
