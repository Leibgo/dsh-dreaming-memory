# Dreaming memory

从 DSH 本地会话日志离线抽取长期记忆，写入 `index.json` + `memory.md`。

## 工作原理

1. 读 `~/.dsh/sessions/` 下的 zstd 压缩 JSONL 会话日志。
2. 按 cursor 增量读取新消息，分批调 LLM 抽取值得记忆的信息。
3. 抽取结果经脱敏、去重、冲突检测后写入 `index.json`。
4. 渲染人类可读的 `memory.md`。

## 配置

在侧边栏「记忆整理」面板里直接填写：

- **Provider**: LLM 服务商（deepseek / openai_compatible / local / mock）
- **Base URL**: API 端点
- **Model**: 模型名
- **API Key**: 存在插件配置里，不走环境变量
- **Batch Size**: 每批喂给模型的消息数（默认 5）
- **Max Retries**: 429 限流时退避重试次数（默认 5）

点「保存配置」后插件自动重载。也可在 Plugins 页面的 patch 里手编 YAML。

## 使用

填好配置后点「立即运行」触发一轮整理。429 限流会自动退避重试，重试耗尽终止运行，不推进 cursor，下次重跑从断点继续。

## 限制

- 只读 DSH 本地会话存储，不碰对话流。
- API Key 存在插件 Config 里，没有加密。更高安全要求请改走 credentials。
- 需要 `.venv` 里的 Python 和依赖（pyyaml、zstandard）。
