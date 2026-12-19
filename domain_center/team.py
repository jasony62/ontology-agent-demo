"""建域项目团队模板与 DeliveryTeam / RoleAssignment（#691）。

P0 只读轻量；P1 受控变更：
    - GET  /api/domain-projects/{id}/team      当前团队视图（can_edit 固定 false）
    - PATCH /team                               首个 RoleRun 前改当前 team（ADMIN）
    - POST /teams                               新建 team 记录并保留旧记录（ADMIN）
    - POST /team/role-runs                     记录 RoleRun，首次后锁定模板（ADMIN）

DomainProject 只存指针与模板元数据（team_template / team_template_source /
team_template_locked_at / active_team_id），角色与 Agent 列表落在 teams/<team_id>.json，
不在项目记录里复制第二套团队列表。
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

from domain_center import auth

ENV_TEAM_P1 = "ONTOLOGY_ENABLE_TEAM_P1"
_TRUTHY = {"1", "true", "yes", "on"}


def team_p1_enabled() -> bool:
    """#694：P1 团队设置默认关闭，显式 ONTOLOGY_ENABLE_TEAM_P1=1 才开放。"""
    return os.environ.get(ENV_TEAM_P1, "").strip().lower() in _TRUTHY

ROLE_SPECS: list[tuple[str, str]] = [
    ("knowledge", "知识获取"),
    ("modeling", "本体建模"),
    ("evidence", "证据整理"),
    ("quality", "质检/复核"),
    ("question", "出题官"),
    ("training", "训练管家"),
]
ROLE_LABELS = dict(ROLE_SPECS)
TEMPLATE_LABELS = {"light": "轻量", "standard": "标准", "strict": "严格"}
TEMPLATE_ORDER = ("light", "standard", "strict")

_GROUPS: dict[str, list[tuple[str, str, list[str]]]] = {
    "light": [
        ("general", "通用开发智能体", [key for key, _ in ROLE_SPECS]),
    ],
    "standard": [
        ("knowledge", "知识获取智能体", ["knowledge", "evidence"]),
        ("modeling", "本体建模智能体", ["modeling", "question"]),
        ("review", "质检训练智能体", ["quality", "training"]),
    ],
    "strict": [
        (key, f"{label}智能体", [key]) for key, label in ROLE_SPECS
    ],
}
_SELF_REVIEW = {
    "light": {"quality", "question"},
    "standard": {"question"},
    "strict": set(),
}
_WORKSPACE = {
    "light": "共享项目工作区",
    "standard": "按 Agent 分组隔离（3 个工作区）",
    "strict": "每 session 独立工作区（6 个）",
}
_TOKEN_GRANULARITY = {
    "light": "项目级（共享，由管理员在项目页签发 AGENT_TOKEN）",
    "standard": "按 Agent 分组（3 组 token）",
    "strict": "角色级（6 个角色各自独立 token）",
}


def _now() -> str:
    from domain_center.store import _now as store_now

    return store_now()


def _store():
    from domain_center import store

    return store


def team_dir(project_dir: str | Path) -> Path:
    path = Path(project_dir) / "teams"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _team_path(project_dir: str | Path, team_id: str) -> Path:
    return team_dir(project_dir) / f"{team_id}.json"


def _read_team(project_dir: str | Path, team_id: str) -> dict | None:
    return _store()._read_json(_team_path(project_dir, team_id), None)


def _write_team(project_dir: str | Path, record: dict) -> None:
    _store()._write_json(_team_path(project_dir, record["team_id"]), record)


