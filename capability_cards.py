"""能力卡静态文档（#632）：框架级、随版本发布、只读。

`capability_cards.json` 是唯一真源——REST / MCP / CLI / Web 四个出口都从
这里取同一份卡片对象，保证定义 / 验收口径 / 示例指令逐字一致。

设计约束：
  - 不做工作区资产、不提供在线编辑：验收口径是基准文本，变更走发布流程；
  - 只读、无 actor 参数、不留痕；
  - 校验在读取时完成，坏文件直接抛 ValueError（不静默返回半截卡片）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CARDS_FILE = Path(__file__).resolve().parent / "capability_cards.json"

CARD_REQUIRED_KEYS = (
    "id",
    "name",
    "category",
    "category_label",
    "title",
    "definition",
    "inputs",
    "outputs",
    "acceptance",
    "responsibility",
    "entrance",
    "example_prompt",
    "minimal_sequence",
    "roles",
)
STRING_FIELDS = ("id", "name", "category", "category_label", "title", "definition", "example_prompt")
LIST_FIELDS = ("inputs", "outputs", "acceptance", "minimal_sequence", "roles")
DICT_FIELDS = ("responsibility", "entrance")


def _as_str_list(value: Any, field: str, card_id: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"能力卡 {card_id!r} 的 {field} 必须是字符串数组")
    return list(value)


def validate(payload: Any) -> dict:
    """校验整份能力卡文档并返回规范化副本；非法时抛 ValueError。"""
    if not isinstance(payload, dict):
        raise ValueError("capability_cards.json 顶层必须是 JSON 对象")
    version = payload.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("capability_cards.json 的 version 必须是正整数")
    raw_cards = payload.get("cards")
    if not isinstance(raw_cards, list) or not raw_cards:
        raise ValueError("capability_cards.json 的 cards 必须是非空数组")
    raw_categories = payload.get("categories")
    if not isinstance(raw_categories, list) or not raw_categories:
        raise ValueError("capability_cards.json 的 categories 必须是非空数组")

    categories: list[dict] = []
    seen_cats: set[str] = set()
    for item in raw_categories:
        if not isinstance(item, dict):
            raise ValueError("categories 的每项必须是对象")
        category = str(item.get("category") or "").strip()
        label = str(item.get("label") or "").strip()
        card_id = str(item.get("card_id") or "").strip()
        if not category or not label or not card_id:
            raise ValueError("categories 每项必须包含非空的 category / label / card_id")
        if category in seen_cats:
            raise ValueError(f"能力线 category 重复：{category}")
        seen_cats.add(category)
        categories.append({"category": category, "label": label, "card_id": card_id})

    cards: list[dict] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    for raw in raw_cards:
        if not isinstance(raw, dict):
            raise ValueError("cards 的每项必须是对象")
        missing = [key for key in CARD_REQUIRED_KEYS if key not in raw]
        if missing:
            raise ValueError(f"能力卡缺少必填字段：{', '.join(missing)}")
        card_id = str(raw.get("id") or "").strip()
        if not card_id:
            raise ValueError("能力卡 id 不能为空")
        if card_id in seen_ids:
            raise ValueError(f"能力卡 id 重复：{card_id}")
        seen_ids.add(card_id)
        name = str(raw.get("name") or "").strip()
        if name in seen_names:
            raise ValueError(f"能力卡名称重复：{name}")
        seen_names.add(name)
        card: dict[str, Any] = {"id": card_id}
        for field in STRING_FIELDS:
            if field == "id":
                continue
            value = raw.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"能力卡 {card_id!r} 的 {field} 必须是非空字符串")
            card[field] = value
        for field in LIST_FIELDS:
            values = _as_str_list(raw.get(field), field, card_id)
            if field in ("inputs", "outputs", "acceptance", "minimal_sequence") and not values:
                raise ValueError(f"能力卡 {card_id!r} 的 {field} 不能为空数组")
            card[field] = values
        for field in DICT_FIELDS:
            value = raw.get(field)
            if not isinstance(value, dict):
                raise ValueError(f"能力卡 {card_id!r} 的 {field} 必须是对象")
            normalized: dict[str, str] = {}
            for key in ("human", "agent"):
                text = value.get(key)
                if not isinstance(text, str) or not text.strip():
                    raise ValueError(f"能力卡 {card_id!r} 的 {field}.{key} 必须是非空字符串")
                normalized[key] = text
            card[field] = normalized
        if card["category"] not in seen_cats:
            raise ValueError(
                f"能力卡 {card_id!r} 的 category {card['category']!r} 未在 categories 中声明"
            )
        if card["category_label"] != next(
            item["label"] for item in categories if item["category"] == card["category"]
        ):
            raise ValueError(f"能力卡 {card_id!r} 的 category_label 与 categories 声明不一致")
        cards.append(card)
    if len(cards) != len(categories):
        raise ValueError("能力卡数量必须与能力线条数一致（每条能力线一张卡）")
    return {"version": version, "categories": categories, "cards": cards}


def load() -> dict:
    """读取并校验静态能力卡；文件缺失 / 损坏 / 非法时抛 ValueError。"""
    try:
        raw = json.loads(CARDS_FILE.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"能力卡文件无法读取：{exc}") from exc
    except ValueError as exc:
        raise ValueError(f"能力卡文件不是合法 JSON：{exc}") from exc
    return validate(raw)


def _find(doc: dict, key: str) -> dict | None:
    needle = str(key or "").strip()
    if not needle:
        return None
    for card in doc["cards"]:
        if needle in (card["id"], card["name"], card["category"]):
            return card
    return None


def list_cards(category: str = "") -> dict:
    """列表视图：可选按能力线 category 过滤；返回卡片对象本身（与详情同源）。"""
    doc = load()
    cards = list(doc["cards"])
    wanted = str(category or "").strip()
    if wanted:
        if wanted not in {item["category"] for item in doc["categories"]}:
            categories = [item["category"] for item in doc["categories"]]
            raise ValueError(
                f"未知能力线：{wanted}；可用：{', '.join(categories)}"
            )
        cards = [card for card in cards if card["category"] == wanted]
    return {
        "version": doc["version"],
        "categories": doc["categories"],
        "count": len(cards),
        "cards": cards,
    }


def get_card(key: str) -> dict:
    """按 id / 中文名 / category 查单张卡；未知时抛 KeyError。"""
    doc = load()
    card = _find(doc, key)
    if card is None:
        raise KeyError(str(key))
    return card


def card_names() -> list[str]:
    """所有可用的卡片 id 与中文名（供 CLI 帮助 / 错误提示）。"""
    doc = load()
    return [card["id"] for card in doc["cards"]] + [card["name"] for card in doc["cards"]]


__all__ = [
    "CARDS_FILE",
    "CARD_REQUIRED_KEYS",
    "card_names",
    "get_card",
    "list_cards",
    "load",
    "validate",
]
