---
name: advice-review
description: 建议审核工位：人审本体改进建议的读、预检、处置（采纳并写入 / 退回 / 拒绝 / 暂缓）与写后复核。用户要求"审核建议 / 采纳或驳回本体改动 / 看建议详情 / 处理待审建议 / 预检"时使用。智能体只提交草稿，人做落盘决策。
---

# advice-review · 建议审核工位

## 1. 何时用我

用户要处理智能体提交的**本体改进建议**：看有哪些待审、逐条看 diff 与影响面、跑预检、决定采纳并写入 / 退回 / 拒绝 / 暂缓，或确认刚才的改动是否真的落盘。这里不生成建议本身——生成走 MCP `ontology_advice_*`，本工位只负责人侧审核。

## 2. 前置自检

- API 与前端已启动（quickstart 断言链）；审核页在工作台图谱页右栏「改进建议」标签。
- 先 `GET /api/domains/current/advice` 看待审计数与待办；确认当前领域 / 导入态是用户要改的那一份。
- 区分三个动作：**预检**只验证、不写盘；**处置**改变审核状态；**采纳写入**会真正改当前本体并重建引擎。
- 身份口径：写入会记操作者（`human/web` 等），但那是**操作者自报**，不是身份认证；不要把「谁批的」当成已核验事实。

## 3. 标准作业流

### 3.1 读列表与详情

```bash
curl -s http://127.0.0.1:8000/api/domains/current/advice
curl -s http://127.0.0.1:8000/api/domains/current/advice/<proposal_id>

# CLI 只读入口（不依赖服务加 --local；提交与处置仍走界面或 MCP）
.venv/bin/python scripts/ontologyctl.py advice list --review pending --pretty
.venv/bin/python scripts/ontologyctl.py advice show P1 --pretty
```

断言：列表给出待审 / 已落地计数、待办卡与可用动作；详情给出 diff、来源、事件流、最近一次预检与后端下发的可用动作。先读来源与 diff，不要直接点采纳。

### 3.2 跑预检

```bash
curl -s -X POST http://127.0.0.1:8000/api/domains/current/advice/<proposal_id>/preflight
```

断言：预检给出通过 / 失败项与影响面；**预检不写盘**。失败时把具体项反馈给提交方（或选退回并写意见），不要带病采纳。

### 3.3 处置

```bash
curl -s -X POST http://127.0.0.1:8000/api/domains/current/advice/<proposal_id>/disposition \
  -H 'Content-Type: application/json' \
  -d '{"action":"approve_apply","note":"预检通过，按 diff 落盘"}'
```

四个动作与落点：

| 动作 | 结果 | 何时用 |
|---|---|---|
| `approve_apply` | 预检通过 → 写盘 + 备份 + 重建引擎 | diff 正确、影响面可接受 |
| `revise` | 退回草稿，意见沉淀为改进要求 | 方向对但细节要改 |
| `reject` | 拒绝，保留历史 | 不该做 / 与本体方向冲突 |
| `defer` | 只记事件、不改状态 | 需要更多信息或下一轮再定 |

### 3.4 写后复核

- 采纳后重读 `GET /api/ontology/edit-model` 或图谱，确认 diff 真的在活图里。
- 跑 CQ 回归（`POST /api/domains/current/cq/regression/run`），确认没有把已通过的问题打回。
- 需要跨轮跟进时，登记 `open_item_recorded`（`kind=verification / issue / improvement`），关闭时附 `evidence_ref`。

## 4. 授权与安全边界

- **智能体不能自批**：建议创建只走 MCP；采纳 / 退回 / 拒绝 / 暂缓只能由人经 REST / 页面完成。
- **采纳前必须预检**：不要跳过预检直接写盘；写盘失败会回滚，但不应把它当常规路径。
- **导入的本体是只读副本**：只能另存为新工作区（`mode=new`），不能就地改；先确认用户要改的是哪一份。
- **退回意见是下一轮的输入**：写清「哪里不对、期望怎样」，它会沉淀成改进要求，影响智能体后续提议。
- **不做身份背书**：审核记录可追溯但不验证操作者身份；对外汇报时不要表述成「决策人已核验」。

## 5. 验收断言

- 处置后详情的事件流新增一条对应动作，状态与可用动作按后端返回更新。
- `approve_apply` 后活图能看到 diff，`GET /api/ontology/edit-model` 与图谱一致。
- `revise` / `reject` 带说明时，下一条建议的上下文里能看到沉淀出的改进要求。
- `defer` 不改变审核状态，只留事件。
- 采纳后的 CQ 回归结果可复现，失败项有归因入口。

## 6. 常见误区

- 把「预检通过」当成「已经写入」——预检只读，必须再处置。
- 用 `reject` 代替 `revise`——方向对、细节错时应退回重写，保留协作空间。
- 只看 diff 不看来源与影响面——同一条改动可能来自过期上下文。
- 把操作者自报当成权限证明——系统没有凭据校验，权限边界靠流程与审计。
