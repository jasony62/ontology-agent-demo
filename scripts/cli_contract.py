#!/usr/bin/env python3
"""CLI 输出与错误契约（#584）。

三个脚本（`ontologyctl.py` / `query.py` / `capability_manifest.py`）共用这一层，
让「失败长什么样」只有一份定义：

* `emit()` —— stdout 恒为一个 JSON 对象；默认紧凑单行，`--pretty` 才缩进；
* `fail()` —— 失败形状固定为 `{ok:false, error_code, error, fix, hint, http_status, channel}`；
* `CliArgumentParser` —— argparse 的用法错误也走同一 JSON 形状，退 **5**
  （默认的 2 与 doctor/check 的「不可判定」撞码）；
* `exit_code()` —— 把 `exit_code` / `error_code` 归一到全仓统一退出码表；
* `classify_http()` —— 区分「连不上」与「服务端拒绝」，并读出 4xx/5xx 的 detail；
* `select_fields()` / `paginate()` —— 只读命令的字段裁剪与截断元信息（#585 复用）。

退出码（全仓统一）：

    0 成功 / 1 判定失败 / 2 无法判定 / 3 环境不可达 / 4 就绪不一致 / 5 调用方错误
"""

from __future__ import annotations

import argparse
import json
import urllib.error

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_UNDECIDABLE = 2
EXIT_ENV_UNREACHABLE = 3
EXIT_INCONSISTENT = 4
EXIT_USAGE = 5

EXIT_LEGEND = (
    "输出：stdout 恒为一个 JSON 对象；失败为 "
    '{"ok":false,"error_code":…,"error":…,"fix":…}\n'
    "退出码：0 成功 / 1 判定失败 / 2 不可判定 / 3 环境不可达 / "
    "4 就绪不一致 / 5 调用方错误"
)

# C3：错误码是闭集。新增错误先想清楚它属于哪一类：
#   环境 / 服务端拒绝 / 领域不存在 / 能力名不认识 / 对象不存在 /
#   参数写错 / 冲突 / 就绪不一致 / 无法判定 / 内部错误。
ERROR_CODES = frozenset({
    "ENV_UNREACHABLE",
    "HTTP_REJECTED",
    "DOMAIN_NOT_FOUND",
    "UNSUPPORTED_KIND",
    "NOT_FOUND",
    "INVALID_ARGUMENT",
    "CONFLICT",
    "INCONSISTENT",
    "UNDECIDABLE",
    "INTERNAL",
})

EXIT_BY_ERROR_CODE = {
    "ENV_UNREACHABLE": EXIT_ENV_UNREACHABLE,
    "DOMAIN_NOT_FOUND": EXIT_USAGE,
    "UNSUPPORTED_KIND": EXIT_USAGE,
    "NOT_FOUND": EXIT_FAIL,
    "INVALID_ARGUMENT": EXIT_USAGE,
    "CONFLICT": EXIT_FAIL,
    "INCONSISTENT": EXIT_INCONSISTENT,
    "UNDECIDABLE": EXIT_UNDECIDABLE,
    "INTERNAL": EXIT_FAIL,
}


def emit(result: dict, pretty: bool = False) -> None:
    """把结果写到 stdout：默认紧凑单行，`--pretty` 才缩进。

    失败也写 stdout——`cmd | jq .error_code` 是智能体最自然的写法，
    写 stderr 会被管道丢掉。
    """
    print(json.dumps(result, ensure_ascii=False, indent=2 if pretty else None))


def fail(
    error_code: str,
    error: str,
    *,
    fix: str | None = None,
    hint: str | None = None,
    http_status: int | None = None,
    channel: str = "none",
) -> dict:
    """构造统一失败形状；`fix` 必须是可直接执行的一行命令，解释放 `hint`。"""
    if error_code not in ERROR_CODES:
        raise ValueError(f"未知 error_code：{error_code!r}；可用：{sorted(ERROR_CODES)}")
    return {
        "ok": False,
        "error_code": error_code,
        "error": error,
        "fix": fix,
        "hint": hint,
        "http_status": http_status,
        "channel": channel,
    }


def exit_code(result: dict) -> int:
    """按显式 `exit_code`（doctor/check/status）或 `error_code` 归一退出码。"""
    explicit = result.get("exit_code")
    if explicit is not None:
        try:
            return int(explicit)
        except (TypeError, ValueError):
            pass
    if result.get("ok", True):
        return EXIT_OK
    code = str(result.get("error_code") or "")
    if code == "HTTP_REJECTED":
        status = result.get("http_status")
        if isinstance(status, int) and 400 <= status < 500:
            return EXIT_USAGE
        return EXIT_FAIL
    return EXIT_BY_ERROR_CODE.get(code, EXIT_FAIL)


