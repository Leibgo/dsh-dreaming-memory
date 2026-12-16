# dsh-dreaming-memory

本地离线运行的记忆整理插件：电脑空闲时增量回看聊天记录，脱敏后抽取重要信息，写入可读、可版本控制、可人工审核的 `memory.md`，下次对话按需注入上下文。

## 核心定位

- 不训练模型、不改权重、不训练 LoRA。
- 完全本地离线，无账号、无遥测、无云端上传。
- 产物是结构化 `index.json`（唯一真相源）+ `memory.md`（派生视图），可读、可改、可回滚。
- 空闲调度，不干扰正常使用。
- 先做 DeepSeek harness 适配器，接口可扩展到其他 harness。
- 第一版包含：脱敏（输入层 + 输出层兜底）、重要性打分、去重、冲突标记、过期/降权。

## 架构

```text
Chat Log Adapter
  -> Incremental Reader (per-session cursor)
  -> Redactor (输入层脱敏)
  -> Extractor (schema JSON 输出)
  -> Scorer (type → importance 映射 + 纠错信号加权)
  -> Deduper / Conflict Detector
  -> Memory Writer (写 index.json，再 render memory.md)
  -> Memory Store (index.json 为真相源 + memory.md / embeddings.npz / bm25.json 派生)
  -> Retriever / Injector (hybrid: 向量 + BM25 + 重排；可回退 importance top-k)
  -> Evaluator
```

## 数据流关键规则

1. **增量读取**：per-session cursor，不全量扫描。
2. **双层脱敏**：输入层 redactor 处理 Message.content 喂给 extractor；输出层 writer 写入前再扫 content + tags，命中密钥模式拒写并记日志。
3. **受限抽取**：extractor 必须输出符合 `schemas/memory.schema.json` 的 JSON。
4. **打分**：type → 默认 importance 查表 + 纠错信号（"不要/别/记住"）加权 0.1。
5. **去重**：同 type + content 语义相似度 > 阈值则合并，保留最新来源。
6. **冲突处理**：同 type + 相似度 > 0.85 且语义方向相反 → 新条目 `pending_confirmation`，旧条目 `superseded`，人工确认，不静默覆盖。
7. **过期/降权**：todo 完成后过期；低置信度长期未引用降权。
8. **写入**：`index.json` 是唯一真相源，writer 只写 index.json，再调 `render_markdown()` 重建 memory.md。git commit 一次性提交两者。
9. **注入**：有 query 时 hybrid（向量 + BM25 + importance/近因重排）取 top-k；否则回退 importance + type 过滤。不全量注入。
10. **评测**：测试对话集比较"有记忆 vs 无记忆"回答质量。

## MVP 里程碑

- **M1** ✅：适配器读取 DeepSeek harness 聊天记录 + per-session cursor 增量。
- **M2** ✅：脱敏（双层）+ schema 抽取（接 OpenAI 兼容 API）+ 写 `index.json` + 渲染 `memory.md`。
- **M3** ✅：打分、去重、冲突标记、过期降权（代码骨架 + 测试）。
- **M4** ✅：检索注入 + 评测脚本（代码骨架 + 测试）。
- **M5**：空闲调度 + git 回滚 + 文档（运行安全部分已完成）。
- **M6**：开源适配器协议，允许接其他 harness。

## 运行安全与可观测

pipeline 默认会跑到底。以下四项让它在用户喊停、超预算或需要事后复盘时能停下来、查得到：

1. **中断按钮**：UI 提供「停止」。点击后写中断信号文件再 kill 进程，pipeline 在批次边界检查信号，已完成的批次写入并推进 cursor，后续未处理批次不推进 cursor。kill 没生效时信号文件兜底。
2. **审计日志**：每次 run 记录时间、session 数、消息数、批次数、LLM 调用次数、token 数、费用、耗时、是否成功和中断原因，追加到 `store/audit.jsonl`。UI 提供按时间/状态过滤的查询入口。
3. **费用统计**：从 LLM 响应的 usage 字段累计 input/output token，按配置的单价算费用，单次 run 和累计都展示。单价在 config 的 `budget` 段配置（per 1M token）。
4. **熔断机制**：配置费用上限 `budget_limit` 和请求次数上限 `max_requests_per_run`，run 过程中每批累计，已完成的批次写入并推进 cursor，触发阈值后停止后续批次，下次从断点续跑。