def build_team_record(
    project: dict,
    template: str,
    *,
    team_id: str | None = None,
    source: str = "recommended",
    actor: str = "system",
    reason: str = "",
) -> dict:
    if template not in _GROUPS:
        raise _store().StoreError(400, f"未知团队模板：{template}（可选 light / standard / strict）", code="INVALID_TEMPLATE")
    pid = project["id"]
    tid = team_id or f"team_{uuid.uuid4().hex[:8]}"
    groups = _GROUPS[template]
    self_review = _SELF_REVIEW[template]
    tokens: list[dict] = []
    sessions: list[dict] = []
    role_to_group: dict[str, tuple[dict, dict]] = {}
    for index, (agent_key, agent_label, roles) in enumerate(groups, 1):
        agent_id = f"{tid}-agent-{index}"
        session_id = f"{tid}-session-{index}"
        token_entry = None
        if template in {"standard", "strict"}:
            issued = auth.issue_agent_token(
                pid,
                actor=f"team:{tid}:{agent_key}",
                ttl_seconds=30 * 24 * 3600,
                agent_id=agent_id,
                role_group=agent_key,
            )
            token_entry = {
                "agent_id": agent_id,
                "role_group": agent_key,
                "token_id": issued["token_id"],
                "masked": f"oa_agent_…{issued['token'][-4:]}",
                "actor": issued["actor"],
                "expires_at": issued["expires_at"],
            }
            tokens.append(token_entry)
            role_token_id = issued["token_id"]
            role_token_mask = token_entry["masked"]
        else:
            role_token_id = None
            role_token_mask = None
        group = {
            "agent_key": agent_key,
            "agent": agent_label,
            "agent_id": agent_id,
            "session": f"session-{index}",
            "session_id": session_id,
            "roles": list(roles),
            "token_id": role_token_id,
            "token_mask": role_token_mask,
        }
        sessions.append({
            "session_id": session_id,
            "session": f"session-{index}",
            "agent_id": agent_id,
            "agent": agent_label,
            "roles": list(roles),
        })
        for role_key in roles:
            role_to_group[role_key] = (group, token_entry or {})
    roles: list[dict] = []
    for key, label in ROLE_SPECS:
        group, token_entry = role_to_group[key]
        roles.append({
            "key": key,
            "role": key,
            "label": label,
            "agent": group["agent"],
            "agent_id": group["agent_id"],
            "agent_key": group["agent_key"],
            "session": group["session"],
            "session_id": group["session_id"],
            "token_id": group["token_id"],
            "token_mask": group["token_mask"],
            "merged": len(group["roles"]) > 1,
            "self_review": key in self_review,
            "last_role_run": None,
        })
    return {
        "team_id": tid,
        "project_id": pid,
        "team_template": template,
        "team_template_source": source,
        "created_at": _now(),
        "created_by": actor,
        "reason": str(reason or "").strip(),
        "roles": roles,
        "sessions": sessions,
        "tokens": tokens,
        "agent_count": len(groups),
        "session_count": len(sessions),
        "token_count": len(tokens),
        "has_self_review": any(role["self_review"] for role in roles),
        "token_granularity": _TOKEN_GRANULARITY[template],
        "workspace_isolation": _WORKSPACE[template],
        "concurrency": len(groups),
        "role_runs": [],
        "locked_at": None,
    }


def ensure_team(directory: Path, project: dict, *, actor: str = "system", save: bool = True) -> dict:
    team_id = str(project.get("active_team_id") or "")
    existing = _read_team(directory, team_id) if team_id else None
    if existing:
        return existing
    template = str(project.get("team_template") or "light")
    if template not in _GROUPS:
        template = "light"
    source = str(project.get("team_template_source") or "recommended")
    record = build_team_record(project, template, source=source, actor=actor)
    _write_team(directory, record)
    project["active_team_id"] = record["team_id"]
    project["team_template"] = template
    project["team_template_source"] = source
    if project.get("team_template_locked_at") is None:
        project["team_template_locked_at"] = record.get("locked_at")
    if save:
        _store()._save_project(directory, project)
    return record


def _last_role_run(team: dict, role_key: str) -> dict | None:
    runs = [item for item in team.get("role_runs") or [] if item.get("role") == role_key]
    return runs[-1] if runs else None


