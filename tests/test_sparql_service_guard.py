"""#422：SERVICE 联邦查询在解析树层拒绝，且不误伤字面量 / 普通查询。

验收对应 issue §四：
  1. 含 SERVICE 子句 → 400，detail 指明原因，毫秒级返回（未等待网络）；
  2. 普通 SELECT / ASK / FILTER 照常；字面量里出现 "SERVICE" 不受影响；
  3. UPDATE 拦截行为不变；
  4. 全量测试不破坏。
"""

import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import api.main as M  # noqa: E402
from api.main import app  # noqa: E402

client = TestClient(app)

# 127.0.0.1:1 连接会被立即拒绝；用错误文案证明是解析层拒绝，而不是外呼后失败。
SERVICE_QUERY = (
    "SELECT * WHERE { SERVICE <http://127.0.0.1:1/sparql> { ?s ?p ?o } } LIMIT 1"
)


def test_service_query_rejected_fast_and_with_reason():
    started = time.monotonic()
    response = client.post("/api/query", json={"sparql": SERVICE_QUERY})
    elapsed = time.monotonic() - started

    assert response.status_code == 400, response.text
    detail = str(response.json()["detail"])
    assert "联邦查询不支持" in detail
    assert "SERVICE" in detail
    # 解析层拒绝：不等待远端网络（连接拒绝本身也快，错误文案是更强的证据）
    assert elapsed < 1.0


def test_service_word_in_literal_is_not_blocked():
    response = client.post(
        "/api/query",
        json={"sparql": 'SELECT ?x WHERE { BIND("SERVICE" AS ?x) }'},
    )
    assert response.status_code == 200, response.text
    assert response.json()["results"] == [{"x": "SERVICE"}]


def test_normal_select_and_ask_still_work():
    select = client.post(
        "/api/query",
        json={"sparql": "SELECT ?s WHERE { ?s ?p ?o } LIMIT 1"},
    )
    assert select.status_code == 200, select.text
    assert select.json()["results"]

    ask = client.post("/api/query", json={"sparql": "ASK { ?s ?p ?o }"})
    assert ask.status_code == 200, ask.text
    assert ask.json()["askAnswer"] is True


def test_update_still_rejected():
    response = client.post(
        "/api/query",
        json={"sparql": "INSERT DATA { <http://a/s> <http://a/p> <http://a/o> }"},
    )
    assert response.status_code == 400


def test_query_visual_rejects_service():
    response = client.post("/api/query/visual", json={"sparql": SERVICE_QUERY})
    assert response.status_code == 400
    assert "联邦查询不支持" in str(response.json()["detail"])


def test_engine_query_sparql_rejects_service():
    with pytest.raises(ValueError, match="联邦查询"):
        M.ENGINE.query_sparql(SERVICE_QUERY)
