/**
 * dsh-dreaming-memory Host 插件。
 *
 * 注册三个 HTTP route：
 *   GET  /api/dreaming-config  — 返回当前插件配置
 *   POST /api/dreaming-config  — 写入配置（通过 configEditor，写完 hot reload）
 *   POST /api/dreaming-run     — 触发 pipeline 跑一轮记忆整理
 */

import { spawn } from 'node:child_process';
import { resolve, dirname, isAbsolute } from 'node:path';
import { fileURLToPath } from 'node:url';
import { existsSync, copyFileSync, writeFileSync, readFileSync, mkdirSync, statSync } from 'node:fs';

const __dirname = dirname(fileURLToPath(import.meta.url));
// 插件目录就是 pipeline 根：Python 代码（run_from_config.py/core/adapters）都在这里。
// 打包后 __dirname 是 node_modules/<包名>/，Python 代码随插件一起装。
const PROJECT_ROOT = __dirname;
const ROUTE_RUN = '/api/dreaming-run';
const ROUTE_STOP = '/api/dreaming-stop';
const ROUTE_CONFIG = '/api/dreaming-config';
const ROUTE_PICK = '/api/dreaming-pick';
const ROUTE_OPEN_STORE = '/api/dreaming-open-store';
const ROUTE_OPEN_CONFIG = '/api/dreaming-open-config';
const ROUTE_READ_CONFIG_FILE = '/api/dreaming-read-config-file';
const ROUTE_AUDIT = '/api/dreaming-audit';
const ROUTE_COST = '/api/dreaming-cost';
const ROUTE_EMB_STATUS = '/api/dreaming-embedding-status';
const ROUTE_EMB_START = '/api/dreaming-embedding-start';
const ROUTE_EMB_STOP = '/api/dreaming-embedding-stop';
const ROUTE_EMB_PING = '/api/dreaming-embedding-ping';

export const inject = ['connection'];

// 可编辑的字段白名单：暴露 LLM 相关配置 + 记忆存储路径 + 配置文件路径 + 运行安全（预算熔断）+ Embedding
const EDITABLE_FIELDS = [
  'provider', 'base_url', 'model_name', 'api_key',
  'temperature', 'max_tokens', 'timeout', 'max_retries', 'base_backoff',
  'batch_size', 'max_items_per_run',
  'store_path',
  'config_path',
  // 运行安全：预算熔断
  'budget_limit', 'max_requests_per_run', 'input_price_per_1m', 'output_price_per_1m',
  // Embedding / 记忆召回
  'embedding_mode', 'embedding_model', 'embedding_base_url', 'embedding_api_key',
  'embedding_local_port', 'embedding_hf_endpoint', 'embedding_query_instruction',
];

// 当前正在运行的 pipeline 子进程引用，用于 stop
let currentChild = null;

// 本地 Embedding 子进程托管状态
let embeddingChild = null;
let embeddingState = {
  status: 'stopped', // stopped | starting | running | error
  port: 8765,
  model: 'BAAI/bge-small-zh-v1.5',
  pid: null,
  error: null,
  startedAt: null,
};
let embeddingStderrTail = '';
const EMBEDDING_HEALTH_TIMEOUT_MS = 120000;
const EMBEDDING_HEALTH_POLL_MS = 1000;