def team_view(directory: Path, project: dict, *, actor: str = "system", can_manage: bool = True) -> dict:
    team = ensure_team(directory, project, actor=actor)
    roles = []
    for role in team.get("roles") or []:
        item = dict(role)
        item["last_role_run"] = _last_role_run(team, str(role.get("key") or role.get("role") or ""))
        roles.append(item)
    template = str(project.get("team_template") or team.get("team_template") or "light")
    locked_at = project.get("team_template_locked_at")
    p1_enabled = team_p1_enabled()
    p1_active = bool(can_manage) and p1_enabled
    if p1_active:
        can_manage_reason = None
    elif not p1_enabled:
        can_manage_reason = "当前为 P0 只读；标准 / 严格属 P1，需显式开启 ONTOLOGY_ENABLE_TEAM_P1=1。"
    else:
        can_manage_reason = "仅 ADMIN 可发起 P1 团队变更；当前为只读身份。"
    return {
        "project_id": project["id"],
        "team_id": team.get("team_id"),
        "team_template": template,
        "team_template_label": TEMPLATE_LABELS.get(template, template),
        "team_template_source": project.get("team_template_source") or team.get("team_template_source") or "recommended",
        "team_template_locked_at": locked_at,
        "compliance_required": bool((project.get("brief") or {}).get("compliance_required")),
        "template_options": [
            {
                "key": key,
                "label": TEMPLATE_LABELS[key],
                "p1_only": key in {"standard", "strict"},
                "active": key == template,
            }
            for key in TEMPLATE_ORDER
        ],
        "roles": roles,
        "role_assignments": roles,
        "sessions": team.get("sessions") or [],
        "tokens": team.get("tokens") or [],
        "tokens_masked": [item.get("masked") for item in team.get("tokens") or []],
        "agent_count": int(team.get("agent_count") or len(team.get("sessions") or [])),
        "session_count": int(team.get("session_count") or len(team.get("sessions") or [])),
        "token_count": int(team.get("token_count") or len(team.get("tokens") or [])),
        "has_self_review": bool(team.get("has_self_review")),
        "isolation": {
            "agent_count": int(team.get("agent_count") or 0),
            "session_count": int(team.get("session_count") or 0),
            "token_count": int(team.get("token_count") or 0),
            "token_granularity": team.get("token_granularity"),
            "workspace": team.get("workspace_isolation"),
            "concurrency": team.get("concurrency"),
        },
        "role_runs": team.get("role_runs") or [],
        # P0 口径：can_edit 固定 false；P1 变更由 p1_can_edit + 专用端点表达。
        "can_edit": False,
        "can_edit_reason": "P0 只读：标准 / 严格切换属 P1，由 ADMIN 在首个 RoleRun 前受控变更；已锁定后必须新建 team 记录。",
        "p1_can_edit": not bool(locked_at),
        "p1_locked_reason": "已产生 RoleRun 锁定团队模板；必须 POST /teams 新建团队记录，不重跑已完成角色。" if locked_at else None,
        "p1_enabled": p1_enabled,
        "can_manage_p1": p1_active,
        "can_manage_reason": can_manage_reason,
        "generated_at": _now(),
    }


def _revoke_team_tokens(team: dict) -> None:
    for token in team.get("tokens") or []:
        token_id = str(token.get("token_id") or "")
        if not token_id:
            continue
        try:
            auth.revoke_agent_token(token_id)
        except KeyError:
            pass


def update_team_template(project_id: str, payload: dict, *, actor: str) -> dict:
    """P1：首个 RoleRun 前修改当前 team 模板（ADMIN）。"""
    store = _store()
    directory, project = store._load_project(project_id)
    template = str((payload or {}).get("team_template") or "").strip()
    if template not in _GROUPS:
        raise store.StoreError(400, f"未知团队模板：{template or '（空）'}（可选 light / standard / strict）", code="INVALID_TEMPLATE")
    locked_at = project.get("team_template_locked_at")
    if locked_at:
        raise store.StoreError(
            409,
            f"团队模板已锁定（{locked_at}）；必须 POST /api/domain-projects/{project_id}/teams 新建团队记录",
            code="TEAM_LOCKED",
        )
    if "expected_locked_at" in (payload or {}) and (payload or {}).get("expected_locked_at") != locked_at:
        raise store.StoreError(
            409,
            "团队模板锁定状态已变化（expected_locked_at 不一致），请刷新后重试",
            code="TEAM_LOCKED_STALE",
        )
    old_team = ensure_team(directory, project, actor=actor)
    old_template = str(project.get("team_template") or old_team.get("team_template") or "light")
    _revoke_team_tokens(old_team)
    new_team = build_team_record(
        project,
        template,
        team_id=old_team.get("team_id"),
        source="user_selected",
        actor=actor,
        reason=str((payload or {}).get("reason") or "P1 切换团队模板"),
    )
    if old_team.get("role_runs"):
        new_team["role_runs"] = old_team.get("role_runs")  # 防御：锁定前通常为空
    _write_team(directory, new_team)
    project["team_template"] = template
    project["team_template_source"] = "user_selected"
    store._save_project(directory, project)
    store._timeline_append(directory, "team_template.changed", actor=actor, detail={
        "from": old_template, "to": template, "team_id": new_team["team_id"],
    })
    store.record_audit({
        "action": "team_template.changed", "project_id": project_id, "actor": actor,
        "role": "admin", "from_template": old_template, "to_template": template,
        "team_id": new_team["team_id"], "result": "ok",
    })
    return team_view(directory, project, actor=actor)