def classify_http(exc: BaseException) -> dict:
    """把 urllib 异常分类成「服务端拒绝」或「连不上」，并读出响应体。

    返回 `{"kind": "http"|"unreachable"|"other", "status", "detail", "message"}`。
    `HTTPError` 是 `URLError` 的子类，必须先判断它——否则服务端 400 会被
    当成环境不可用（#583 A3/A4 的根因）。
    """
    if isinstance(exc, urllib.error.HTTPError):
        raw = ""
        try:
            raw = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 —— 读响应体失败不该掩盖状态码
            raw = ""
        # 响应体读完即关：HTTPError 持有临时文件，不关会在 GC 兜底时刷
        # ResourceWarning（ontologyctl._http / query.py 都经这里）。
        try:
            exc.close()
        except Exception:  # noqa: BLE001 —— 关闭失败不影响分类结果
            pass
        detail = raw.strip()
        body = None
        if detail:
            try:
                data = json.loads(raw)
            except ValueError:
                data = None
            if isinstance(data, dict):
                body = data
                if data.get("detail"):
                    detail = str(data["detail"])
        return {
            "kind": "http",
            "status": int(exc.code),
            "detail": detail or str(exc.reason),
            "message": f"HTTP {exc.code}: {exc.reason}",
            "body": body,
        }
    if isinstance(exc, urllib.error.URLError):
        return {
            "kind": "unreachable",
            "status": None,
            "detail": None,
            "message": str(exc.reason),
            "body": None,
        }
    if isinstance(exc, ConnectionError):
        return {
            "kind": "unreachable",
            "status": None,
            "detail": None,
            "message": str(exc),
            "body": None,
        }
    return {
        "kind": "other",
        "status": None,
        "detail": None,
        "message": f"{type(exc).__name__}: {exc}",
        "body": None,
    }


class CliArgumentParser(argparse.ArgumentParser):
    """argparse 用法错误 → 同一 JSON 形状 + 退出码 5。

    默认 `argparse` 走 `exit(2)`，与 doctor/check 的「不可判定」撞码：
    参数写错被读成「需要人判断」，处置方向正好相反。
    """

    def error(self, message: str) -> None:  # noqa: D401 —— 覆盖父类
        emit(
            fail(
                "INVALID_ARGUMENT",
                message,
                fix=f"{self.prog} --help",
                hint="参数写错了：按 --help 修正；这不是环境问题",
            )
        )
        raise SystemExit(EXIT_USAGE)


def select_fields(
    records: list[dict],
    fields: str | None,
    default_fields: list[str] | tuple[str, ...],
    *,
    available: list[str] | tuple[str, ...] | None = None,
) -> tuple[list[dict], list[str]]:
    """按 `--fields` 裁剪记录（不裁元信息）。

    * 缺省 → `default_fields`；
    * `all` → 全字段（优先取 `available`，否则按记录里出现的键）；
    * 未知字段 → `ValueError`（调用方转 `INVALID_ARGUMENT`，退 5）。
    """
    allowed = list(available) if available is not None else None
    if fields and fields.strip():
        spec = fields.strip()
        if spec == "all":
            chosen = list(allowed) if allowed is not None else sorted(
                {key for item in records for key in item}
            )
        else:
            chosen = [part.strip() for part in spec.split(",") if part.strip()]
    else:
        chosen = list(default_fields)

    if allowed is not None:
        unknown = [key for key in chosen if key not in allowed]
        if unknown:
            raise ValueError(
                f"未知字段：{', '.join(unknown)}；可用字段：{', '.join(sorted(allowed))}"
            )
    return [{key: item.get(key) for key in chosen} for item in records], chosen


def paginate(records: list, limit: int | None) -> tuple[list, dict]:
    """截断并返回 `total / returned / truncated`。

    `limit` 缺省 20，`0` 不限。静默截断是最坏的一种「看起来成功」，
    所以元信息必须恒在。
    """
    total = len(records)
    effective = 20 if limit is None else int(limit)
    returned = total if effective == 0 else min(total, max(effective, 0))
    return list(records[:returned]), {
        "total": total,
        "returned": returned,
        "truncated": returned < total,
    }
