"""本体保存审计（#492）：每次本体 save 的结构化留痕。

与 CQ 审计一样按工作区追加 JSONL；存的是**摘要**，不是全文快照：

    {ts, action:"save", domain, ontology_id, path, mode,
     actor_type, actor, actor_self_reported:true,
     reason, proposal_id, outcome:"ok"|"blocked",
     before_hash, after_hash, before_summary, after_summary, detail}

before/after 用内容 sha256；mode=overwrite 时 before_hash 必填。写入失败 / 被闸门
或校验拦截也落一条 `outcome=blocked`，让「改了但没改成」与「根本没改」可分。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from api import workspaces

AUDIT_FILE = "ontology.audit.jsonl"


def now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def audit_path(ontology_id: str) -> Path:
    return workspaces.workspace_dir(ontology_id) / AUDIT_FILE


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _normalized_bytes(raw: bytes) -> bytes:
    # 换行不参与内容身份：Windows 落盘 / 手工编辑可能引入 CRLF。
    # 必须先 \r\n 再 \r，否则 \r\n 会被拆成两个 \n。
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def sha256_text(text: str) -> str:
    return sha256_bytes(_normalized_bytes(str(text).encode("utf-8")))


def sha256_file(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return sha256_bytes(_normalized_bytes(Path(path).read_bytes()))
    except OSError:
        return ""


def model_summary(model: dict | None) -> dict:
    """编辑模型的条目计数；只做摘要，不存全文。"""
    if not isinstance(model, dict):
        return {}
    return {
        key: len(value)
        for key, value in model.items()
        if isinstance(value, list)
    }


def record(
    ontology_id: str,
    *,
    domain: str,
    target: str,
    mode: str,
    actor_type: str = "human",
    actor: str = "web",
    reason: str = "",
    proposal_id: str = "",
    outcome: str,
    before_hash: str = "",
    after_hash: str = "",
    before_summary: dict | None = None,
    after_summary: dict | None = None,
    detail: str = "",
) -> dict:
    entry = {
        "ts": now(),
        "action": "save",
        "domain": str(domain or ""),
        "ontology_id": str(ontology_id or ""),
        "path": str(target or ""),
        "mode": str(mode or ""),
        "actor_type": str(actor_type or "human"),
        "actor": str(actor or "web"),
        # 门面口径：身份可追溯、操作者自报，不做凭据校验。
        "actor_self_reported": True,
        "reason": str(reason or ""),
        "proposal_id": str(proposal_id or ""),
        "outcome": str(outcome or ""),
        "before_hash": str(before_hash or ""),
        "after_hash": str(after_hash or ""),
        "before_summary": before_summary or {},
        "after_summary": after_summary or {},
        "detail": str(detail or ""),
    }
    path = audit_path(ontology_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        # #502：追加后立刻落盘。进程崩溃 / 断电时不能留下只有半行的审计，
        # 也不能出现「本体已改、审计还在页缓存里」的窗口。
        handle.flush()
        os.fsync(handle.fileno())
    return entry


def read(
    ontology_id: str,
    *,
    limit: int = 50,
    domain: str = "",
    target: str = "",
    proposal_id: str = "",
) -> list[dict]:
    """按时间倒序读取；支持按领域 / 路径 / 建议编号过滤。"""
    path = audit_path(ontology_id)
    if not path.is_file():
        return []
    entries: list[dict] = []
    try:
        # #502：按字节读再宽松解码。进程崩溃可能截断最后一行，甚至截断
        # 多字节 UTF-8 字符；一条坏行不能让整个审计端点 500。
        raw = path.read_bytes()
    except OSError:
        return []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        if domain and str(item.get("domain") or "") != str(domain):
            continue
        if target and str(item.get("path") or "") != str(target):
            continue
        if proposal_id and str(item.get("proposal_id") or "") != str(proposal_id):
            continue
        entries.append(item)
    entries.reverse()
    return entries[:max(0, limit)]


__all__ = [
    "AUDIT_FILE",
    "audit_path",
    "model_summary",
    "read",
    "record",
    "sha256_file",
    "sha256_text",
]
