"""双 token 与审计身份（#681）。

口径：
    - `ADMIN_TOKEN`（env `ONTOLOGY_ADMIN_TOKEN` 或 `ADMIN_TOKEN`）为人 / 裁定放行岗；
    - 项目级 AGENT_TOKEN 由 ADMIN 签发，绑定 project_id / expires_at / token_id，
      可吊销，存储只留 sha256 哈希，明文只返回一次；
    - 默认本机可信模式（仅回环 / testclient 可用，且远端代理头存在时拒绝）；
      远程模式（ONTOLOGY_REMOTE_MODE=1）必须显式配置 ADMIN_TOKEN，否则启动失败；
    - 审计身份只从 token 推导，不读取请求体里的自称 actor。
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Request

ROOT = Path(__file__).resolve().parents[1]
ENV_ADMIN_TOKENS = ("ONTOLOGY_ADMIN_TOKEN", "ADMIN_TOKEN")
ENV_REMOTE_MODE = "ONTOLOGY_REMOTE_MODE"
ENV_DATA_ROOT = "ONTOLOGY_DATA_ROOT"

_TRUTHY = {"1", "true", "yes", "on"}
_PROJECT_PATH = re.compile(r"^/api/domain-projects/([^/]+)")


class AuthError(Exception):
    """鉴权 / 授权失败，带 HTTP 状态码与可读中文原因。"""

    def __init__(self, status_code: int, detail: str, *, code: str = "AUTH_ERROR"):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.code = code


@dataclass(frozen=True)
class Principal:
    role: str                       # admin | agent
    actor: str
    project_id: str | None = None
    token_id: str | None = None
    auth_mode: str = "local"
    # #696：团队 token 绑定智能体标识；旧 token / admin 为 None。
    agent_id: str | None = None
    role_group: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- 路径与模式

def data_root() -> Path:
    raw = os.environ.get(ENV_DATA_ROOT, "").strip()
    return Path(raw).expanduser() if raw else ROOT / "data"


def tokens_path() -> Path:
    return data_root() / "auth" / "tokens.json"


def admin_token() -> str:
    for key in ENV_ADMIN_TOKENS:
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return ""


def remote_mode() -> bool:
    return os.environ.get(ENV_REMOTE_MODE, "").strip().lower() in _TRUTHY


def auth_mode() -> str:
    if admin_token():
        return "token"
    return "remote-missing-token" if remote_mode() else "local"


def ensure_startup_auth() -> dict:
    """启动期校验；远程模式缺 ADMIN_TOKEN 直接拒绝启动（显式失败，不静默降级）。"""
    mode = auth_mode()
    if mode == "remote-missing-token":
        raise RuntimeError(
            "远程模式（ONTOLOGY_REMOTE_MODE=1）必须配置 ADMIN_TOKEN / ONTOLOGY_ADMIN_TOKEN；"
            "拒绝以无鉴权模式启动。"
        )
    return auth_status()


def auth_status() -> dict:
    mode = auth_mode()
    warning = None
    if mode == "local":
        warning = (
            "本机可信模式：未配置 ADMIN_TOKEN，仅允许回环 / 本机请求；"
            "远程访问请设置 ONTOLOGY_ADMIN_TOKEN 并以远程模式启动。"
        )
    elif mode == "token":
        warning = "双 token 模式：写端点与审计身份来自 ADMIN_TOKEN / 项目级 AGENT_TOKEN。"
    return {
        "mode": mode,
        "token_required": mode != "local",
        "admin_token_configured": bool(admin_token()),
        "remote_mode": remote_mode(),
        "warning": warning,
        "local_trusted": mode == "local",
    }


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    value = host.strip().lower()
    if value in {"localhost", "testclient", "127.0.0.1", "::1"}:
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _request_is_loopback(request: Request) -> bool:
    # 有代理转发头时不能凭进程看到的来源地址就当本机可信。
    forwarded = request.headers.get("x-forwarded-for") or request.headers.get("forwarded")
    if forwarded:
        return False
    client = getattr(request, "client", None)
    host = getattr(client, "host", None) if client else None
    return _is_loopback_host(host)


# ---------------------------------------------------------------- token 存储

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_ts(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load_store() -> dict:
    path = tokens_path()
    if not path.is_file():
        return {"tokens": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"tokens": []}
    if not isinstance(data, dict) or not isinstance(data.get("tokens"), list):
        return {"tokens": []}
    return data


def _save_store(data: dict) -> None:
    path = tokens_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _public_token_view(record: dict) -> dict:
    expires = _parse_ts(str(record.get("expires_at") or ""))
    expired = bool(expires and expires <= datetime.now(timezone.utc))
    return {
        "token_id": record.get("token_id"),
        "project_id": record.get("project_id"),
        "actor": record.get("actor"),
        # #696：按智能体粒度记录与返回；旧 token 缺字段时归一为 None。
        "agent_id": record.get("agent_id") or None,
        "role_group": record.get("role_group") or None,
        "created_at": record.get("created_at"),
        "expires_at": record.get("expires_at"),
        "last_used_at": record.get("last_used_at"),
        "revoked": bool(record.get("revoked")),
        "revoked_at": record.get("revoked_at"),
        "expired": expired,
        "active": not expired and not bool(record.get("revoked")),
    }


def issue_agent_token(
    project_id: str,
    *,
    actor: str | None = None,
    ttl_seconds: int | None = None,
    expires_at: str | None = None,
    agent_id: str | None = None,
    role_group: str | None = None,
) -> dict:
    """签发项目级 AGENT_TOKEN；明文只在这里返回一次，存储只写哈希。"""
    project_id = str(project_id or "").strip()
    if not project_id:
        raise ValueError("project_id 必填")
    now = datetime.now(timezone.utc)
    if expires_at:
        parsed = _parse_ts(expires_at)
        if parsed is None:
            raise ValueError("expires_at 不是合法 ISO 时间")
        if parsed <= now:
            raise ValueError("expires_at 必须晚于当前时间")
        expiry = parsed
    else:
        seconds = int(ttl_seconds if ttl_seconds is not None else 24 * 3600)
        if seconds <= 0:
            raise ValueError("expires_in_seconds 必须大于 0")
        expiry = now + timedelta(seconds=seconds)
    token_id = f"tok_{secrets.token_hex(6)}"
    plaintext = f"oa_agent_{secrets.token_urlsafe(32)}"
    record = {
        "token_id": token_id,
        "token_hash": _hash_token(plaintext),
        "project_id": project_id,
        "actor": str(actor or f"agent:{project_id}"),
        "agent_id": str(agent_id).strip() if agent_id else None,
        "role_group": str(role_group).strip() if role_group else None,
        "created_at": now.isoformat(timespec="seconds"),
        "expires_at": expiry.isoformat(timespec="seconds"),
        "last_used_at": None,
        "revoked": False,
        "revoked_at": None,
    }
    data = _load_store()
    data["tokens"].append(record)
    _save_store(data)
    return {
        "token": plaintext,
        "token_id": token_id,
        "project_id": project_id,
        "actor": record["actor"],
        "agent_id": record["agent_id"],
        "role_group": record["role_group"],
        "created_at": record["created_at"],
        "expires_at": record["expires_at"],
    }


def list_agent_tokens(*, project_id: str | None = None) -> list[dict]:
    data = _load_store()
    records = data.get("tokens") or []
    if project_id:
        records = [r for r in records if r.get("project_id") == project_id]
    return [_public_token_view(r) for r in records]


def revoke_agent_token(token_id: str) -> dict:
    data = _load_store()
    for record in data.get("tokens") or []:
        if record.get("token_id") == token_id:
            if not record.get("revoked"):
                record["revoked"] = True
                record["revoked_at"] = _now()
                _save_store(data)
            return _public_token_view(record)
    raise KeyError(f"token 不存在：{token_id}")


def validate_agent_token(plaintext: str) -> Principal:
    token = str(plaintext or "").strip()
    if not token:
        raise AuthError(401, "缺少 AGENT_TOKEN", code="UNAUTHORIZED")
    digest = _hash_token(token)
    data = _load_store()
    for record in data.get("tokens") or []:
        stored = str(record.get("token_hash") or "")
        if stored and hmac.compare_digest(stored, digest):
            if record.get("revoked"):
                raise AuthError(401, "AGENT_TOKEN 已吊销", code="TOKEN_REVOKED")
            expires = _parse_ts(str(record.get("expires_at") or ""))
            if expires is None or expires <= datetime.now(timezone.utc):
                raise AuthError(401, "AGENT_TOKEN 已过期", code="TOKEN_EXPIRED")
            # 最近使用时间旁路更新；写失败不影响鉴权。
            try:
                record["last_used_at"] = _now()
                _save_store(data)
            except OSError:
                pass
            return Principal(
                role="agent",
                actor=str(record.get("actor") or f"agent:{record.get('project_id')}"),
                project_id=str(record.get("project_id") or ""),
                token_id=str(record.get("token_id") or ""),
                auth_mode="token",
                agent_id=str(record.get("agent_id") or "") or None,
                role_group=str(record.get("role_group") or "") or None,
            )
    raise AuthError(401, "AGENT_TOKEN 无效", code="INVALID_TOKEN")


# ---------------------------------------------------------------- 请求主体

def _extract_token(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    for name in ("x-admin-token", "x-agent-token", "x-ontology-token"):
        value = (request.headers.get(name) or "").strip()
        if value:
            return value
    return ""


def principal_for_request(request: Request) -> Principal:
    token = _extract_token(request)
    configured_admin = admin_token()
    if token:
        if configured_admin and hmac.compare_digest(token, configured_admin):
            actor = os.environ.get("ONTOLOGY_ADMIN_ACTOR", "admin").strip() or "admin"
            return Principal(role="admin", actor=actor, auth_mode="token")
        return validate_agent_token(token)
    if configured_admin:
        raise AuthError(401, "需要 ADMIN_TOKEN 或项目级 AGENT_TOKEN", code="UNAUTHORIZED")
    if remote_mode():
        raise AuthError(401, "远程模式必须携带有效 token", code="UNAUTHORIZED")
    if not _request_is_loopback(request):
        raise AuthError(403, "本机可信模式仅允许回环访问；远程请求请配置 ADMIN_TOKEN", code="REMOTE_REJECTED")
    return Principal(role="admin", actor="local-admin", auth_mode="local")


def _record_denied(request: Request, exc: AuthError, principal: Principal | None) -> None:
    try:
        from domain_center import store

        path = request.url.path
        match = _PROJECT_PATH.match(path)
        store.record_audit({
            "action": "auth.denied",
            "actor": principal.actor if principal else "anonymous",
            "role": principal.role if principal else "anonymous",
            "project_id": principal.project_id if principal else None,
            "path": path,
            "method": request.method,
            "target_project_id": match.group(1) if match else None,
            "result": "denied",
            "error": exc.detail,
            "status_code": exc.status_code,
        })
    except Exception:  # noqa: BLE001 —— 审计失败不掩盖鉴权失败
        pass


_AGENT_ALLOWED_GET = re.compile(
    r"^/api/(?:authoring/.+|domain-projects/[^/]+(?:/(?:artifacts|releases(?:/[^/]+/package)?|validation|reviews|timeline|team|materials(?:/[^/]+(?:/content)?)?))?)$"
)
_AGENT_ALLOWED_WRITE = re.compile(
    r"^/api/domain-projects/[^/]+(?:/(?:artifacts|validate))?$"
)
_PUBLIC_API = {"/api/health", "/api/auth/status"}


def enforce_request_policy(request: Request) -> Principal:
    """全局中间件调用：解析 principal，按权限矩阵拦截并审计越权。

    返回 Principal；任何失败抛 AuthError，由调用方转成 JSON 响应。
    """
    path = request.url.path
    if not path.startswith("/api") or path in _PUBLIC_API or request.method == "OPTIONS":
        # 健康检查 / 鉴权状态 / 非 API 静态与文档路径公开；不因缺 token 401。
        return Principal(role="anonymous", actor="anonymous", auth_mode=auth_mode())
    principal: Principal | None = None
    try:
        principal = principal_for_request(request)
    except AuthError as exc:
        _record_denied(request, exc, None)
        raise
    if principal.role == "admin":
        return principal

    # AGENT：只允许绑定项目的 brief / artifact / validate / status；其余一律 403。
    is_domain_project_create = path.rstrip("/") == "/api/domain-projects" and request.method == "POST"
    if is_domain_project_create:
        exc = AuthError(403, "AGENT_TOKEN 不能创建项目", code="FORBIDDEN")
        _record_denied(request, exc, principal)
        raise exc
    allowed = False
    if request.method == "GET" and _AGENT_ALLOWED_GET.match(path):
        allowed = True
    elif request.method in {"POST", "PATCH"} and _AGENT_ALLOWED_WRITE.match(path):
        allowed = True
    if not allowed:
        exc = AuthError(403, "AGENT_TOKEN 无权执行该操作", code="FORBIDDEN")
        _record_denied(request, exc, principal)
        raise exc
    match = _PROJECT_PATH.match(path)
    if match:
        target = match.group(1)
        if target != principal.project_id:
            exc = AuthError(403, "AGENT_TOKEN 只能访问绑定项目", code="PROJECT_FORBIDDEN")
            _record_denied(request, exc, principal)
            raise exc
    return principal


def require_principal(request: Request) -> Principal:
    existing = getattr(request.state, "principal", None)
    if isinstance(existing, Principal):
        return existing
    principal = principal_for_request(request)
    request.state.principal = principal
    return principal


def require_admin(request: Request) -> Principal:
    principal = require_principal(request)
    if principal.role != "admin":
        try:
            from domain_center import store

            store.record_audit({
                "action": "auth.denied",
                "actor": principal.actor,
                "role": principal.role,
                "project_id": principal.project_id,
                "path": request.url.path,
                "method": request.method,
                "result": "denied",
                "error": "需要 ADMIN 权限",
                "status_code": 403,
            })
        except Exception:  # noqa: BLE001
            pass
        raise AuthError(403, "需要 ADMIN 权限执行该操作", code="FORBIDDEN")
    return principal


def require_project_scope(principal: Principal, project_id: str) -> None:
    if principal.role == "agent" and principal.project_id != project_id:
        raise AuthError(403, "AGENT_TOKEN 只能访问绑定项目", code="PROJECT_FORBIDDEN")


__all__ = [
    "AuthError",
    "Principal",
    "admin_token",
    "auth_mode",
    "auth_status",
    "data_root",
    "enforce_request_policy",
    "ensure_startup_auth",
    "issue_agent_token",
    "list_agent_tokens",
    "principal_for_request",
    "remote_mode",
    "require_admin",
    "require_principal",
    "require_project_scope",
    "revoke_agent_token",
    "tokens_path",
    "validate_agent_token",
]