def create_team(project_id: str, payload: dict, *, actor: str) -> dict:
    """P1：新建 DeliveryTeam 记录（保留旧记录，不迁移已完成 RoleRun）。"""
    store = _store()
    directory, project = store._load_project(project_id)
    template = str((payload or {}).get("team_template") or "").strip()
    if template not in _GROUPS:
        raise store.StoreError(400, f"未知团队模板：{template or '（空）'}（可选 light / standard / strict）", code="INVALID_TEMPLATE")
    old_team = ensure_team(directory, project, actor=actor)
    old_template = str(project.get("team_template") or old_team.get("team_template") or "light")
    reason = str((payload or {}).get("reason") or "").strip()
    _revoke_team_tokens(old_team)
    new_team = build_team_record(
        project, template, source="user_selected", actor=actor, reason=reason,
    )
    _write_team(directory, new_team)
    project["active_team_id"] = new_team["team_id"]
    project["team_template"] = template
    project["team_template_source"] = "user_selected"
    project["team_template_locked_at"] = None
    store._save_project(directory, project)
    store._timeline_append(directory, "team.created", actor=actor, detail={
        "from_team_id": old_team.get("team_id"), "team_id": new_team["team_id"],
        "from_template": old_template, "to_template": template, "reason": reason,
    })
    store.record_audit({
        "action": "team.created", "project_id": project_id, "actor": actor, "role": "admin",
        "from_team_id": old_team.get("team_id"), "team_id": new_team["team_id"],
        "from_template": old_template, "to_template": template, "reason": reason,
        "result": "ok",
    })
    return team_view(directory, project, actor=actor)


def record_role_run(project_id: str, payload: dict, *, actor: str) -> dict:
    """记录一次 RoleRun；首次 RoleRun 后锁定当前模板（后续变更必须 POST /teams）。"""
    store = _store()
    directory, project = store._load_project(project_id)
    team = ensure_team(directory, project, actor=actor)
    role = str((payload or {}).get("role") or "").strip()
    valid_roles = {str(item.get("key") or item.get("role")) for item in team.get("roles") or []}
    if role not in valid_roles:
        raise store.StoreError(400, f"未知角色：{role or '（空）'}；可选：{', '.join(sorted(valid_roles))}", code="INVALID_ROLE")
    status = str((payload or {}).get("status") or "completed").strip() or "completed"
    run = {
        "run_id": f"run_{uuid.uuid4().hex[:8]}",
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "status": status,
        "summary": str((payload or {}).get("summary") or "").strip(),
        "recorded_at": _now(),
        "recorded_by": actor,
    }
    team.setdefault("role_runs", []).append(run)
    _write_team(directory, team)
    locked_now = project.get("team_template_locked_at") is None
    if locked_now:
        project["team_template_locked_at"] = run["recorded_at"]
        team["locked_at"] = project["team_template_locked_at"]
        _write_team(directory, team)
    store._save_project(directory, project)
    store._timeline_append(directory, "role_run.recorded", actor=actor, detail={
        "role": role, "status": status, "team_id": team.get("team_id"),
        "locked_at": project.get("team_template_locked_at"),
    })
    store.record_audit({
        "action": "role_run.recorded", "project_id": project_id, "actor": actor,
        "role_key": role, "status": status, "team_id": team.get("team_id"),
        "result": "ok",
    })
    return {"ok": True, "role_run": run, **team_view(directory, project, actor=actor)}


__all__ = [
    "ENV_TEAM_P1",
    "ROLE_SPECS",
    "TEMPLATE_LABELS",
    "build_team_record",
    "create_team",
    "ensure_team",
    "record_role_run",
    "team_dir",
    "team_p1_enabled",
    "team_view",
    "update_team_template",
]