export function apply(ctx, rawConfig) {
  const config = rawConfig && typeof rawConfig === 'object' ? rawConfig : {};

  // --- 宿主桌面服务（可选，晚到）---
  // directoryPicker：dsh 的原生文件夹选择器（仅桌面端，远程浏览器没有）
  // sessionController：openWorkspacePath 在文件管理器里打开/定位目录
  // 仿 dsh-engramory：用 ctx.inject 收集，服务可能晚到
  // 包 try 防御：即使 inject 不可用也不中断 apply（路由照常注册）
  const desk = {};
  try {
    for (const service of ['directoryPicker', 'sessionController']) {
      ctx.inject([service], (inner) => {
        inner.effect(() => {
          const current = inner[service];
          desk[service] = current;
          console.log(`[dreaming-memory] desk.${service} =`, typeof current);
          return () => {
            if (desk[service] === current) desk[service] = undefined;
          };
        });
      });
    }
  } catch (e) {
    console.warn('[dreaming-memory] ctx.inject for desk services failed:', e.message);
  }

  // 原生文件夹选择器（仅桌面端 capability.kind === 'native' 时可用）
  function chooserOf() {
    try {
      const capability = desk.directoryPicker?.capability?.();
      return capability?.kind === 'native' && typeof capability.pick === 'function'
        ? capability : undefined;
    } catch {
      return undefined;
    }
  }

  // 把 config_path 解析成绝对路径：
  // - 空/未填：默认插件目录下的 config.example.yaml
  // - ~/ 开头：相对用户 home
  // - 绝对路径：原样
  // - 相对路径：相对插件目录（__dirname）
  function resolveConfigPath(p) {
    const raw = p && p.trim();
    if (!raw) return resolve(__dirname, 'config.example.yaml');
    if (raw.startsWith('~/')) return resolve(process.env.HOME || '~', raw.slice(2));
    if (isAbsolute(raw)) return raw;
    return resolve(__dirname, raw);
  }

  // 确保 config.yaml 存在：从 config_path 解析路径，没有则从 example 复制，再没有则用 patch config 生成。
  function ensureConfigYaml() {
    const live = readConfig();
    const configFile = resolveConfigPath(live.config_path);
    if (existsSync(configFile)) return configFile;
    // 确保父目录存在
    const dir = dirname(configFile);
    try { mkdirSync(dir, { recursive: true }); } catch {}
    // 优先从插件自带的 example 复制（作为模板）
    const exampleFile = resolve(__dirname, 'config.example.yaml');
    if (!existsSync(exampleFile)) {
      // example 也没有，直接用当前 patch config 同步生成
      syncConfigYaml(live);
    } else {
      copyFileSync(exampleFile, configFile);
      console.log('[dreaming-memory] created', configFile, 'from example');
    }
    return configFile;
  }

  // Python 解释器选择：
  // - 优先用插件目录里的 .venv（pyproject 要求 >=3.11 + pyyaml/zstandard/numpy）
  // - .venv 不存在则回退系统 python3（大概率没装 pyyaml，会报 ModuleNotFoundError，
  //   错误信息会透到 UI，提示用户去项目根目录建 venv 装依赖——见 docs/DETAIL.md）
  // venv 不进 npm 包（.npmignore 排除），需要用户在项目根目录手动建。
  const VENV_DIR = resolve(PROJECT_ROOT, '.venv');
  const VENV_PYTHON = resolve(VENV_DIR, 'bin', 'python');
  const VENV_PYTHON_WIN = resolve(VENV_DIR, 'Scripts', 'python.exe');
  const venvPython = existsSync(VENV_PYTHON) ? VENV_PYTHON
    : existsSync(VENV_PYTHON_WIN) ? VENV_PYTHON_WIN : null;

  function embeddingSnapshot() {
    // 仅失败时把日志带回 UI；启动成功不展示 INFO/进度条
    const snap = { ...embeddingState };
    if (embeddingState.status === 'error') {
      snap.stderr_tail = embeddingStderrTail.slice(-800);
    }
    return snap;
  }

  function resolveEmbeddingSettings(live) {
    const mode = live.embedding_mode || 'off';
    const port = parseInt(live.embedding_local_port || '8765', 10) || 8765;
    const model = live.embedding_model || 'BAAI/bge-small-zh-v1.5';
    const baseUrl = live.embedding_base_url
      || (mode === 'local' ? `http://127.0.0.1:${port}/v1` : 'http://127.0.0.1:8765/v1');
    return {
      mode,
      port,
      model,
      baseUrl,
      apiKey: live.embedding_api_key || '',
      hfEndpoint: live.embedding_hf_endpoint || '',
    };
  }

  async function fetchHealth(port) {
    const url = `http://127.0.0.1:${port}/health`;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 2000);
    try {
      const resp = await fetch(url, { signal: ctrl.signal });
      if (!resp.ok) return false;
      const data = await resp.json().catch(() => ({}));
      return !!data.ok;
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  async function waitForEmbeddingHealthy(port, timeoutMs = EMBEDDING_HEALTH_TIMEOUT_MS) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      if (embeddingState.status === 'error' || embeddingState.status === 'stopped') {
        return false;
      }
      if (await fetchHealth(port)) return true;
      await new Promise((r) => setTimeout(r, EMBEDDING_HEALTH_POLL_MS));
    }
    return false;
  }

  async function stopEmbeddingServer() {
    const child = embeddingChild;
    embeddingChild = null;
    if (!child || child.exitCode !== null || child.signalCode !== null) {
      embeddingState = {
        ...embeddingState,
        status: 'stopped',
        pid: null,
        error: null,
      };
      return { ok: true, ...embeddingSnapshot() };
    }
    try {
      child.kill('SIGTERM');
    } catch (e) {
      console.warn('[dreaming-memory] embedding SIGTERM failed:', e.message);
    }
    await new Promise((r) => setTimeout(r, 800));
    if (child.exitCode === null && child.signalCode === null) {
      try { child.kill('SIGKILL'); } catch {}
    }
    embeddingState = {
      ...embeddingState,
      status: 'stopped',
      pid: null,
      error: null,
    };
    return { ok: true, ...embeddingSnapshot() };
  }

  async function startEmbeddingServer(overrides = {}) {
    const live = { ...readConfig(), ...overrides };
    const settings = resolveEmbeddingSettings(live);
    if (settings.mode !== 'local') {
      return {
        ok: false,
        error: 'embedding_mode 不是 local，无法启动内置服务',
        ...embeddingSnapshot(),
      };
    }

    // 已在跑且健康
    if (embeddingChild && embeddingState.status === 'running') {
      if (await fetchHealth(embeddingState.port)) {
        return { ok: true, ...embeddingSnapshot() };
      }
    }
    // 重启干净
    if (embeddingChild) {
      await stopEmbeddingServer();
    }

    const pythonExe = venvPython || 'python3';
    const scriptPath = resolve(PROJECT_ROOT, 'services', 'bge_server.py');
    if (!existsSync(scriptPath)) {
      embeddingState = {
        ...embeddingState,
        status: 'error',
        error: `找不到 ${scriptPath}`,
      };
      return { ok: false, error: embeddingState.error, ...embeddingSnapshot() };
    }

    embeddingStderrTail = '';
    embeddingState = {
      status: 'starting',
      port: settings.port,
      model: settings.model,
      pid: null,
      error: null,
      startedAt: new Date().toISOString(),
    };

    const env = {
      ...process.env,
      BGE_MODEL: settings.model,
      BGE_HOST: '127.0.0.1',
      BGE_PORT: String(settings.port),
    };
    if (settings.hfEndpoint) {
      env.HF_ENDPOINT = settings.hfEndpoint;
    }

    console.log('[dreaming-memory] starting embedding server', settings.model, 'port', settings.port);
    const child = spawn(pythonExe, [scriptPath], {
      cwd: PROJECT_ROOT,
      stdio: ['ignore', 'pipe', 'pipe'],
      env,
    });
    embeddingChild = child;
    embeddingState.pid = child.pid;

    child.stdout.on('data', (d) => {
      const text = d.toString();
      console.log('[dreaming-memory][bge]', text.trim().slice(0, 200));
    });
    child.stderr.on('data', (d) => {
      const text = d.toString();
      embeddingStderrTail = (embeddingStderrTail + text).slice(-4000);
      console.warn('[dreaming-memory][bge]', text.trim().slice(0, 300));
    });
    child.on('exit', (code, signal) => {
      if (embeddingChild === child) embeddingChild = null;
      if (embeddingState.status === 'starting' || embeddingState.status === 'running') {
        const hint = embeddingStderrTail.includes('sentence_transformers') || embeddingStderrTail.includes('fastapi')
          ? '缺少 Embedding 依赖：.venv/bin/pip install fastapi uvicorn sentence-transformers'
          : null;
        embeddingState = {
          ...embeddingState,
          status: 'error',
          pid: null,
          error: hint || `embedding 进程退出 code=${code} signal=${signal}`,
        };
      } else {
        embeddingState = { ...embeddingState, status: 'stopped', pid: null };
      }
    });
    child.on('error', (err) => {
      if (embeddingChild === child) embeddingChild = null;
      embeddingState = {
        ...embeddingState,
        status: 'error',
        pid: null,
        error: err.message,
      };
    });

    const healthy = await waitForEmbeddingHealthy(settings.port);
    if (!healthy) {
      const err = embeddingState.error
        || (embeddingStderrTail.slice(-500) || '启动超时：模型下载或依赖安装可能较慢');
      embeddingState = { ...embeddingState, status: 'error', error: err };
      try { if (embeddingChild === child) await stopEmbeddingServer(); } catch {}
      return { ok: false, error: err, ...embeddingSnapshot() };
    }

    embeddingStderrTail = '';
    embeddingState = {
      ...embeddingState,
      status: 'running',
      error: null,
      port: settings.port,
      model: settings.model,
    };
    return { ok: true, ...embeddingSnapshot() };
  }

  async function ensureEmbeddingRunning() {
    const live = readConfig();
    const settings = resolveEmbeddingSettings(live);
    if (settings.mode !== 'local') {
      return { ok: true, skipped: true, reason: `mode=${settings.mode}` };
    }
    if (embeddingState.status === 'running' && await fetchHealth(embeddingState.port)) {
      return { ok: true, ...embeddingSnapshot() };
    }
    return startEmbeddingServer();
  }

  async function pingEmbedding() {
    const live = readConfig();
    const settings = resolveEmbeddingSettings(live);
    if (settings.mode === 'off') {
      return { ok: false, error: 'embedding 已关闭' };
    }
    const url = `${settings.baseUrl.replace(/\/$/, '')}/embeddings`;
    const headers = { 'Content-Type': 'application/json' };
    if (settings.apiKey) headers.Authorization = `Bearer ${settings.apiKey}`;
    try {
      const resp = await fetch(url, {
        method: 'POST',
        headers,
        body: JSON.stringify({ model: settings.model, input: 'ping' }),
      });
      const text = await resp.text();
      if (!resp.ok) {
        return { ok: false, error: `HTTP ${resp.status}: ${text.slice(0, 200)}` };
      }
      const data = JSON.parse(text);
      const dim = data?.data?.[0]?.embedding?.length;
      return { ok: true, dim, model: data.model || settings.model, base_url: settings.baseUrl };
    } catch (e) {
      return { ok: false, error: e.message };
    }
  }

  async function runOnce() {
    // config.yaml 是唯一配置源：UI 保存时同步写它，运行时直接读它。
    const configFile = ensureConfigYaml();
    // venv 不存在就回退系统 python3，大概率没装 pyyaml，报错会透到 UI 提示用户装依赖。
    const pythonExe = venvPython || 'python3';
    if (!venvPython) {
      console.warn('[dreaming-memory] .venv 未找到，回退系统 python3。' +
        '若报 ModuleNotFoundError，请在插件目录执行：python -m venv .venv && .venv/bin/pip install pyyaml zstandard numpy');
    }
    const scriptPath = resolve(PROJECT_ROOT, 'run_from_config.py');

    // local embedding：跑前尽量拉起服务（失败不阻断 pipeline）
    let embeddingEnsure = null;
    try {
      embeddingEnsure = await ensureEmbeddingRunning();
      if (embeddingEnsure && embeddingEnsure.ok === false) {
        console.warn('[dreaming-memory] ensure embedding failed:', embeddingEnsure.error);
      }
    } catch (e) {
      embeddingEnsure = { ok: false, error: e.message };
      console.warn('[dreaming-memory] ensure embedding error:', e.message);
    }

    // 清理上次可能残留的中断信号文件
    const live = readConfig();
    const storePath = live.store_path || config.store_path || './store';
    const storeAbs = isAbsolute(storePath) ? storePath : resolve(PROJECT_ROOT, storePath);
    const interruptFile = resolve(storeAbs, '.interrupt');
    try { if (existsSync(interruptFile)) { import('node:fs').then(fs => fs.unlinkSync(interruptFile)); } } catch {}

    console.log('[dreaming-memory] starting pipeline run, config:', configFile);

    return new Promise((resolvePromise) => {
      const child = spawn(pythonExe, [scriptPath, configFile], {
        cwd: PROJECT_ROOT,
        stdio: ['pipe', 'pipe', 'pipe'],
        env: { ...process.env },
      });
      currentChild = child;

      let stdout = '';
      let stderr = '';

      child.stdout.on('data', (d) => { stdout += d.toString(); });
      child.stderr.on('data', (d) => { stderr += d.toString(); });
      child.stdin.end(); // 不写 stdin，配置走 argv

      child.on('close', (code) => {
        currentChild = null;
        const ok = code === 0;
        console.log(ok ? '[dreaming-memory] pipeline run completed'
          : `[dreaming-memory] pipeline run failed (exit ${code})`);
        if (stderr) console.warn('[dreaming-memory] ' + stderr.slice(0, 500));
        // stdout 最后一行是结果 JSON
        const lastLine = stdout.trim().split('\n').pop();
        resolvePromise({
          ok, stdout: lastLine, stderr, exitCode: code,
          embedding_ensure: embeddingEnsure,
        });
      });

      child.on('error', (err) => {
        currentChild = null;
        console.error('[dreaming-memory] failed to spawn python:', err.message);
        resolvePromise({
          ok: false, stdout: '', stderr: err.message, exitCode: -1,
          embedding_ensure: embeddingEnsure,
        });
      });
    });
  }

  // --- 中断正在运行的 pipeline ---
  // 分三步：写中断信号文件 → SIGTERM → 超时 SIGKILL。
  // pipeline 在批次边界检查信号文件，Python 侧的 SIGTERM handler 只记日志不退出，
  // 让当前批次跑完再自己停，避免在 index.json 写到一半时被砍。
  // 超时兜底：如果卡在 LLM 调用里迟迟到不了边界，再 SIGKILL。
  const STOP_GRACE_MS = 10000;

  async function stopRun() {
    const stopped = { signal_written: false, killed: false, forced: false };

    // 1. 写中断信号文件到 store 目录
    const live = readConfig();
    const storePath = live.store_path || config.store_path || './store';
    const storeAbs = isAbsolute(storePath) ? storePath : resolve(PROJECT_ROOT, storePath);
    const interruptFile = resolve(storeAbs, '.interrupt');
    try {
      mkdirSync(storeAbs, { recursive: true });
      writeFileSync(interruptFile, String(process.pid), { mode: 0o600 });
      stopped.signal_written = true;
      console.log('[dreaming-memory] interrupt signal written:', interruptFile);
    } catch (e) {
      console.warn('[dreaming-memory] failed to write interrupt signal:', e.message);
    }

    const child = currentChild;
    if (!child || child.exitCode !== null || child.signalCode !== null) {
      console.log('[dreaming-memory] no running pipeline to stop');
      return stopped;
    }

    // 2. SIGTERM：Python handler 捕获后不退出，等批次边界检查信号文件
    try {
      child.kill('SIGTERM');
      stopped.killed = true;
      console.log('[dreaming-memory] sent SIGTERM to pipeline child pid:', child.pid);
    } catch (e) {
      console.warn('[dreaming-memory] failed to send SIGTERM:', e.message);
    }

    // 3. 等它自己退；STOP_GRACE_MS 后还活着就 SIGKILL
    await new Promise((resolve) => {
      let settled = false;
      const finish = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve();
      };
      const timer = setTimeout(() => {
        if (child.exitCode === null && child.signalCode === null) {
          try {
            child.kill('SIGKILL');
            stopped.forced = true;
            console.log('[dreaming-memory] SIGKILL after grace period:', child.pid);
          } catch {}
        }
        finish();
      }, STOP_GRACE_MS);
      child.once('exit', finish);
    });

    return stopped;
  }

  // --- 审计日志查询 / 费用统计 ---
  // 直接读 store/audit.jsonl，不调 Python（避免依赖 venv）
  function readAuditLog() {
    const live = readConfig();
    const storePath = live.store_path || config.store_path || './store';
    const storeAbs = isAbsolute(storePath) ? storePath : resolve(PROJECT_ROOT, storePath);
    const auditFile = resolve(storeAbs, 'audit.jsonl');
    if (!existsSync(auditFile)) return [];
    const text = readFileSync(auditFile, 'utf-8');
    const records = [];
    for (const line of text.split('\n')) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      try { records.push(JSON.parse(trimmed)); } catch {}
    }
    return records;
  }

  // 审计记录落盘统一存 UTC（ISO + Z），排序和跨时区比较都稳定。
  // 查询/统计返回前转成本地时间的 ISO 字符串（带偏移，如 +08:00），
  // 调用方拿到后不用再自己换算。
  function toLocalIso(value) {
    if (!value) return value;
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return value;
    const pad = (n) => String(n).padStart(2, '0');
    const offset = -d.getTimezoneOffset();
    const sign = offset >= 0 ? '+' : '-';
    const abs = Math.abs(offset);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
      + `T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
      + `${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
  }

  function withLocalTimes(records) {
    return records.map((r) => ({
      ...r,
      started_at: toLocalIso(r.started_at),
      finished_at: toLocalIso(r.finished_at),
    }));
  }

  // --- 配置读写 ---
  // configEditor 通过 ctx.get('configEditor') 拿。
  // entry 不能直接用 ctx.fiber.entry——configEditor.entries() 过滤的是
  // parent fiber entry id === 'include' 的 loader entry。要从 entries() 里
  // 按 name 找到当前插件的 entry。
  function getEditor() {
    const editor = ctx.get('configEditor');
    if (!editor) return null;
    // 按 name 匹配当前插件的 entry
    const entries = editor.entries();
    const entry = entries.find(e => e.options?.name === '@local/dreaming-memory');
    if (!entry) return null;
    return { entry, editor };
  }

  function readConfig() {
    // 优先从 configEditor 的 entry 读（最新值），fallback 到闭包 config
    const editor = ctx.get('configEditor');
    let live = config;
    if (editor) {
      const entry = editor.entries().find(e => e.options?.name === '@local/dreaming-memory');
      if (entry?.options?.config) live = entry.options.config;
    }
    const picked = {};
    for (const key of EDITABLE_FIELDS) {
      if (key in live) picked[key] = live[key];
    }
    return picked;
  }

  // 把 UI 保存的配置同步写到 config.yaml
  // 可编辑字段用 fresh 值；不可编辑字段从现有 config.yaml 保留（没有则用默认）。
  // 这样 UI 改的配置既写进 DSH patch，也落到 config.yaml 文件。
  function syncConfigYaml(fresh) {
    // 写到用户配置的 config_path（默认 ~/dreaming-memory/config.yaml），
    // 不写插件目录，升级插件不丢用户配置。
    const configFile = resolveConfigPath(fresh.config_path);
    // 确保父目录存在
    try { mkdirSync(dirname(configFile), { recursive: true }); } catch {}
    // 重写策略：固定模板 + fresh 值，保证 UI 字段始终同步。
    const v = (k, d) => fresh[k] !== undefined && fresh[k] !== '' ? fresh[k] : d;
    const yaml =
      '# dsh-dreaming-memory 配置\n' +
      '# 由 DSH 插件 UI 保存时自动同步生成。手动编辑后请勿与 UI 冲突。\n\n' +
      'adapter: deepseek_harness\n' +
      'adapter_config:\n' +
      '  dsh_home: ~/.dsh\n' +
      '  state_dir: ./store\n\n' +
      `store_path: ${v('store_path', './store')}\n\n` +
      'model:\n' +
      `  provider: ${v('provider', 'deepseek')}\n` +
      `  base_url: ${v('base_url', 'https://api.deepseek.com/v1')}\n` +
      `  name: ${v('model_name', 'deepseek-chat')}\n` +
      `  api_key: "${v('api_key', '')}"\n` +
      `  temperature: ${v('temperature', 0.0)}\n` +
      `  max_tokens: ${v('max_tokens', 4096)}\n` +
      `  timeout: ${v('timeout', 60)}\n` +
      `  max_retries: ${v('max_retries', 5)}\n` +
      `  base_backoff: ${v('base_backoff', 2.0)}\n\n` +
      'extraction:\n' +
      `  schema: schemas/memory.schema.json\n` +
      `  max_items_per_run: ${v('max_items_per_run', 200)}\n` +
      `  batch_size: ${v('batch_size', 5)}\n\n` +
      'redaction:\n' +
      '  enabled: true\n' +
      '  patterns: [api_key, password, token, private_key, cookie, phone_cn, id_card_cn, aws_key, github_token, jwt]\n\n' +
      '# 运行安全：预算熔断\n' +
      'budget:\n' +
      `  budget_limit: ${v('budget_limit', '')}            # 单次 run 费用上限（货币，如 1.0=1 美元）。空=不限\n` +
      `  max_requests_per_run: ${v('max_requests_per_run', '')}   # 单次 run LLM 请求次数上限。空=不限\n` +
      `  input_price_per_1m: ${v('input_price_per_1m', 0.0)}      # 输入 token 单价 / 1M\n` +
      `  output_price_per_1m: ${v('output_price_per_1m', 0.0)}     # 输出 token 单价 / 1M\n\n` +
      '# Embedding / 记忆召回\n' +
      (() => {
        const mode = v('embedding_mode', 'off');
        const enabled = mode !== 'off';
        const port = v('embedding_local_port', 8765);
        const localUrl = `http://127.0.0.1:${port}/v1`;
        const baseUrl = mode === 'local'
          ? localUrl
          : v('embedding_base_url', localUrl);
        const qi = v('embedding_query_instruction', true);
        const qiVal = qi === false || qi === 'false' || qi === 0 || qi === '0' ? 'false' : 'true';
        return (
          'embedding:\n' +
          `  enabled: ${enabled}\n` +
          `  mode: ${mode}\n` +
          `  base_url: ${baseUrl}\n` +
          `  model: ${v('embedding_model', 'BAAI/bge-small-zh-v1.5')}\n` +
          `  api_key: "${v('embedding_api_key', '')}"\n` +
          '  api_key_env: EMBEDDING_API_KEY\n' +
          '  timeout: 30\n' +
          '  batch_size: 32\n' +
          `  query_instruction: ${qiVal}\n` +
          `  local_port: ${port}\n` +
          `  hf_endpoint: "${v('embedding_hf_endpoint', '')}"\n`
        );
      })();
    writeFileSync(configFile, yaml, { mode: 0o600 });
    console.log('[dreaming-memory] synced config.yaml');
  }

  async function writeConfig(updates) {
    const handle = getEditor();
    if (!handle) throw new Error('configEditor 不可用，无法保存配置');
    const { entry, editor } = handle;
    // editor.edit 的 change 函数：(current, inherited) => next
    // current 是当前 entry 的 config（含所有字段），next 是完整的新 config
    await editor.edit(entry, (current) => {
      const next = { ...current };
      for (const key of EDITABLE_FIELDS) {
        if (key in updates) {
          // 数字字段转类型
          if (['temperature', 'base_backoff', 'budget_limit', 'input_price_per_1m', 'output_price_per_1m'].includes(key)) {
            const parsed = parseFloat(updates[key]);
            // budget_limit / max_requests_per_run 允许空字符串=不限
            next[key] = (updates[key] === '' || updates[key] === null) ? '' : (isNaN(parsed) ? updates[key] : parsed);
          } else if (['max_tokens', 'timeout', 'max_retries', 'batch_size', 'max_items_per_run', 'max_requests_per_run', 'embedding_local_port'].includes(key)) {
            const parsed = parseInt(updates[key], 10);
            next[key] = (updates[key] === '' || updates[key] === null) ? '' : (isNaN(parsed) ? updates[key] : parsed);
          } else if (key === 'embedding_query_instruction') {
            next[key] = updates[key] === true || updates[key] === 'true' || updates[key] === 1 || updates[key] === '1';
          } else {
            next[key] = updates[key];
          }
        }
      }
      return next;
    });
    // editor.edit 完成后 entry.options.config 已更新，从这里读最新值
    const fresh = entry.options?.config ?? {};
    const picked = {};
    for (const key of EDITABLE_FIELDS) {
      if (key in fresh) picked[key] = fresh[key];
    }
    // 同步写 config.yaml，让文件和 UI 保持一致
    try { syncConfigYaml(fresh); } catch (e) {
      console.warn('[dreaming-memory] syncConfigYaml failed:', e.message);
    }
    return picked;
  }

  // --- 路由注册 ---
  // DSH 对同一个 path 只能注册一次（refuses a second），
  // GET/POST 同 path 要合并成 methods:['GET','POST']，在 handler 里按 method 分流。
  // 仿 dsh-engramory 的 settingsRoute 写法。
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_CONFIG,
      methods: ['GET', 'POST'],
      requestBody: 'buffered',
      fetch: async (req) => {
        try {
          if (req.method === 'POST') {
            const body = await req.json().catch(() => ({}));
            const saved = await writeConfig(body);
            return Response.json({ ok: true, config: saved });
          }
          // GET
          return Response.json({ ok: true, config: readConfig() });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: config route'
  );

  // --- Embedding 状态 / 启停 / 探测 ---
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_EMB_STATUS,
      methods: ['GET', 'POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          // 进程在但可能已挂：刷新 running 健康态
          if (embeddingChild && embeddingState.status === 'running') {
            const ok = await fetchHealth(embeddingState.port);
            if (!ok) {
              embeddingState = {
                ...embeddingState,
                status: 'error',
                error: '进程仍在但 /health 不可达',
              };
            }
          }
          return Response.json({ ok: true, ...embeddingSnapshot() });
        } catch (e) {
          return Response.json({ ok: false, error: e.message, ...embeddingSnapshot() });
        }
      },
    }),
    'dreaming-memory: embedding status route'
  );

  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_EMB_START,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async (req) => {
        try {
          const body = await req.json().catch(() => ({}));
          const result = await startEmbeddingServer(body || {});
          return Response.json(result);
        } catch (e) {
          return Response.json({ ok: false, error: e.message, ...embeddingSnapshot() });
        }
      },
    }),
    'dreaming-memory: embedding start route'
  );

  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_EMB_STOP,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          const result = await stopEmbeddingServer();
          return Response.json(result);
        } catch (e) {
          return Response.json({ ok: false, error: e.message, ...embeddingSnapshot() });
        }
      },
    }),
    'dreaming-memory: embedding stop route'
  );

  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_EMB_PING,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          const result = await pingEmbedding();
          return Response.json(result);
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: embedding ping route'
  );

  // --- pipeline 运行 ---
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_RUN,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          if (currentChild) {
            return Response.json({ ok: false, error: 'a pipeline run is already in progress' });
          }
          const result = await runOnce();
          return Response.json(result);
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: run route'
  );

  // --- 中断正在运行的 pipeline ---
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_STOP,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          const stopped = await stopRun();
          return Response.json({ ok: true, ...stopped });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: stop route'
  );

  // --- 审计日志查询 ---
  // GET 参数：status=success|failed|aborted, since=ISO, until=ISO, limit=N
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_AUDIT,
      methods: ['GET'],
      requestBody: 'buffered',
      fetch: async (req) => {
        try {
          const url = new URL(req.url, 'http://localhost');
          const status = url.searchParams.get('status') || undefined;
          const since = url.searchParams.get('since') || undefined;
          const until = url.searchParams.get('until') || undefined;
          const limit = parseInt(url.searchParams.get('limit') || '50', 10);

          let records = readAuditLog();

          // status 过滤
          if (status) {
            records = records.filter(r => {
              if (status === 'success') return r.success === true;
              if (status === 'failed') return r.success === false;
              if (status === 'aborted') return !!r.aborted_reason;
              return true;
            });
          }
          // 时间过滤
          if (since) records = records.filter(r => (r.started_at || '') >= since);
          if (until) records = records.filter(r => (r.started_at || '') <= until);

          // 按时间倒序
          records.sort((a, b) => (b.started_at || '').localeCompare(a.started_at || ''));
          records = records.slice(0, limit || 50);

          return Response.json({ ok: true, records: withLocalTimes(records), count: records.length });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: audit route'
  );

  // --- 费用统计 ---
  // GET 参数：limit=N（统计最近 N 次 run，默认 50）
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_COST,
      methods: ['GET'],
      requestBody: 'buffered',
      fetch: async (req) => {
        try {
          const url = new URL(req.url, 'http://localhost');
          const limit = parseInt(url.searchParams.get('limit') || '50', 10);
          let records = readAuditLog();
          records.sort((a, b) => (b.started_at || '').localeCompare(a.started_at || ''));
          records = records.slice(0, limit || 50);

          const total_cost = records.reduce((s, r) => s + (r.cost || 0), 0);
          const total_tokens = records.reduce((s, r) => s + (r.total_tokens || 0), 0);
          const total_llm_calls = records.reduce((s, r) => s + (r.llm_calls || 0), 0);
          const success_count = records.filter(r => r.success === true).length;
          const failed_count = records.filter(r => r.success === false).length;
          const aborted_count = records.filter(r => !!r.aborted_reason).length;

          const stats = {
            run_count: records.length,
            total_cost: Math.round(total_cost * 1e6) / 1e6,
            total_tokens,
            total_llm_calls,
            success_count,
            failed_count,
            aborted_count,
            avg_cost: records.length ? Math.round(total_cost / records.length * 1e6) / 1e6 : 0,
            avg_tokens: records.length ? Math.floor(total_tokens / records.length) : 0,
          };
          return Response.json({ ok: true, stats, recent_runs: withLocalTimes(records) });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: cost route'
  );

  // --- 选文件夹（原生目录选择器）---
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_PICK,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async (req) => {
        try {
          const chooser = chooserOf();
          if (!chooser) return Response.json({ ok: false, error: 'unavailable' });
          const abort = new AbortController();
          const timer = setTimeout(() => abort.abort(), 600000);
          const gone = () => abort.abort();
          req.signal?.addEventListener?.('abort', gone);
          try {
            const chosen = await chooser.pick(abort.signal);
            if (chosen === null) return Response.json({ ok: true, cancelled: true });
            if (typeof chosen !== 'string' || !isAbsolute(chosen)) {
              return Response.json({ ok: false, error: 'failed' });
            }
            return Response.json({ ok: true, path: chosen });
          } finally {
            clearTimeout(timer);
            req.signal?.removeEventListener?.('abort', gone);
          }
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: pick folder route'
  );

  // --- 打开当前记忆文件夹 ---
  // 用系统命令在文件管理器里 reveal 路径（显示包含它的父目录并选中）：
  // macOS: open -R（reveal in Finder），Windows: explorer /select,，Linux: xdg-open 父目录
  function openInFileManager(absPath) {
    const isDir = existsSync(absPath) && statSync(absPath).isDirectory();
    let cmd, args;
    if (process.platform === 'win32') {
      cmd = 'explorer';
      args = isDir ? [absPath] : ['/select,', absPath];
    } else if (process.platform === 'darwin') {
      cmd = 'open';
      args = ['-R', absPath]; // -R 对目录和文件都 reveal（选中在父目录里）
    } else {
      // Linux：xdg-open 父目录（xdg-open 对目录直接打开，对文件用父目录）
      cmd = 'xdg-open';
      args = [isDir ? absPath : dirname(absPath)];
    }
    return new Promise((resolveP, rejectP) => {
      const child = spawn(cmd, args, { stdio: ['ignore', 'pipe', 'pipe'] });
      let stderr = '';
      child.stderr?.on('data', (d) => { stderr += d.toString(); });
      child.on('error', (err) => rejectP(new Error(`${cmd} failed: ${err.message}`)));
      child.on('close', (code) => {
        if (code === 0) resolveP();
        else rejectP(new Error(`${cmd} exit ${code}: ${stderr.slice(0, 200)}`));
      });
    });
  }

  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_OPEN_STORE,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          const live = readConfig();
          const storePath = live.store_path || config.store_path || './store';
          const abs = isAbsolute(storePath)
            ? storePath
            : resolve(PROJECT_ROOT, storePath);
          // 目录不存在则创建
          try { mkdirSync(abs, { recursive: true }); } catch {}
          await openInFileManager(abs);
          return Response.json({ ok: true, path: abs });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: open store route'
  );

  // --- 打开配置文件（config.yaml）---
  // 路径用 patch 里的 config_path（用户选的目录），不存在则从插件自带 example 复制创建。
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_OPEN_CONFIG,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async () => {
        try {
          const live = readConfig();
          const configFile = resolveConfigPath(live.config_path);
          // 不存在则创建：从插件自带的 config.example.yaml 复制
          if (!existsSync(configFile)) {
            try { mkdirSync(dirname(configFile), { recursive: true }); } catch {}
            const exampleFile = resolve(__dirname, 'config.example.yaml');
            if (existsSync(exampleFile)) {
              copyFileSync(exampleFile, configFile);
            } else {
              syncConfigYaml(live);
            }
            console.log('[dreaming-memory] created', configFile);
          }
          await openInFileManager(configFile);
          return Response.json({ ok: true, path: configFile });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: open config route'
  );

  // --- 读取用户指定的配置文件（yaml）并提取 LLM 字段 ---
  // POST body: { path } —— 用户在输入框填的文件路径
  // 返回该 yaml 里的 LLM 相关字段，供前端回填到配置输入框。
  // 用 Node 正则提取，不依赖 python（避免系统 python3 没装 pyyaml）。
  ctx.effect(() =>
    ctx.connection.fetch.register({
      path: ROUTE_READ_CONFIG_FILE,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: async (req) => {
        try {
          const body = await req.json().catch(() => ({}));
          const rawPath = body.path;
          if (typeof rawPath !== 'string' || !rawPath.trim()) {
            return Response.json({ ok: false, error: 'path required' });
          }
          const abs = resolveConfigPath(rawPath);
          if (!existsSync(abs)) {
            return Response.json({ ok: false, error: 'file not found: ' + abs });
          }
          const text = readFileSync(abs, 'utf-8');
          // 正则提取 model 段下的字段 + store_path + extraction 段
          const pick = (key, section) => {
            // section 限定的缩进块内找 `key: value`
            const re = new RegExp(`(?:^|\\n)${section}\\n([\\s\\S]*?)(?=\\n\\S|$)`);
            const block = re.exec(text);
            const src = section ? (block ? block[1] : '') : text;
            const kv = new RegExp(`^\\s*${key}:\\s*(.+)$`, 'm').exec(src);
            if (!kv) return undefined;
            let v = kv[1].trim();
            // 去掉行内注释
            v = v.replace(/#.*$/, '').trim();
            // 去引号
            if ((v.startsWith('"') && v.endsWith('"')) || (v.startsWith("'") && v.endsWith("'"))) {
              v = v.slice(1, -1);
            }
            return v;
          };
          const num = (k, section, dflt) => {
            const v = pick(k, section);
            const n = v !== undefined ? parseFloat(v) : NaN;
            return isNaN(n) ? dflt : n;
          };
          const config = {
            provider: pick('provider', 'model:') || 'deepseek',
            base_url: pick('base_url', 'model:') || '',
            model_name: pick('name', 'model:') || '',
            api_key: pick('api_key', 'model:') || '',
            temperature: num('temperature', 'model:', 0.0),
            max_tokens: num('max_tokens', 'model:', 4096),
            timeout: num('timeout', 'model:', 60),
            max_retries: num('max_retries', 'model:', 5),
            base_backoff: num('base_backoff', 'model:', 2.0),
            batch_size: num('batch_size', 'extraction:', 5),
            max_items_per_run: num('max_items_per_run', 'extraction:', 200),
            store_path: pick('store_path', '') || './store',
            // 运行安全字段（从 budget 段提取）
            budget_limit: pick('budget_limit', 'budget:') || '',
            max_requests_per_run: pick('max_requests_per_run', 'budget:') || '',
            input_price_per_1m: num('input_price_per_1m', 'budget:', 0.0),
            output_price_per_1m: num('output_price_per_1m', 'budget:', 0.0),
            // Embedding
            embedding_mode: pick('mode', 'embedding:') || 'off',
            embedding_model: pick('model', 'embedding:') || 'BAAI/bge-small-zh-v1.5',
            embedding_base_url: pick('base_url', 'embedding:') || '',
            embedding_api_key: pick('api_key', 'embedding:') || '',
            embedding_local_port: num('local_port', 'embedding:', 8765),
            embedding_hf_endpoint: pick('hf_endpoint', 'embedding:') || '',
            embedding_query_instruction: (() => {
              const v = pick('query_instruction', 'embedding:');
              if (v === undefined || v === '') return true;
              return !(v === 'false' || v === '0');
            })(),
          };
          return Response.json({ ok: true, config, path: abs });
        } catch (e) {
          return Response.json({ ok: false, error: e.message });
        }
      },
    }),
    'dreaming-memory: read config file route'
  );

  console.log('[dreaming-memory] host plugin active, routes:', ROUTE_CONFIG, ROUTE_RUN, ROUTE_STOP, ROUTE_EMB_STATUS, ROUTE_EMB_START, ROUTE_EMB_STOP, ROUTE_EMB_PING, ROUTE_PICK, ROUTE_OPEN_STORE, ROUTE_OPEN_CONFIG, ROUTE_READ_CONFIG_FILE, ROUTE_AUDIT, ROUTE_COST);

  return () => {
    console.log('[dreaming-memory] host plugin unloaded');
    try {
      if (embeddingChild) {
        embeddingChild.kill('SIGTERM');
        embeddingChild = null;
      }
    } catch (e) {
      console.warn('[dreaming-memory] failed to stop embedding on unload:', e.message);
    }
  };
}