## 快速开始

```bash
# 1. 装依赖
pip install pyyaml zstandard numpy
# 可选：本地 Embedding（记忆召回 Tab / services/bge_server.py）
pip install fastapi uvicorn sentence-transformers

# 2. 配置
cp config.example.yaml config.yaml
# 编辑 config.yaml，设 model.provider / base_url / name / api_key_env

# 3. 设 API key（环境变量，不写进配置文件）
export LLM_API_KEY=sk-your-key

# 4. 跑一轮整理
python __main__.py --config config.yaml run --once

# 5. 看结果
cat store/memory.md
python __main__.py --config config.yaml list
```

## 记忆召回（Embedding）

DSH 插件面板有 **「记忆召回」** Tab：

| 部署方式 | 说明 |
|---|---|
| 关闭 | 仅 importance top-k，无需 Embedding |
| 本地内置 BGE | 插件托管 `services/bge_server.py`，一键启停，默认 `bge-small-zh`（Mac Air 友好） |
| 远程 OpenAI 兼容 | 填 base_url / model / api_key，对接自建 TEI 等 |

本地模式首次启动会下载模型；国内可填 HF 镜像（如 `https://hf-mirror.com`）。跑 pipeline 时若为本地模式且服务未起，Host 会尝试自动拉起。

## 支持的 LLM 后端

任何兼容 OpenAI Chat Completions API 的端点：

| provider | base_url 示例 | 说明 |
|---|---|---|
| `deepseek` | `https://api.deepseek.com/v1` | DeepSeek 官方 API |
| `openai` | `https://api.openai.com/v1` | OpenAI 官方 |
| `local` | `http://localhost:11434/v1` | ollama / vLLM / lmdeploy |
| `mock` | — | 不调模型，测试用 |

API key 从环境变量读（`api_key_env` 配置项指定变量名），不硬编码到配置文件。

## 作为 DSH 插件使用

装完插件后，在 DSH 侧边栏打开「记忆整理」面板。

### 环境要求

插件运行时调用系统 `python3` 跑 pipeline，需要本机预先装好：

- **Python ≥ 3.11**（`python3 --version` 确认）
- **pyyaml**、**zstandard**、**numpy**：`pip3 install pyyaml zstandard numpy`
- **（可选）本地 Embedding**：`pip3 install fastapi uvicorn sentence-transformers`

插件不会自动建虚拟环境或装依赖——这两样要用户自己装。没装会报 `ModuleNotFoundError`。本地召回在「记忆召回」Tab 启停服务。

### 配置文件

- 默认用插件目录下的 `config.example.yaml`（开箱即用，但 api_key 是占位）。
- 点「打开配置文件」在 Finder 里打开它，编辑后保存即生效。
- 点「自定义文件路径」可指定别的 yaml 文件作为配置源，确认后自动读取回填到 LLM 配置字段。
- 点「保存配置」会把 UI 上的配置同步写到当前配置文件。

### 密钥安全

- API key 在 UI 上填写后，保存在 DSH patch 配置 + 配置文件里（本机，权限 0600）。
- 不要把 `config.yaml` 提交到 git 仓库（`.gitignore` 已忽略）。

## DSH 会话存储格式

适配器读取 DSH 的本地会话存储，位置：

```
~/.dsh/sessions/<encoded-cwd>/session-<uuid>/session.v4.jsonl.zstd
```

- `<encoded-cwd>`：工作目录的 `/` 替换为 `--`，如 `/Users/foo/proj` → `--Users-foo-proj`
- 文件是 zstd 压缩的 JSONL，每行一个事件
- 事件结构：`{"type": ..., "seq": <int>, "time": <ms epoch>, "data": {...}}`
- 消息事件 type：`user/message`、`assistant/message`、`developer/message`、`tool/call`、`tool/result`
- `seq` 是全局递增序列号，用作 per-session cursor
- cursor 持久化到 `store/dreaming-cursors.json`

## 验收标准

- 不全量扫描，重复运行不重复写入。
- 密钥/密码不入库（输入层 + 输出层双重保证）。
- 冲突不静默覆盖，必须可审。
- `memory.md` 人类可读，git diff 清晰；`index.json` 是真相源，回滚后重新 render。
- 注入不全量塞 prompt。
- 有评测脚本证明记忆提升回答质量。
- 完全离线可运行。
