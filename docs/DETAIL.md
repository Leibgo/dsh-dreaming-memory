# Dreaming memory

从 DSH 本地会话日志离线抽取长期记忆，写入 `index.json` + `memory.md`。

## 工作原理

1. 读 `~/.dsh/sessions/` 下的 zstd 压缩 JSONL 会话日志。
2. 按 cursor 增量读取新消息，分批调 LLM 抽取值得记忆的信息；每批最多保留一条最重要的记忆，一次请求最多产出一条。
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

## 依赖安装

Pipeline 用 Python 跑，需要 Python 3.11+ 和依赖包：`pyyaml`、`zstandard`、`numpy`。
插件包里不带 venv，需要在**插件目录**（`node_modules/@local/dreaming-memory/`）手动建一次：

**macOS / Linux**

```bash
cd <插件目录>
python3.11 -m venv .venv
.venv/bin/pip install pyyaml zstandard numpy
# 可选：本地 Embedding（记忆召回）
.venv/bin/pip install fastapi uvicorn sentence-transformers
```

如果系统没有 3.11，先装：macOS `brew install python@3.11`，Linux 用发行版包管理器装 `python3.11`。

**Windows（PowerShell）**

```powershell
cd <插件目录>
py -3.11 -m venv .venv
.venv\Scripts\pip install pyyaml zstandard numpy
.venv\Scripts\pip install fastapi uvicorn sentence-transformers
```

`py -3.11` 是 Python launcher 的写法。没装 launcher 就用完整路径 `C:\Path\To\Python311\python.exe`。

装完后回「记忆整理」面板点「立即运行」即可。如果还是报 `ModuleNotFoundError: No module named 'yaml'`，说明 `.venv` 建错目录了——必须在插件目录下，和 `run_from_config.py` 同级。

## 记忆召回 Tab

在面板切到 **「记忆召回」**：

1. 选部署方式：关闭 / 本地内置 BGE / 远程 OpenAI 兼容
2. 选模型（本地默认 `BAAI/bge-small-zh-v1.5`，适合 Mac Air）
3. **保存配置** → **启动服务**（本地）或 **检测连通**（远程）
4. 状态条显示：未启动 / 启动中 / 运行中 / 失败

本地服务脚本是插件内的 `services/bge_server.py`，默认端口 `8765`。首次启动会下载模型，可在 Tab 填 HF 镜像（如 `https://hf-mirror.com`）。

## 限制

- 只读 DSH 本地会话存储，不碰对话流。
- API Key 存在插件 Config 里，没有加密。更高安全要求请改走 credentials。
- 需要 Python 3.11+ 和 pyyaml/zstandard/numpy，手动安装见上节。
- 本地 Embedding 依赖为可选；不装则只能用「关闭」或「远程」。
