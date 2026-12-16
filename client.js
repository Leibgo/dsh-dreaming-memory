/**
 * dsh-dreaming-memory Client 插件。
 *
 * 在 DSH 设置面板注册一个配置页面，点「立即运行」按钮触发 Python pipeline
 * 跑一轮记忆整理，显示结果。侧边栏注册一个带图标的 tab 入口。
 *
 * 样式全部走宿主 theme token（--dsw-alias-* / --dsw-radius-*），
 * 不引外部 UI 库，不写死颜色值。
 */

window.__ModuleLoader__.load({
  id: '@local/dreaming-memory',
  factory(require) {
    const React = require('react');
    const h = React.createElement;

    // --- 内嵌 i18n 字典 ---
    // 不依赖宿主 locale 服务，根据 navigator.language 选语言。
    const ZH = navigator.language.startsWith('zh');
    const t = ZH
      ? {
          title: '记忆整理',
          desc: '从 DSH 会话日志离线抽取长期记忆，点下面按钮触发一轮整理。',
          run: '立即运行',
          running: '运行中…',
          stop: '停止',
          stopping: '停止中…',
          stopped: '已中断',
          done: '✓ 完成',
          failed: '✗ 失败',
          resultTitle: '运行结果',
          errorTitle: '错误',
          depHintTitle: '缺少 Python 依赖',
          depHintBody: 'Pipeline 需要 pyyaml、zstandard 和 numpy；本地召回另需 fastapi uvicorn sentence-transformers。在插件目录（run_from_config.py 所在目录）执行：',
          // 运行安全
          safetyTitle: '运行安全',
          safetyDesc: '预算熔断和请求次数上限，run 过程中实时累计；已完成的批次会推进 cursor，超阈值后停止后续批次。',
          budgetLimit: '费用上限',
          maxRequests: '请求次数上限',
          inputPrice: '输入单价 / 1M token',
          outputPrice: '输出单价 / 1M token',
          budgetHint: '留空表示不限。单价用于费用统计，货币单位自定（如美元）。',
          // 审计日志
          auditTitle: '审计日志',
          auditDesc: '每次 run 记录一条，持久化到 store/audit.jsonl。',
          auditRefresh: '刷新',
          auditFilterAll: '全部',
          auditFilterSuccess: '成功',
          auditFilterFailed: '失败',
          auditFilterAborted: '中断',
          auditEmpty: '暂无审计记录',
          // 费用统计
          costTitle: '费用统计',
          costDesc: '从审计日志累计 token 消耗和费用。',
          costRefresh: '刷新',
          costTotal: '累计',
          costAvg: '平均',
          costRuns: '运行次数',
          costTokens: 'Token 总量',
          costCalls: 'LLM 调用次数',
          costEmpty: '暂无费用数据',
          // Tab 标签
          tabLLM: 'LLM 配置',
          tabRun: '运行',
          tabRecall: '记忆召回',
          tabSafety: '运行安全',
          tabAudit: '审计日志',
          tabCost: '费用统计',
          // 记忆召回 / Embedding
          recallTitle: '记忆召回',
          recallDesc: '配置长期记忆的语义召回。本地内置可一键启动 BGE；远程可对接任意 OpenAI 兼容 Embedding 服务。',
          recallMode: '部署方式',
          recallModeOff: '关闭（仅 importance top-k）',
          recallModeLocal: '本地内置 BGE',
          recallModeRemote: '远程 OpenAI 兼容',
          recallModel: 'Embedding 模型',
          recallModelCustom: '自定义…',
          recallBaseUrl: 'Embedding API 端点',
          recallApiKey: 'Embedding API Key',
          recallPort: '本地端口',
          recallHfEndpoint: 'HF 镜像（可选）',
          recallQueryInstr: 'BGE query 指令前缀',
          recallStart: '启动服务',
          recallStop: '停止服务',
          recallPing: '检测连通',
          recallStarting: '启动中…',
          recallStatusStopped: '未启动',
          recallStatusStarting: '启动中',
          recallStatusRunning: '运行中',
          recallStatusError: '失败',
          recallDepHint: '本地模式需安装：.venv/bin/pip install fastapi uvicorn sentence-transformers',
          recallSaveHint: '改完部署方式或模型后请先保存，再启动。',
          // 运行中的记忆流动动画
          flowing: '记忆正在流动…',
          issueHint: '遇到问题，欢迎提issue：',
        }
      : {
          title: 'Dreaming memory',
          desc: 'Offline memory extraction from DSH session logs. Trigger a run below.',
          run: 'Run now',
          running: 'Running…',
          stop: 'Stop',
          stopping: 'Stopping…',
          stopped: 'Interrupted',
          done: '✓ done',
          failed: '✗ failed',
          resultTitle: 'Result',
          errorTitle: 'Error',
          depHintTitle: 'Missing Python dependency',
          depHintBody: 'Pipeline needs pyyaml, zstandard, and numpy; local recall also needs fastapi uvicorn sentence-transformers. Run this in the plugin directory (where run_from_config.py lives):',
          safetyTitle: 'Run Safety',
          safetyDesc: 'Budget limit and max requests per run. Completed batches advance the cursor before the run stops.',
          budgetLimit: 'Budget Limit',
          maxRequests: 'Max Requests / Run',
          inputPrice: 'Input Price / 1M tokens',
          outputPrice: 'Output Price / 1M tokens',
          budgetHint: 'Empty = unlimited. Prices used for cost stats.',
          auditTitle: 'Audit Log',
          auditDesc: 'One record per run, persisted to store/audit.jsonl.',
          auditRefresh: 'Refresh',
          auditFilterAll: 'All',
          auditFilterSuccess: 'Success',
          auditFilterFailed: 'Failed',
          auditFilterAborted: 'Aborted',
          auditEmpty: 'No audit records',
          costTitle: 'Cost Stats',
          costDesc: 'Cumulative token usage and cost from audit log.',
          costRefresh: 'Refresh',
          costTotal: 'Total',
          costAvg: 'Average',
          costRuns: 'Runs',
          costTokens: 'Total Tokens',
          costCalls: 'LLM Calls',
          costEmpty: 'No cost data',
          // Tab labels
          tabLLM: 'LLM Config',
          tabRun: 'Run',
          tabRecall: 'Recall',
          tabSafety: 'Safety',
          tabAudit: 'Audit Log',
          tabCost: 'Cost Stats',
          recallTitle: 'Memory Recall',
          recallDesc: 'Configure semantic recall. Local mode starts bundled BGE; remote points to any OpenAI-compatible embedding API.',
          recallMode: 'Deployment',
          recallModeOff: 'Off (importance top-k only)',
          recallModeLocal: 'Local bundled BGE',
          recallModeRemote: 'Remote OpenAI-compatible',
          recallModel: 'Embedding model',
          recallModelCustom: 'Custom…',
          recallBaseUrl: 'Embedding API base URL',
          recallApiKey: 'Embedding API Key',
          recallPort: 'Local port',
          recallHfEndpoint: 'HF mirror (optional)',
          recallQueryInstr: 'BGE query instruction prefix',
          recallStart: 'Start server',
          recallStop: 'Stop server',
          recallPing: 'Test connection',
          recallStarting: 'Starting…',
          recallStatusStopped: 'Stopped',
          recallStatusStarting: 'Starting',
          recallStatusRunning: 'Running',
          recallStatusError: 'Error',
          recallDepHint: 'Local mode needs: .venv/bin/pip install fastapi uvicorn sentence-transformers',
          recallSaveHint: 'Save config after changing mode/model, then start.',
          flowing: 'Memories are flowing…',
          issueHint: 'Run into a problem? Open an issue: ',
        };

    // --- 侧边栏图标组件 ---
    // 注册到 sidebar.panel.icon，被 PanelIcon 在 16/18px 尺寸下调用。
    // 纯线条，无背景块，缩到 16px 仍清晰。颜色走 menu-icon token。
    function SidebarIcon({ size, active }) {
      const stroke = active
        ? 'var(--dsw-alias-state-business-primary)'
        : 'var(--dsw-alias-menu-icon)';
      return h('svg', {
        viewBox: '0 0 24 24',
        width: size,
        height: size,
        'aria-hidden': true,
        style: { display: 'block', flex: 'none' },
      }, [
        h('path', {
          key: 'lobe-l',
          d: 'M9 4.5 C6.5 4.5 5 6.5 5 9 C5 10.5 5.8 11.8 7 12.3 C6 13 5.5 14 5.5 15.3 C5.5 17.4 7.2 19 9 19 L9 4.5 Z',
          fill: 'none', stroke, 'stroke-width': 1.6, 'stroke-linejoin': 'round',
        }),
        h('path', {
          key: 'lobe-r',
          d: 'M9 4.5 C9 3.5 10.5 3 12 3 C15 3 17 5 17 7.5 C18 7.8 19 9 19 11 C19 12.8 17.8 14 16.5 14 C17.2 14.8 17.5 16 17.5 17 C17.5 18.8 15.8 20 14 20 L9 20',
          fill: 'none', stroke, 'stroke-width': 1.6, 'stroke-linejoin': 'round',
        }),
        h('path', {
          key: 'grooves',
          d: 'M9 8 L14 8 M9 12 L15 12 M9 16 L13 16',
          stroke, 'stroke-width': 1, opacity: 0.5, fill: 'none',
        }),
      ]);
    }

    // 项目 issue 地址（按钮下方展示）
    const ISSUES_URL = 'https://github.com/Leibgo/dsh-dreaming-memory/issues';
    const GITHUB_MARK = 'M12 .3a12 12 0 0 0-3.8 23.4c.6.1.8-.3.8-.6v-2.2c-3.3.7-4-1.6-4-1.6-.6-1.4-1.4-1.8-1.4-1.8-1.1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1.1 1.8 2.8 1.3 3.5 1 .1-.8.4-1.3.8-1.6-2.7-.3-5.5-1.3-5.5-5.9 0-1.3.5-2.4 1.2-3.2-.1-.3-.5-1.5.1-3.2 0 0 1-.3 3.3 1.2a11.5 11.5 0 0 1 6 0c2.3-1.5 3.3-1.2 3.3-1.2.6 1.7.2 2.9.1 3.2.8.8 1.2 1.9 1.2 3.2 0 4.6-2.8 5.6-5.5 5.9.4.4.8 1.1.8 2.2v3.3c0 .3.2.7.8.6A12 12 0 0 0 12 .3';

    // --- 运行中的「记忆流动」动画 ---
    // 纯 canvas 2D 透视投影：记忆碎片沿螺旋轨道汇入中心，深色玻璃面板营造 3D 流动感。
    // 独立组件，必须在工厂顶层定义，避免每次渲染重建导致动画重启。
    function MemoryFlow({ label, elapsed }) {
      const wrapRef = React.useRef(null);
      const canvasRef = React.useRef(null);

      React.useEffect(() => {
        const wrap = wrapRef.current;
        const canvas = canvasRef.current;
        if (!wrap || !canvas) return;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        const reduceMotion = typeof window.matchMedia === 'function'
          && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        const TAU = Math.PI * 2;
        const COLORS = ['#7db4ff', '#63e6ff', '#b28dff', '#ffffff'];
        const particles = [];
        let seed = 20240521;
        // 固定序列伪随机：面板重绘时布局不跳变
        function rand() {
          seed ^= seed << 13;
          seed ^= seed >>> 17;
          seed ^= seed << 5;
          return ((seed >>> 0) % 100000) / 100000;
        }

        function resetParticle(p, initial) {
          p.angle = rand() * TAU;
          p.radius = initial ? 0.12 + rand() * 0.8 : 0.72 + rand() * 0.2;
          p.z = -0.55 + rand() * 1.1;
          p.speed = 0.0022 + rand() * 0.0038;
          p.size = 1.1 + rand() * 2.1;
          p.alpha = 0.35 + rand() * 0.65;
          p.color = COLORS[Math.floor(rand() * COLORS.length)];
          p.kind = rand() < 0.2 ? 'card' : 'dot';
          p.tilt = (rand() - 0.5) * 0.8;
          p.prevX = null;
          p.prevY = null;
        }

        function ensureParticles(count) {
          while (particles.length < count) {
            const p = {};
            resetParticle(p, true);
            particles.push(p);
          }
          if (particles.length > count) particles.length = count;
        }

        let w = 0;
        let h = 0;
        let dpr = 1;

        function resize() {
          const rect = wrap.getBoundingClientRect();
          w = Math.max(1, Math.round(rect.width));
          h = Math.max(1, Math.round(rect.height));
          dpr = Math.min(window.devicePixelRatio || 1, 2);
          canvas.width = Math.round(w * dpr);
          canvas.height = Math.round(h * dpr);
          canvas.style.width = w + 'px';
          canvas.style.height = h + 'px';
          ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
          ensureParticles(Math.min(170, Math.max(70, Math.round((w * h) / 650))));
        }

        function roundRect(x, y, rw, rh, r) {
          const rr = Math.min(r, rw / 2, rh / 2);
          ctx.beginPath();
          ctx.moveTo(x + rr, y);
          ctx.arcTo(x + rw, y, x + rw, y + rh, rr);
          ctx.arcTo(x + rw, y + rh, x, y + rh, rr);
          ctx.arcTo(x, y + rh, x, y, rr);
          ctx.arcTo(x, y, x + rw, y, rr);
          ctx.closePath();
        }

        let last = 0;

        function draw(now) {
          const dt = last ? Math.min(2.2, (now - last) / 16.667) : 1;
          last = now;
          const coreX = w * 0.52;
          const coreY = h * 0.5;
          const xSpan = w * 0.38;
          const ySpan = h * 0.46;

          ctx.clearRect(0, 0, w, h);

          // 轨道环：给漩涡一个透视参考
          ctx.save();
          ctx.strokeStyle = 'rgba(125, 180, 255, 0.16)';
          ctx.lineWidth = 1;
          const rings = [0.42, 0.68, 0.94];
          for (let i = 0; i < rings.length; i++) {
            const r = rings[i];
            ctx.globalAlpha = 0.35 - i * 0.08;
            ctx.beginPath();
            ctx.ellipse(coreX, coreY, r * xSpan, r * ySpan, 0, 0, TAU);
            ctx.stroke();
          }
          ctx.restore();

          // 更新并投影粒子
          for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            const decay = Math.max(0, 1 - p.speed * dt);
            p.radius *= decay;
            p.z *= decay;
            p.angle += (0.004 + 0.012 / (p.radius + 0.2)) * dt;
            if (p.radius < 0.09) resetParticle(p, false);

            const persp = 1 / (1 + p.z * 0.45);
            const sx = coreX + Math.cos(p.angle) * p.radius * xSpan * persp;
            const sy = coreY + Math.sin(p.angle) * p.radius * ySpan * persp;
            p.sx = sx;
            p.sy = sy;
            p.persp = persp;
            p.p = p.radius * persp;
          }

          // 按深度排序，远的先画
          const ordered = particles.slice().sort((a, b) => b.z - a.z);

          for (let i = 0; i < ordered.length; i++) {
            const p = ordered[i];
            const near = 1 / (1 + p.z * 0.45);
            const fade = Math.max(0, Math.min(1, p.p * 1.3));
            const alpha = p.alpha * fade;
            if (alpha <= 0.01) continue;

            ctx.save();
            ctx.globalCompositeOperation = 'lighter';

            // 尾迹：从上一帧位置连到当前位置
            if (p.prevX !== null) {
              ctx.strokeStyle = p.color;
              ctx.globalAlpha = alpha * 0.32;
              ctx.lineWidth = Math.max(0.6, p.size * 0.7 * near);
              ctx.beginPath();
              ctx.moveTo(p.prevX, p.prevY);
              ctx.lineTo(p.sx, p.sy);
              ctx.stroke();
            }

            const size = p.size * near;
            if (p.kind === 'card') {
              const cw = Math.max(5, size * 4.6);
              const ch = Math.max(3.5, size * 3);
              ctx.globalAlpha = alpha * 0.16;
              ctx.fillStyle = p.color;
              ctx.strokeStyle = p.color;
              ctx.lineWidth = 0.8;
              ctx.translate(p.sx, p.sy);
              ctx.rotate(p.tilt + p.angle * 0.35);
              roundRect(-cw / 2, -ch / 2, cw, ch, 1.4);
              ctx.fill();
              ctx.globalAlpha = alpha * 0.75;
              roundRect(-cw / 2, -ch / 2, cw, ch, 1.4);
              ctx.stroke();
              // 卡片上的两条「记忆行」
              ctx.globalAlpha = alpha * 0.55;
              ctx.beginPath();
              ctx.moveTo(-cw * 0.3, -ch * 0.16);
              ctx.lineTo(cw * 0.28, -ch * 0.16);
              ctx.moveTo(-cw * 0.3, ch * 0.18);
              ctx.lineTo(cw * 0.1, ch * 0.18);
              ctx.stroke();
            } else {
              ctx.fillStyle = p.color;
              ctx.globalAlpha = alpha * 0.18;
              ctx.beginPath();
              ctx.arc(p.sx, p.sy, size * 2.6, 0, TAU);
              ctx.fill();
              ctx.globalAlpha = alpha;
              ctx.beginPath();
              ctx.arc(p.sx, p.sy, size, 0, TAU);
              ctx.fill();
            }
            ctx.restore();

            p.prevX = p.sx;
            p.prevY = p.sy;
          }

          // 中心核心：呼吸光晕 + 两圈旋转轨道
          const pulse = 0.82 + 0.18 * Math.sin(now / 420);
          const coreR = Math.min(w, h) * 0.32 * pulse;
          ctx.save();
          ctx.globalCompositeOperation = 'lighter';
          const glow = ctx.createRadialGradient(coreX, coreY, 0, coreX, coreY, coreR);
          glow.addColorStop(0, 'rgba(255, 255, 255, 0.55)');
          glow.addColorStop(0.25, 'rgba(125, 180, 255, 0.35)');
          glow.addColorStop(0.55, 'rgba(99, 230, 255, 0.12)');
          glow.addColorStop(1, 'rgba(99, 230, 255, 0)');
          ctx.fillStyle = glow;
          ctx.beginPath();
          ctx.arc(coreX, coreY, coreR, 0, TAU);
          ctx.fill();

          ctx.strokeStyle = 'rgba(255, 255, 255, 0.5)';
          ctx.lineWidth = 1;
          for (let i = 0; i < 2; i++) {
            const rot = (now / 2600) * (i === 0 ? 1 : -1) + i * 0.9;
            ctx.globalAlpha = i === 0 ? 0.55 : 0.32;
            ctx.beginPath();
            ctx.ellipse(coreX, coreY, xSpan * (0.14 + i * 0.07), ySpan * (0.14 + i * 0.07), rot, 0, TAU);
            ctx.stroke();
          }
          ctx.globalAlpha = 1;
          ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
          ctx.beginPath();
          ctx.arc(coreX, coreY, Math.max(1.6, Math.min(w, h) * 0.016), 0, TAU);
          ctx.fill();
          ctx.restore();
        }

        let raf = 0;
        function frame(now) {
          if (w > 0 && h > 0) draw(now);
          raf = requestAnimationFrame(frame);
        }

        resize();
        if (reduceMotion) {
          draw(0); // 静态一帧
        } else {
          raf = requestAnimationFrame(frame);
        }

        let ro = null;
        const onResize = () => {
          resize();
          if (reduceMotion) draw(0);
        };
        if (typeof ResizeObserver === 'function') {
          ro = new ResizeObserver(onResize);
          ro.observe(wrap);
        } else {
          window.addEventListener('resize', onResize);
        }

        return () => {
          cancelAnimationFrame(raf);
          if (ro) ro.disconnect();
          else window.removeEventListener('resize', onResize);
        };
      }, []);

      const fmt = (sec) => {
        const s = Math.max(0, Math.floor(sec || 0));
        return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
      };

      return h('div', {
        ref: wrapRef,
        style: {
          position: 'relative',
          height: '150px',
          marginTop: '12px',
          borderRadius: '10px',
          overflow: 'hidden',
          background: 'linear-gradient(135deg, #0b1226 0%, #111b3c 45%, #0a0f24 100%)',
          border: '0.5px solid color-mix(in srgb, var(--dsw-alias-state-business-primary) 38%, transparent)',
          boxShadow: '0 6px 20px rgba(15, 25, 60, 0.18), inset 0 1px 0 rgba(255,255,255,0.06)',
        },
      }, [
        h('style', {
          key: 'style',
          dangerouslySetInnerHTML: {
            __html: '@keyframes dm-flow-pulse{0%,100%{opacity:.45;transform:scale(.82)}50%{opacity:1;transform:scale(1)}}',
          },
        }),
        h('canvas', {
          key: 'canvas',
          ref: canvasRef,
          style: { position: 'absolute', inset: 0, display: 'block' },
          'aria-hidden': true,
        }),
        h('div', {
          key: 'overlay',
          style: {
            position: 'absolute', inset: 0, padding: '12px 14px',
            display: 'flex', flexDirection: 'column', justifyContent: 'space-between',
            pointerEvents: 'none', color: '#fff',
            fontFamily: 'var(--dsw-font-family)',
          },
        }, [
          h('div', {
            key: 'top',
            style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' },
          }, [
            h('div', {
              key: 'label',
              style: { display: 'inline-flex', alignItems: 'center', gap: '8px', fontSize: '12px',
                color: 'rgba(255,255,255,0.86)', textShadow: '0 1px 6px rgba(0,0,0,0.45)' },
            }, [
              h('span', {
                key: 'dot',
                style: {
                  width: '7px', height: '7px', borderRadius: '50%', flex: 'none',
                  background: '#7db4ff', boxShadow: '0 0 10px #63e6ff',
                  animation: 'dm-flow-pulse 1.25s ease-in-out infinite',
                },
              }),
              h('span', { key: 'text' }, label),
            ]),
            h('span', {
              key: 'elapsed',
              style: { fontSize: '11px', fontFamily: 'var(--ds-font-family-code)',
                color: 'rgba(255,255,255,0.58)', letterSpacing: '0.04em' },
            }, fmt(elapsed)),
          ]),
          h('div', {
            key: 'bottom',
            style: { fontSize: '11px', color: 'rgba(255,255,255,0.38)',
              textShadow: '0 1px 6px rgba(0,0,0,0.4)' },
          }, ZH ? '会话日志 → 抽取 → 长期记忆' : 'session logs → extraction → long-term memory'),
        ]),
      ]);
    }

    // --- 字段定义 ---
    // 每个字段：key（config 字段名）、label、type（input type）、placeholder、默认值
    // span: true → 在两列网格里跨整行（长文本字段：base_url / api_key）
    const FIELDS = [
      { key: 'provider', label: ZH ? 'LLM 服务商' : 'Provider', type: 'text', placeholder: 'deepseek' },
      { key: 'model_name', label: ZH ? '模型名' : 'Model', type: 'text', placeholder: 'deepseek-chat' },
      { key: 'base_url', label: ZH ? 'API 端点' : 'Base URL', type: 'text', placeholder: 'https://api.deepseek.com/v1', span: true },
      { key: 'api_key', label: 'API Key', type: 'password', placeholder: ZH ? '填入后保存在插件配置' : 'Saved in plugin config', span: true },
      { key: 'temperature', label: 'Temperature', type: 'number', placeholder: '0.0' },
      { key: 'max_tokens', label: 'Max Tokens', type: 'number', placeholder: '4096' },
      { key: 'batch_size', label: ZH ? '批量大小' : 'Batch Size', type: 'number', placeholder: '5' },
      { key: 'timeout', label: ZH ? '超时(秒)' : 'Timeout (s)', type: 'number', placeholder: '60' },
      { key: 'max_retries', label: ZH ? '重试次数' : 'Max Retries', type: 'number', placeholder: '5' },
      { key: 'store_path', label: ZH ? '记忆存储路径' : 'Memory Store Path', type: 'text', placeholder: './store', span: true,
        hint: ZH ? 'index.json 与 memory.md 的落盘目录' : 'where index.json / memory.md are written' },
    ];

    // 运行安全（预算熔断）字段，单独一组渲染
    const SAFETY_FIELDS = [
      { key: 'budget_limit', label: ZH ? '费用上限' : 'Budget Limit', type: 'text', placeholder: ZH ? '如 1.0（留空=不限）' : 'e.g. 1.0 (empty=unlimited)' },
      { key: 'max_requests_per_run', label: ZH ? '请求次数上限' : 'Max Requests / Run', type: 'text', placeholder: ZH ? '如 100（留空=不限）' : 'e.g. 100 (empty=unlimited)' },
      { key: 'input_price_per_1m', label: ZH ? '输入单价 / 1M' : 'Input Price / 1M', type: 'number', placeholder: '0.0' },
      { key: 'output_price_per_1m', label: ZH ? '输出单价 / 1M' : 'Output Price / 1M', type: 'number', placeholder: '0.0' },
    ];

    // --- 配置面板 ---
    function ConfigPanel() {
      // 安全解析 fetch 响应：非 JSON（如 404 "not found"）返回 { ok:false, error }
      async function safeJson(resp) {
        const text = await resp.text().catch(() => '');
        try { return JSON.parse(text); }
        catch { return { ok: false, error: resp.status === 404 ? 'route not found (插件未重载？)' : `HTTP ${resp.status}` }; }
      }

      const [running, setRunning] = React.useState(false);
      const [result, setResult] = React.useState(null);
      const [error, setError] = React.useState(null);
      const [cfg, setCfg] = React.useState(null);       // 从 Host 读到的配置
      const [draft, setDraft] = React.useState({});      // 用户编辑中的值
      const [saving, setSaving] = React.useState(false);
      const [saveMsg, setSaveMsg] = React.useState(null); // { ok, text }
      const [loading, setLoading] = React.useState(true); // 配置加载中标志
      const [picking, setPicking] = React.useState(false); // 文件夹选择器打开中
      const [storeMsg, setStoreMsg] = React.useState(null); // 选/打开文件夹的反馈 { ok, text }
      const [showPathInput, setShowPathInput] = React.useState(false); // 自定义路径输入框展开
      const [pathInput, setPathInput] = React.useState(''); // 输入中的路径值
      const [stopping, setStopping] = React.useState(false); // 停止中
      const [stopMsg, setStopMsg] = React.useState(null); // 停止反馈 { ok, text }
      const [auditRecords, setAuditRecords] = React.useState(null); // 审计日志记录列表
      const [auditFilter, setAuditFilter] = React.useState('all'); // all/success/failed/aborted
      const [auditLoading, setAuditLoading] = React.useState(false);
      const [costStats, setCostStats] = React.useState(null); // 费用统计
      const [costLoading, setCostLoading] = React.useState(false);
      const [activeTab, setActiveTab] = React.useState('run'); // run / llm / recall / safety / audit / cost
      const [elapsed, setElapsed] = React.useState(0); // 本轮运行已用秒数
      const [embStatus, setEmbStatus] = React.useState(null); // embedding 服务状态
      const [embBusy, setEmbBusy] = React.useState(false); // 启停/探测进行中
      const [embMsg, setEmbMsg] = React.useState(null); // { ok, text }
      const [embModelPreset, setEmbModelPreset] = React.useState('BAAI/bge-small-zh-v1.5');

      // 运行中计时，供动画面板显示耗时
      React.useEffect(() => {
        if (!running) {
          setElapsed(0);
          return undefined;
        }
        const startedAt = Date.now();
        const timer = setInterval(() => {
          setElapsed(Math.floor((Date.now() - startedAt) / 1000));
        }, 1000);
        return () => clearInterval(timer);
      }, [running]);

      // 加载配置
      React.useEffect(() => {
        let cancelled = false;
        fetch('/api/dreaming-config')
          .then(safeJson)
          .then(res => {
            if (cancelled) return;
            if (res.ok && res.config) {
              setCfg(res.config);
              setDraft(res.config);
            }
          })
          .catch(() => {})
          .finally(() => { if (!cancelled) setLoading(false); });
        return () => { cancelled = true };
      }, []);

      async function saveConfig() {
        setSaving(true);
        setSaveMsg(null);
        try {
          const resp = await fetch('/api/dreaming-config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(draft),
          });
          const res = await safeJson(resp);
          if (res.ok) {
            setCfg(res.config);
            setDraft(res.config);
            setSaveMsg({ ok: true, text: ZH ? '已保存，插件已重载' : 'Saved, plugin reloaded' });
          } else {
            setSaveMsg({ ok: false, text: res.error || 'save failed' });
          }
        } catch (e) {
          setSaveMsg({ ok: false, text: e.message || String(e) });
        } finally {
          setSaving(false);
        }
      }

      async function runNow() {
        setRunning(true);
        setError(null);
        setResult(null);
        setStopMsg(null);
        try {
          const resp = await fetch('/api/dreaming-run', { method: 'POST' });
          const res = await safeJson(resp);
          // stdout 里有结构化结果时永远优先解析，不能只看 exit code：
          // 熔断/中断/报错时 pipeline 以非零退出，但 stdout 仍带 llm_calls/tokens/cost。
          if (res.stdout) {
            try {
              const parsed = JSON.parse(res.stdout);
              if (res.embedding_ensure && res.embedding_ensure.ok === false) {
                parsed.embedding_warning = res.embedding_ensure.error
                  || (ZH ? '语义索引未更新（Embedding 未就绪）' : 'Semantic index skipped (embedding not ready)');
              }
              setResult(parsed);
            } catch {
              setResult(res);
            }
          } else {
            setResult(res);
          }
        } catch (e) {
          setError(e.message || String(e));
        } finally {
          setRunning(false);
        }
      }

      async function stopRun() {
        setStopping(true);
        setStopMsg(null);
        try {
          const resp = await fetch('/api/dreaming-stop', { method: 'POST' });
          const res = await safeJson(resp);
          if (res.ok) {
            setStopMsg({ ok: true, text: ZH ? '中断信号已发送' : 'Stop signal sent' });
          } else {
            setStopMsg({ ok: false, text: res.error || 'stop failed' });
          }
        } catch (e) {
          setStopMsg({ ok: false, text: e.message || String(e) });
        } finally {
          setStopping(false);
        }
      }

      async function loadAudit(filter) {
        const f = filter || auditFilter;
        setAuditFilter(f);
        setAuditLoading(true);
        try {
          const qs = f !== 'all' ? `?status=${f}` : '';
          const resp = await fetch('/api/dreaming-audit' + qs);
          const res = await safeJson(resp);
          if (res.ok) {
            setAuditRecords(res.records || []);
          } else {
            setAuditRecords([]);
          }
        } catch {
          setAuditRecords([]);
        } finally {
          setAuditLoading(false);
        }
      }

      async function loadCost() {
        setCostLoading(true);
        try {
          const resp = await fetch('/api/dreaming-cost?limit=50');
          const res = await safeJson(resp);
          if (res.ok) {
            setCostStats(res);
          } else {
            setCostStats(null);
          }
        } catch {
          setCostStats(null);
        } finally {
          setCostLoading(false);
        }
      }

      // 切到审计/费用 Tab 或 run 结束后自动拉取，避免页面停在空态等用户手动点刷新
      React.useEffect(() => {
        if (activeTab === 'audit') loadAudit();
        else if (activeTab === 'cost') loadCost();
      }, [activeTab, result]);

      // 配置加载后同步模型预设下拉
      React.useEffect(() => {
        const m = draft.embedding_model || 'BAAI/bge-small-zh-v1.5';
        const presets = ['BAAI/bge-small-zh-v1.5', 'BAAI/bge-base-zh-v1.5'];
        setEmbModelPreset(presets.includes(m) ? m : 'custom');
      }, [draft.embedding_model]);

      async function refreshEmbStatus() {
        try {
          const resp = await fetch('/api/dreaming-embedding-status');
          const res = await safeJson(resp);
          if (res.ok !== false) setEmbStatus(res);
        } catch {}
      }

      React.useEffect(() => {
        if (activeTab !== 'recall') return undefined;
        refreshEmbStatus();
        const timer = setInterval(refreshEmbStatus, 2500);
        return () => clearInterval(timer);
      }, [activeTab]);

      async function startEmbedding() {
        setEmbBusy(true);
        setEmbMsg(null);
        try {
          // 启动前先保存当前 draft，保证 Host 读到最新 mode/model/port
          await saveConfig();
          const resp = await fetch('/api/dreaming-embedding-start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              embedding_mode: draft.embedding_mode || 'local',
              embedding_model: draft.embedding_model,
              embedding_local_port: draft.embedding_local_port,
              embedding_hf_endpoint: draft.embedding_hf_endpoint,
            }),
          });
          const res = await safeJson(resp);
          setEmbStatus(res);
          if (res.ok) {
            setEmbMsg({ ok: true, text: ZH ? '服务已启动' : 'Server started' });
          } else {
            setEmbMsg({
              ok: false,
              text: res.error || (ZH ? '启动失败' : 'Start failed'),
            });
          }
        } catch (e) {
          setEmbMsg({ ok: false, text: e.message || String(e) });
        } finally {
          setEmbBusy(false);
          refreshEmbStatus();
        }
      }

      async function stopEmbedding() {
        setEmbBusy(true);
        setEmbMsg(null);
        try {
          const resp = await fetch('/api/dreaming-embedding-stop', { method: 'POST' });
          const res = await safeJson(resp);
          setEmbStatus(res);
          setEmbMsg({
            ok: !!res.ok,
            text: res.ok
              ? (ZH ? '已停止' : 'Stopped')
              : (res.error || (ZH ? '停止失败' : 'Stop failed')),
          });
        } catch (e) {
          setEmbMsg({ ok: false, text: e.message || String(e) });
        } finally {
          setEmbBusy(false);
        }
      }

      async function pingEmbedding() {
        setEmbBusy(true);
        setEmbMsg(null);
        try {
          await saveConfig();
          const resp = await fetch('/api/dreaming-embedding-ping', { method: 'POST' });
          const res = await safeJson(resp);
          if (res.ok) {
            setEmbMsg({
              ok: true,
              text: ZH
                ? `连通成功 · dim=${res.dim || '?'} · ${res.model || ''}`
                : `OK · dim=${res.dim || '?'} · ${res.model || ''}`,
            });
          } else {
            setEmbMsg({ ok: false, text: res.error || (ZH ? '连通失败' : 'Ping failed') });
          }
        } catch (e) {
          setEmbMsg({ ok: false, text: e.message || String(e) });
        } finally {
          setEmbBusy(false);
        }
      }

      const cardStyle = {
        border: '0.5px solid var(--dsw-alias-settings-card-stroke)',
        borderRadius: '8px',
        background: 'var(--dsw-alias-settings-card-fill)',
        padding: '24px',
        boxShadow: '0 4px 12px rgba(0,0,0,0.05)',
      };

      // 费用统计卡片里每个指标小格的样式
      const costStatBoxStyle = {
        padding: '12px',
        borderRadius: '6px',
        background: 'var(--dsw-alias-bg-layer-2)',
        border: '0.5px solid var(--dsw-alias-border-l4)',
        display: 'flex',
        flexDirection: 'column',
        gap: '4px',
      };

      // 输入框样式：抄 plugin-manager installField
      const inputStyle = {
        height: '40px',
        padding: '0 14px',
        border: '0.5px solid var(--dsw-alias-border-l4)',
        borderRadius: 'var(--dsw-radius-md)',
        outline: 'none',
        background: 'var(--dsw-alias-bg-layer-3)',
        fontFamily: 'var(--dsw-font-family)',
        fontSize: '13px',
        color: 'var(--dsw-alias-label-primary)',
        width: '100%',
        boxSizing: 'border-box',
      };

      const labelStyle = {
        fontSize: '13px',
        color: 'var(--dsw-alias-label-secondary)',
        marginBottom: '4px',
        display: 'block',
      };

      const fieldRowStyle = {
        display: 'flex',
        flexDirection: 'column',
        minWidth: 0,
      };

      // 所有字段统一进一个两列网格；长文本字段（span: true）跨两列，消灭右侧空白
      function renderField(f) {
        const val = draft[f.key] ?? '';
        const rowStyle = f.span ? { ...fieldRowStyle, gridColumn: 'span 2' } : fieldRowStyle;
        const children = [
          h('label', {
            key: 'label',
            style: labelStyle,
            htmlFor: `dm-${f.key}`,
          }, f.label),
          h('input', {
            key: 'input',
            id: `dm-${f.key}`,
            type: f.type,
            value: val,
            placeholder: f.placeholder,
            style: inputStyle,
            onChange(e) {
              setDraft(d => ({ ...d, [f.key]: e.target.value }));
            },
            onFocus(e) {
              e.currentTarget.style.borderColor = 'var(--dsw-alias-state-business-primary)';
              e.currentTarget.style.boxShadow = 'inset 0 0 0 0.5px var(--dsw-alias-state-business-primary)';
            },
            onBlur(e) {
              e.currentTarget.style.borderColor = 'var(--dsw-alias-border-l4)';
              e.currentTarget.style.boxShadow = 'none';
            },
          }),
        ];
        if (f.hint) {
          children.push(h('div', {
            key: 'hint',
            style: { fontSize: '12px', marginTop: '4px',
              color: 'var(--dsw-alias-label-tertiary)' },
          }, f.hint));
        }
        return h('div', { key: f.key, style: rowStyle }, children);
      }

      // 按钮样式（复用）
      const btnBase = {
        height: '32px',
        padding: '0 14px',
        borderRadius: 'var(--dsw-radius-md)',
        border: 'none',
        fontSize: '13px',
        lineHeight: '20px',
        fontWeight: 500,
        cursor: 'pointer',
        transition: 'background 0.15s ease, transform 0.15s ease, box-shadow 0.15s ease',
      };

      // 深色主按钮 hover：加深 + 上浮 + 阴影
      function primaryBtnHover(e, on) {
        const s = e.currentTarget.style;
        if (on) {
          s.background = '#1a1a1a';
          s.transform = 'translateY(-1px)';
          s.boxShadow = '0 4px 12px rgba(0,0,0,0.18)';
        } else {
          s.background = '#2b2b2b';
          s.transform = 'translateY(0)';
          s.boxShadow = 'none';
        }
      }

      // 次要按钮样式：透明描边、图标+文字，用于卡片标题右侧的操作按钮
      // （打开配置文件 / 更换存储路径 / 打开文件夹）
      const ghostBtnStyle = {
        ...btnBase,
        height: '28px',
        padding: '0 10px',
        fontSize: '12px',
        background: 'transparent',
        color: 'var(--dsw-alias-label-secondary)',
        border: '0.5px solid var(--dsw-alias-border-l4)',
        borderRadius: 'var(--dsw-radius-md)',
        display: 'inline-flex',
        alignItems: 'center',
        gap: '4px',
        flex: 'none',
        // 现代化 hover：多属性过渡，hover 时上浮 + 品牌色描边 + 阴影
        transition: 'background 0.15s ease, border-color 0.15s ease, color 0.15s ease, transform 0.15s ease, box-shadow 0.15s ease',
      };

      // hover/leave：边框转品牌色、文字加深、上浮 1px、淡阴影、背景轻染
      function ghostBtnHover(e, on) {
        const s = e.currentTarget.style;
        if (on) {
          s.background = 'var(--dsw-alias-bg-layer-2)';
          s.borderColor = 'var(--dsw-alias-state-business-primary)';
          s.color = 'var(--dsw-alias-label-primary)';
          s.transform = 'translateY(-1px)';
          s.boxShadow = '0 2px 8px rgba(0,0,0,0.08)';
        } else {
          s.background = 'transparent';
          s.borderColor = 'var(--dsw-alias-border-l4)';
          s.color = 'var(--dsw-alias-label-secondary)';
          s.transform = 'translateY(0)';
          s.boxShadow = 'none';
        }
      }

      // 小图标 svg 工厂（给次要按钮用，stroke 跟随 currentColor）
      function icon(d, opts = {}) {
        const { size = 14, key = 'i', paths = [d] } = opts;
        return h('svg', {
          viewBox: '0 0 24 24', width: String(size), height: String(size),
          'aria-hidden': true, style: { flex: 'none' },
        }, paths.map((dd, i) => h('path', {
          key: key + i,
          d: dd, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.6,
          'stroke-linecap': 'round', 'stroke-linejoin': 'round',
        })));
      }

      // store_path 字段：输入框 + 选文件夹按钮 + 打开按钮
      async function pickFolder() {
        setPicking(true);
        setStoreMsg(null);
        try {
          const resp = await fetch('/api/dreaming-pick', { method: 'POST' });
          const res = await safeJson(resp);
          if (res.ok && res.cancelled) {
            // 用户取消，静默
          } else if (res.ok && res.path) {
            setDraft(d => ({ ...d, store_path: res.path }));
            setStoreMsg({ ok: true, text: ZH ? '已选择' : 'Selected' });
          } else {
            setStoreMsg({ ok: false,
              text: res.error === 'unavailable'
                ? (ZH ? '当前环境不支持选择，请手动输入路径' : 'Chooser unavailable; type the path')
                : (res.error || 'failed') });
          }
        } catch (e) {
          setStoreMsg({ ok: false, text: e.message || String(e) });
        } finally {
          setPicking(false);
        }
      }

      async function openStore() {
        setStoreMsg(null);
        try {
          const resp = await fetch('/api/dreaming-open-store', { method: 'POST' });
          const res = await safeJson(resp);
          if (!res.ok) {
            setStoreMsg({ ok: false,
              text: res.error === 'unavailable'
                ? (ZH ? '当前环境不支持打开文件夹' : 'Cannot open folder here')
                : (res.error || 'failed') });
          }
        } catch (e) {
          setStoreMsg({ ok: false, text: e.message || String(e) });
        }
      }

      // 打开配置文件（cordis.patch.yml）—— 在 Finder 中 reveal
      async function openConfigFile() {
        setSaveMsg(null);
        try {
          const resp = await fetch('/api/dreaming-open-config', { method: 'POST' });
          const res = await safeJson(resp);
          if (!res.ok) {
            setSaveMsg({ ok: false,
              text: res.error === 'unavailable'
                ? (ZH ? '当前环境不支持打开文件' : 'Cannot open file here')
                : (res.error || 'failed') });
          }
        } catch (e) {
          setSaveMsg({ ok: false, text: e.message || String(e) });
        }
      }

      // 自定义文件路径：点按钮展开内联输入框，用户手输 config.yaml 路径，
      // 确认后读该文件回填 LLM 配置字段。不用 window.prompt（Electron 禁用），
      // 不用 input[type=file]（拿不到完整磁盘路径）。
      function setConfigPath() {
        setPathInput(draft.config_path || '');
        setShowPathInput(true);
        setSaveMsg(null);
      }

      // 确认路径：读文件回填
      async function confirmConfigPath() {
        const path = (pathInput || '').trim();
        if (!path) return;
        setShowPathInput(false);
        await loadConfigFromFile(path);
      }

      // 读指定路径的配置文件，回填 LLM 字段 + 存 config_path
      async function loadConfigFromFile(path) {
        setSaveMsg(null);
        try {
          const resp = await fetch('/api/dreaming-read-config-file', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ path }),
          });
          const res = await safeJson(resp);
          if (res.ok && res.config) {
            setDraft(d => ({
              ...d,
              ...res.config,
              config_path: path,
            }));
            setSaveMsg({ ok: true,
              text: ZH ? '已读取配置文件，字段已回填' : 'Config loaded, fields updated' });
          } else {
            setSaveMsg({ ok: false,
              text: res.error
                ? (ZH ? '读取失败：' + res.error : 'Failed: ' + res.error)
                : 'failed' });
          }
        } catch (e) {
          setSaveMsg({ ok: false, text: e.message || String(e) });
        }
      }

      function renderStorePathField() {
        const f = FIELDS.find(ff => ff.key === 'store_path');
        const val = draft.store_path ?? '';
        return h('div', { key: 'store_path', style: { ...fieldRowStyle, gridColumn: 'span 2' } }, [
          h('label', {
            key: 'label', style: labelStyle, htmlFor: 'dm-store_path',
          }, f.label),
          h('input', {
            key: 'input',
            id: 'dm-store_path',
            type: 'text',
            value: val,
            placeholder: f.placeholder,
            style: inputStyle,
            onChange(e) {
              setDraft(d => ({ ...d, store_path: e.target.value }));
            },
            onFocus(e) {
              e.currentTarget.style.borderColor = 'var(--dsw-alias-state-business-primary)';
              e.currentTarget.style.boxShadow = 'inset 0 0 0 0.5px var(--dsw-alias-state-business-primary)';
            },
            onBlur(e) {
              e.currentTarget.style.borderColor = 'var(--dsw-alias-border-l4)';
              e.currentTarget.style.boxShadow = 'none';
            },
          }),
          h('div', {
            key: 'hint',
            style: { fontSize: '12px', marginTop: '4px',
              color: 'var(--dsw-alias-label-tertiary)' },
          }, f.hint),
          storeMsg && h('div', {
            key: 'store-msg',
            style: { fontSize: '12px', marginTop: '4px',
              color: storeMsg.ok
                ? 'var(--dsw-alias-state-success-primary)'
                : 'var(--dsw-alias-state-error-primary)' },
          }, storeMsg.text),
        ]);
      }

      // ===== Tab 容器组件 =====
      // 横向 Tab 栏 + 下方内容区。Tab 宽度不足时横向滚动。
      // 所有 state 在 ConfigPanel 层持有，各 Tab 内容通过 render 函数访问，
      // 切换 Tab 只改 activeTab 值，不 unmount 子组件树，状态不丢失。
      const TABS = [
        { id: 'run', label: t.tabRun },
        { id: 'llm', label: t.tabLLM },
        { id: 'recall', label: t.tabRecall },
        { id: 'safety', label: t.tabSafety },
        { id: 'audit', label: t.tabAudit },
        { id: 'cost', label: t.tabCost },
      ];

      function TabBar() {
        return h('div', {
          key: 'tab-bar',
          role: 'tablist',
          style: {
            display: 'flex',
            gap: '0',
            borderBottom: '0.5px solid var(--dsw-alias-border-l4)',
            overflowX: 'auto',
            overflowY: 'hidden',
            flexShrink: 0,
            // 隐藏滚动条但保留滚动能力（WebKit + Firefox）
            scrollbarWidth: 'thin',
            msOverflowStyle: 'none',
            WebkitOverflowScrolling: 'touch',
          },
        }, TABS.map(tab => {
          const active = activeTab === tab.id;
          return h('button', {
            key: 'tab-' + tab.id,
            role: 'tab',
            'aria-selected': active,
            type: 'button',
            onClick: () => setActiveTab(tab.id),
            style: {
              flexShrink: 0,
              height: '36px',
              padding: '0 16px',
              border: 'none',
              borderBottom: active
                ? '2px solid var(--dsw-alias-state-business-primary)'
                : '2px solid transparent',
              background: 'transparent',
              color: active
                ? 'var(--dsw-alias-state-business-primary)'
                : 'var(--dsw-alias-label-secondary)',
              fontSize: '13px',
              fontWeight: active ? 600 : 400,
              cursor: 'pointer',
              whiteSpace: 'nowrap',
              transition: 'color 0.15s ease, border-color 0.15s ease',
              fontFamily: 'var(--dsw-font-family)',
            },
            onMouseEnter(e) {
              if (!active) {
                e.currentTarget.style.color = 'var(--dsw-alias-label-primary)';
              }
            },
            onMouseLeave(e) {
              if (!active) {
                e.currentTarget.style.color = 'var(--dsw-alias-label-secondary)';
              }
            },
          }, tab.label);
        }));
      }

      // ===== Tab 内容渲染函数 =====
      // 每个函数返回对应 Tab 的完整内容（h() 调用）。
      // 作为 ConfigPanel 的闭包，直接访问外层 state 和辅助函数。

      function renderRunTab() {
        return h(React.Fragment, { key: 'run-tab' }, [
          // 运行卡片
          h('div', { key: 'run-card', style: cardStyle }, [
            h('div', {
              key: 'run-title',
              style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                marginBottom: '12px' },
            }, [
              h('span', {
                key: 'title-text',
                style: { fontSize: '14px', fontWeight: 500,
                  color: 'var(--dsw-alias-label-primary)' },
              }, ZH ? '运行' : 'Run'),
              h('div', {
                key: 'title-actions',
                style: { display: 'flex', gap: '8px' },
              }, [
                h('button', {
                  key: 'pick-store',
                  type: 'button',
                  title: ZH ? '更换存储路径' : 'Change store path',
                  disabled: picking,
                  onClick: pickFolder,
                  style: { ...ghostBtnStyle, opacity: picking ? 0.5 : 1 },
                  onMouseEnter(e) { if (!picking) ghostBtnHover(e, true); },
                  onMouseLeave(e) { if (!picking) ghostBtnHover(e, false); },
                }, [
                  icon('M3 7 C3 6 4 5 5 5 L9 5 C10 5 10.5 5.5 11 6 L12 7 L19 7 C20 7 21 8 21 9 L21 17 C21 18 20 19 19 19 L5 19 C4 19 3 18 3 17 Z'),
                  h('span', { key: 'label' }, ZH ? '更换存储路径' : 'Change path'),
                ]),
                h('button', {
                  key: 'open-store',
                  type: 'button',
                  title: ZH ? '打开记忆文件夹' : 'Open memory folder',
                  onClick: openStore,
                  style: ghostBtnStyle,
                  onMouseEnter(e) { ghostBtnHover(e, true); },
                  onMouseLeave(e) { ghostBtnHover(e, false); },
                }, [
                  icon('M4 11 L8 11 M4 14 L10 14 M4 17 L12 17', { paths: ['M3 7 C3 6 4 5 5 5 L9 5 C10 5 10.5 5.5 11 6 L12 7 L19 7 C20 7 21 8 21 9 L21 17 C21 18 20 19 19 19 L5 19 C4 19 3 18 3 17 Z', 'M9 11 L13 11 M9 14 L15 14 M9 17 L12 17'] }),
                  h('span', { key: 'label' }, ZH ? '打开文件夹' : 'Open folder'),
                ]),
              ]),
            ]),

            renderStorePathField(),

            // 运行中展示记忆流动动画
            running && h(MemoryFlow, {
              key: 'memory-flow',
              label: t.flowing,
              elapsed,
            }),

            h('div', {
              key: 'actions',
              style: { display: 'flex', gap: '12px', alignItems: 'center', marginTop: '8px' },
            }, [
              h('button', {
                key: 'save-path',
                onClick: saveConfig,
                disabled: saving,
                style: {
                  ...btnBase,
                  background: saving
                    ? 'color-mix(in srgb, #2b2b2b 50%, transparent)'
                    : '#2b2b2b',
                  color: '#fff',
                  cursor: saving ? 'default' : 'pointer',
                },
                onMouseEnter(e) { if (!saving) primaryBtnHover(e, true); },
                onMouseLeave(e) { if (!saving) primaryBtnHover(e, false); },
              }, saving ? (ZH ? '保存中…' : 'Saving…') : (ZH ? '保存路径' : 'Save')),

              h('button', {
                key: 'run',
                onClick: runNow,
                disabled: running,
                style: {
                  ...btnBase,
                  background: running
                    ? 'color-mix(in srgb, #2b2b2b 50%, transparent)'
                    : '#2b2b2b',
                  color: '#fff',
                  cursor: running ? 'default' : 'pointer',
                },
                onMouseEnter(e) { if (!running) primaryBtnHover(e, true); },
                onMouseLeave(e) { if (!running) primaryBtnHover(e, false); },
              }, running ? t.running : t.run),

              h('button', {
                key: 'stop',
                onClick: stopRun,
                disabled: !running || stopping,
                style: {
                  ...btnBase,
                  height: '32px',
                  background: stopping
                    ? 'color-mix(in srgb, var(--dsw-alias-state-error-primary) 40%, transparent)'
                    : 'transparent',
                  color: 'var(--dsw-alias-state-error-primary)',
                  border: '0.5px solid var(--dsw-alias-state-error-primary)',
                  cursor: (!running || stopping) ? 'default' : 'pointer',
                  opacity: (!running || stopping && !stopping) ? 0.4 : 1,
                },
                onMouseEnter(e) {
                  if (running && !stopping) {
                    e.currentTarget.style.background = 'color-mix(in srgb, var(--dsw-alias-state-error-primary) 12%, transparent)';
                  }
                },
                onMouseLeave(e) {
                  if (running && !stopping) {
                    e.currentTarget.style.background = 'transparent';
                  }
                },
              }, stopping ? t.stopping : t.stop),

              stopMsg && h('span', {
                key: 'stop-status',
                style: { fontSize: '13px',
                  color: stopMsg.ok
                    ? 'var(--dsw-alias-state-success-primary)'
                    : 'var(--dsw-alias-state-error-primary)' },
              }, stopMsg.text),

              saveMsg && h('span', {
                key: 'save-status',
                style: { fontSize: '13px',
                  color: saveMsg.ok
                    ? 'var(--dsw-alias-state-success-primary)'
                    : 'var(--dsw-alias-state-error-primary)' },
              }, saveMsg.text),

              result && h('span', {
                key: 'status',
                style: {
                  fontSize: '13px',
                  color: result.ok
                    ? 'var(--dsw-alias-state-success-primary)'
                    : 'var(--dsw-alias-state-error-primary)',
                },
              }, result.ok ? t.done : t.failed),
            ]),

            // 问题反馈入口：放在按钮行下面，运行动画出现时只会把它向下推，不会遮住
            h('div', {
              key: 'issue-row',
              style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '6px',
                marginTop: '16px', paddingTop: '14px',
                borderTop: '0.5px solid var(--dsw-alias-border-l4)',
                fontSize: '12px', lineHeight: '18px',
                color: 'var(--dsw-alias-label-secondary)' },
            }, [
              h('span', { key: 'hint' }, t.issueHint),
              h('a', {
                key: 'issue-link',
                href: ISSUES_URL,
                target: '_blank',
                rel: 'noopener noreferrer',
                style: { display: 'inline-flex', alignItems: 'center', gap: '5px',
                  color: 'var(--dsw-alias-state-business-primary)', textDecoration: 'none' },
                onMouseEnter(e) { e.currentTarget.style.textDecoration = 'underline'; },
                onMouseLeave(e) { e.currentTarget.style.textDecoration = 'none'; },
              }, [
                h('svg', {
                  key: 'gh',
                  viewBox: '0 0 24 24', width: 14, height: 14, 'aria-hidden': true,
                  style: { flex: 'none' },
                }, h('path', { d: GITHUB_MARK, fill: 'currentColor' })),
                h('span', { key: 'url' }, 'github.com/Leibgo/dsh-dreaming-memory/issues'),
              ]),
            ]),
          ]),

          // 结果卡片
          result && result.result && h('div', {
            key: 'result',
            style: { ...cardStyle, fontFamily: 'var(--ds-font-family-code)' },
          }, [
            h('div', {
              key: 'result-label',
              style: { fontSize: '12px', marginBottom: '8px',
                color: 'var(--dsw-alias-label-tertiary)' },
            }, t.resultTitle),
            h('pre', {
              key: 'result-pre',
              style: {
                margin: '0', fontSize: '12px', lineHeight: '18px',
                color: 'var(--dsw-alias-label-secondary)',
                whiteSpace: 'pre-wrap', wordBreak: 'break-word',
              },
            }, formatResult(result.result)),
          ]),

          result && !result.result && h('div', {
            key: 'result-raw',
            style: { ...cardStyle, fontFamily: 'var(--ds-font-family-code)' },
          }, [
            h('div', {
              key: 'raw-label',
              style: { fontSize: '12px', marginBottom: '8px',
                color: 'var(--dsw-alias-label-tertiary)' },
            }, t.resultTitle),
            h('pre', {
              key: 'raw-pre',
              style: {
                margin: '0', fontSize: '12px', lineHeight: '18px',
                color: 'var(--dsw-alias-label-secondary)',
                whiteSpace: 'pre-wrap', wordBreak: 'break-word',
              },
            }, JSON.stringify(result, null, 2)),
          ]),

          // 依赖缺失提示
          result && !result.ok && /No module named/.test(result.stderr || '') && h('div', {
            key: 'dep-hint',
            style: {
              ...cardStyle,
              background: 'color-mix(in srgb, var(--dsh-alias-state-warning-primary, var(--dsw-alias-state-error-primary)) 8%, var(--dsw-alias-settings-card-fill))',
              borderColor: 'color-mix(in srgb, var(--dsh-alias-state-warning-primary, var(--dsw-alias-state-error-primary)) 30%, transparent)',
            },
          }, [
            h('div', {
              key: 'dep-hint-title',
              style: { fontSize: '13px', fontWeight: 600, marginBottom: '8px',
                color: 'var(--dsw-alias-label-primary)' },
            }, t.depHintTitle),
            h('div', {
              key: 'dep-hint-body',
              style: { fontSize: '13px', lineHeight: '18px', marginBottom: '10px',
                color: 'var(--dsw-alias-label-secondary)' },
            }, t.depHintBody),
            h('pre', {
              key: 'dep-hint-cmd',
              style: {
                margin: '0', fontSize: '12px', lineHeight: '18px',
                padding: '10px', borderRadius: '6px',
                background: 'var(--dsw-alias-bg-layer-3)',
                color: 'var(--dsw-alias-label-primary)',
                whiteSpace: 'pre-wrap', wordBreak: 'break-word',
              },
            }, ZH
              ? 'cd <插件目录>\npython3.11 -m venv .venv\n.venv/bin/pip install pyyaml zstandard numpy\n.venv/bin/pip install fastapi uvicorn sentence-transformers\n\n# Windows PowerShell:\ncd <插件目录>\npy -3.11 -m venv .venv\n.venv\\Scripts\\pip install pyyaml zstandard numpy\n.venv\\Scripts\\pip install fastapi uvicorn sentence-transformers'
              : 'cd <plugin dir>\npython3.11 -m venv .venv\n.venv/bin/pip install pyyaml zstandard numpy\n.venv/bin/pip install fastapi uvicorn sentence-transformers\n\n# Windows PowerShell:\ncd <plugin dir>\npy -3.11 -m venv .venv\n.venv\\Scripts\\pip install pyyaml zstandard numpy\n.venv\\Scripts\\pip install fastapi uvicorn sentence-transformers'),
          ]),

          // 错误
          error && h('div', {
            key: 'error',
            style: {
              ...cardStyle,
              background: 'color-mix(in srgb, var(--dsw-alias-state-error-primary) 8%, var(--dsw-alias-settings-card-fill))',
              borderColor: 'color-mix(in srgb, var(--dsw-alias-state-error-primary) 30%, transparent)',
            },
          }, [
            h('div', {
              key: 'error-label',
              style: { fontSize: '12px', marginBottom: '4px',
                color: 'var(--dsw-alias-state-error-primary)' },
            }, t.errorTitle),
            h('div', {
              key: 'error-msg',
              style: { fontSize: '13px', lineHeight: '18px',
                color: 'var(--dsw-alias-label-primary)' },
            }, error),
          ]),
        ]);
      }

      function renderRecallTab() {
        const mode = draft.embedding_mode || 'off';
        const st = embStatus?.status || 'stopped';
        const statusLabel = ({
          stopped: t.recallStatusStopped,
          starting: t.recallStatusStarting,
          running: t.recallStatusRunning,
          error: t.recallStatusError,
        })[st] || st;
        const statusColor = ({
          stopped: 'var(--dsw-alias-label-tertiary)',
          starting: 'var(--dsw-alias-state-warning-primary, #c9a227)',
          running: 'var(--dsw-alias-state-success-primary)',
          error: 'var(--dsw-alias-state-error-primary)',
        })[st] || 'var(--dsw-alias-label-tertiary)';

        const selectStyle = {
          ...inputStyle,
          appearance: 'none',
          WebkitAppearance: 'none',
          backgroundImage: 'none',
          cursor: 'pointer',
        };

        function fieldBlock(key, label, child) {
          return h('div', {
            key,
            style: { ...fieldRowStyle, gridColumn: 'span 2' },
          }, [
            h('label', {
              key: 'label',
              style: labelStyle,
            }, label),
            child,
          ]);
        }

        return h(React.Fragment, { key: 'recall-tab' }, [
          h('div', { key: 'recall-card', style: cardStyle }, [
            h('div', {
              key: 'recall-title',
              style: { fontSize: '14px', fontWeight: 500, marginBottom: '4px',
                color: 'var(--dsw-alias-label-primary)' },
            }, t.recallTitle),
            h('p', {
              key: 'recall-desc',
              style: { margin: '0 0 12px', fontSize: '12px',
                color: 'var(--dsw-alias-label-secondary)', lineHeight: '18px' },
            }, t.recallDesc),

            // 状态条
            h('div', {
              key: 'status-bar',
              style: {
                display: 'flex', alignItems: 'center', gap: '8px',
                marginBottom: '16px', padding: '10px 12px',
                borderRadius: 'var(--dsw-radius-m, 8px)',
                background: 'var(--dsw-alias-bg-secondary, rgba(127,127,127,0.08))',
                fontSize: '13px',
              },
            }, [
              h('span', {
                key: 'dot',
                style: {
                  width: '8px', height: '8px', borderRadius: '50%',
                  background: statusColor, flex: 'none',
                },
              }),
              h('span', {
                key: 'label',
                style: { color: 'var(--dsw-alias-label-primary)', fontWeight: 500 },
              }, statusLabel),
              embStatus?.port && h('span', {
                key: 'port',
                style: { color: 'var(--dsw-alias-label-secondary)', fontSize: '12px' },
              }, `· :${embStatus.port}`),
              embStatus?.model && h('span', {
                key: 'model',
                style: {
                  color: 'var(--dsw-alias-label-tertiary)', fontSize: '12px',
                  overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                },
              }, embStatus.model),
            ]),

            // 仅失败时展示错误/日志；启动成功不刷 INFO
            st === 'error' && (embStatus?.error || embStatus?.stderr_tail) && h('pre', {
              key: 'emb-error',
              style: {
                margin: '0 0 12px', padding: '10px 12px',
                fontSize: '11px', lineHeight: '16px',
                whiteSpace: 'pre-wrap', wordBreak: 'break-word',
                color: 'var(--dsw-alias-state-error-primary)',
                background: 'color-mix(in srgb, var(--dsw-alias-state-error-primary) 8%, transparent)',
                borderRadius: 'var(--dsw-radius-m, 8px)',
                maxHeight: '120px', overflow: 'auto',
              },
            }, embStatus.error || embStatus.stderr_tail),

            h('div', {
              key: 'recall-grid',
              style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' },
            }, [
              fieldBlock('mode', t.recallMode, h('select', {
                key: 'mode-select',
                value: mode,
                style: selectStyle,
                onChange(e) {
                  setDraft(d => ({ ...d, embedding_mode: e.target.value }));
                },
              }, [
                h('option', { key: 'off', value: 'off' }, t.recallModeOff),
                h('option', { key: 'local', value: 'local' }, t.recallModeLocal),
                h('option', { key: 'remote', value: 'remote' }, t.recallModeRemote),
              ])),

              mode !== 'off' && fieldBlock('model-preset', t.recallModel, h('select', {
                key: 'model-select',
                value: embModelPreset,
                style: selectStyle,
                onChange(e) {
                  const v = e.target.value;
                  setEmbModelPreset(v);
                  if (v !== 'custom') {
                    setDraft(d => ({ ...d, embedding_model: v }));
                  }
                },
              }, [
                h('option', { key: 'small', value: 'BAAI/bge-small-zh-v1.5' }, 'BAAI/bge-small-zh-v1.5'),
                h('option', { key: 'base', value: 'BAAI/bge-base-zh-v1.5' }, 'BAAI/bge-base-zh-v1.5'),
                h('option', { key: 'custom', value: 'custom' }, t.recallModelCustom),
              ])),

              mode !== 'off' && embModelPreset === 'custom' && fieldBlock('model-custom', t.recallModel, h('input', {
                key: 'model-input',
                type: 'text',
                value: draft.embedding_model ?? '',
                placeholder: 'BAAI/bge-small-zh-v1.5',
                style: inputStyle,
                onChange(e) {
                  setDraft(d => ({ ...d, embedding_model: e.target.value }));
                },
              })),

              mode === 'remote' && fieldBlock('base-url', t.recallBaseUrl, h('input', {
                key: 'base-url-input',
                type: 'text',
                value: draft.embedding_base_url ?? '',
                placeholder: 'http://127.0.0.1:8080/v1',
                style: inputStyle,
                onChange(e) {
                  setDraft(d => ({ ...d, embedding_base_url: e.target.value }));
                },
              })),

              mode === 'remote' && fieldBlock('api-key', t.recallApiKey, h('input', {
                key: 'api-key-input',
                type: 'password',
                value: draft.embedding_api_key ?? '',
                placeholder: ZH ? '可留空' : 'optional',
                style: inputStyle,
                onChange(e) {
                  setDraft(d => ({ ...d, embedding_api_key: e.target.value }));
                },
              })),

              mode === 'local' && fieldBlock('port', t.recallPort, h('input', {
                key: 'port-input',
                type: 'number',
                value: draft.embedding_local_port ?? 8765,
                style: inputStyle,
                onChange(e) {
                  setDraft(d => ({ ...d, embedding_local_port: e.target.value }));
                },
              })),

              mode === 'local' && fieldBlock('hf', t.recallHfEndpoint, h('input', {
                key: 'hf-input',
                type: 'text',
                value: draft.embedding_hf_endpoint ?? '',
                placeholder: 'https://hf-mirror.com',
                style: inputStyle,
                onChange(e) {
                  setDraft(d => ({ ...d, embedding_hf_endpoint: e.target.value }));
                },
              })),

              mode !== 'off' && fieldBlock('qi', t.recallQueryInstr, h('label', {
                key: 'qi-label',
                style: { display: 'flex', alignItems: 'center', gap: '8px', fontSize: '13px',
                  color: 'var(--dsw-alias-label-primary)', cursor: 'pointer' },
              }, [
                h('input', {
                  key: 'qi-check',
                  type: 'checkbox',
                  checked: draft.embedding_query_instruction !== false,
                  onChange(e) {
                    setDraft(d => ({ ...d, embedding_query_instruction: e.target.checked }));
                  },
                }),
                h('span', { key: 'qi-text' }, ZH ? '启用（BGE-zh 推荐）' : 'Enabled (recommended for BGE-zh)'),
              ])),
            ]),

            mode === 'local' && h('p', {
              key: 'dep-hint',
              style: { margin: '12px 0 0', fontSize: '11px',
                color: 'var(--dsw-alias-label-tertiary)', lineHeight: '16px' },
            }, t.recallDepHint),

            h('p', {
              key: 'save-hint',
              style: { margin: '8px 0 0', fontSize: '11px',
                color: 'var(--dsw-alias-label-tertiary)' },
            }, t.recallSaveHint),

            h('div', {
              key: 'recall-actions',
              style: { display: 'flex', flexWrap: 'wrap', gap: '8px', alignItems: 'center', marginTop: '16px' },
            }, [
              h('button', {
                key: 'save',
                onClick: saveConfig,
                disabled: saving || embBusy,
                style: {
                  ...btnBase,
                  background: saving ? 'color-mix(in srgb, #2b2b2b 50%, transparent)' : '#2b2b2b',
                  color: '#fff',
                  cursor: saving || embBusy ? 'default' : 'pointer',
                },
              }, saving ? (ZH ? '保存中…' : 'Saving…') : (ZH ? '保存配置' : 'Save')),

              mode === 'local' && h('button', {
                key: 'start',
                onClick: startEmbedding,
                disabled: embBusy || st === 'starting' || st === 'running',
                style: {
                  ...btnBase,
                  background: 'var(--dsw-alias-state-business-primary, #3b82f6)',
                  color: '#fff',
                  cursor: embBusy || st === 'running' ? 'default' : 'pointer',
                  opacity: embBusy || st === 'running' ? 0.6 : 1,
                },
              }, st === 'starting' ? t.recallStarting : t.recallStart),

              mode === 'local' && h('button', {
                key: 'stop',
                onClick: stopEmbedding,
                disabled: embBusy || st === 'stopped',
                style: {
                  ...ghostBtnStyle,
                  opacity: embBusy || st === 'stopped' ? 0.5 : 1,
                },
              }, t.recallStop),

              mode !== 'off' && h('button', {
                key: 'ping',
                onClick: pingEmbedding,
                disabled: embBusy,
                style: ghostBtnStyle,
              }, t.recallPing),

              (embMsg || saveMsg) && h('span', {
                key: 'msg',
                style: {
                  fontSize: '13px',
                  color: (embMsg || saveMsg).ok
                    ? 'var(--dsw-alias-state-success-primary)'
                    : 'var(--dsw-alias-state-error-primary)',
                },
              }, (embMsg || saveMsg).text),
            ]),
          ]),
        ]);
      }

      function renderLLMConfigTab() {
        return h(React.Fragment, { key: 'llm-tab' }, [
          h('div', { key: 'config-card', style: cardStyle }, [
            h('div', {
              key: 'config-title',
              style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                marginBottom: '16px' },
            }, [
              h('span', {
                key: 'title-text',
                style: { fontSize: '14px', fontWeight: 500,
                  color: 'var(--dsw-alias-label-primary)' },
              }, ZH ? 'LLM 配置' : 'LLM Configuration'),
              h('div', {
                key: 'config-actions',
                style: { display: 'flex', gap: '8px' },
              }, [
                h('button', {
                  key: 'set-config-path',
                  type: 'button',
                  onClick: setConfigPath,
                  style: ghostBtnStyle,
                  onMouseEnter(e) { ghostBtnHover(e, true); },
                  onMouseLeave(e) { ghostBtnHover(e, false); },
                }, [
                  icon('M4 6 L8 6 M4 10 L12 10 M4 14 L9 14 M14 4 L20 4 L20 20 L14 20 Z M16 8 L18 8 M16 12 L18 12'),
                  h('span', { key: 'label' }, ZH ? '自定义文件路径' : 'Set file path'),
                ]),
                h('button', {
                  key: 'open-config',
                  type: 'button',
                  onClick: openConfigFile,
                  style: ghostBtnStyle,
                  onMouseEnter(e) { ghostBtnHover(e, true); },
                  onMouseLeave(e) { ghostBtnHover(e, false); },
                }, [
                  icon('M9 5 L16 5 L16 12 M13 9 L9 5 M9 5 L9 12 M4 11 L8 11 M4 14 L10 14 M4 17 L12 17'),
                  h('span', { key: 'label' }, ZH ? '打开配置文件' : 'Open config'),
                ]),
              ]),
            ]),

            showPathInput && h('div', {
              key: 'path-input-row',
              style: { display: 'flex', gap: '8px', alignItems: 'center', marginBottom: '12px' },
            }, [
              h('input', {
                key: 'path-input',
                type: 'text',
                value: pathInput,
                placeholder: ZH ? '留空则用插件目录的 config.example.yaml' : 'default: plugin dir / config.example.yaml',
                style: { ...inputStyle, flex: '1 1 auto' },
                onChange(e) { setPathInput(e.target.value); },
                onKeyDown(e) { if (e.key === 'Enter') confirmConfigPath(); if (e.key === 'Escape') setShowPathInput(false); },
                onFocus(e) {
                  e.currentTarget.style.borderColor = 'var(--dsw-alias-state-business-primary)';
                  e.currentTarget.style.boxShadow = 'inset 0 0 0 0.5px var(--dsw-alias-state-business-primary)';
                },
                onBlur(e) {
                  e.currentTarget.style.borderColor = 'var(--dsw-alias-border-l4)';
                  e.currentTarget.style.boxShadow = 'none';
                },
              }),
              h('button', {
                key: 'confirm',
                type: 'button',
                onClick: confirmConfigPath,
                style: { ...ghostBtnStyle, flex: 'none' },
                onMouseEnter(e) { ghostBtnHover(e, true); },
                onMouseLeave(e) { ghostBtnHover(e, false); },
              }, ZH ? '确认' : 'OK'),
              h('button', {
                key: 'cancel',
                type: 'button',
                onClick: () => setShowPathInput(false),
                style: { ...ghostBtnStyle, flex: 'none' },
                onMouseEnter(e) { ghostBtnHover(e, true); },
                onMouseLeave(e) { ghostBtnHover(e, false); },
              }, ZH ? '取消' : 'Cancel'),
            ]),

            h('div', {
              key: 'field-grid',
              style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' },
            }, FIELDS.filter(f => f.key !== 'store_path').map(renderField)),

            h('div', {
              key: 'save-row',
              style: { display: 'flex', gap: '12px', alignItems: 'center', marginTop: '16px' },
            }, [
              h('button', {
                key: 'save',
                onClick: saveConfig,
                disabled: saving,
                style: {
                  ...btnBase,
                  background: saving
                    ? 'color-mix(in srgb, #2b2b2b 50%, transparent)'
                    : '#2b2b2b',
                  color: '#fff',
                  cursor: saving ? 'default' : 'pointer',
                },
                onMouseEnter(e) { if (!saving) primaryBtnHover(e, true); },
                onMouseLeave(e) { if (!saving) primaryBtnHover(e, false); },
              }, saving ? (ZH ? '保存中…' : 'Saving…') : (ZH ? '保存配置' : 'Save')),

              saveMsg && h('span', {
                key: 'save-status',
                style: { fontSize: '13px',
                  color: saveMsg.ok
                    ? 'var(--dsw-alias-state-success-primary)'
                    : 'var(--dsw-alias-state-error-primary)' },
              }, saveMsg.text),

              loading && h('span', {
                key: 'loading',
                style: { fontSize: '13px', marginLeft: '8px',
                  color: 'var(--dsw-alias-label-tertiary)' },
              }, ZH ? '加载配置中…' : 'Loading config…'),
            ]),
          ]),
        ]);
      }

      function renderSafetyTab() {
        return h(React.Fragment, { key: 'safety-tab' }, [
          h('div', { key: 'safety-card', style: cardStyle }, [
            h('div', {
              key: 'safety-title',
              style: { fontSize: '14px', fontWeight: 500, marginBottom: '4px',
                color: 'var(--dsw-alias-label-primary)' },
            }, t.safetyTitle),
            h('p', {
              key: 'safety-desc',
              style: { margin: '0 0 12px', fontSize: '12px',
                color: 'var(--dsw-alias-label-secondary)', lineHeight: '18px' },
            }, t.safetyDesc),
            h('div', {
              key: 'safety-grid',
              style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' },
            }, SAFETY_FIELDS.map(renderField)),
            h('div', {
              key: 'safety-hint',
              style: { fontSize: '12px', marginTop: '8px',
                color: 'var(--dsw-alias-label-tertiary)' },
            }, t.budgetHint),
            h('div', {
              key: 'safety-save-row',
              style: { display: 'flex', gap: '12px', alignItems: 'center', marginTop: '12px' },
            }, [
              h('button', {
                key: 'safety-save',
                onClick: saveConfig,
                disabled: saving,
                style: {
                  ...btnBase,
                  background: saving
                    ? 'color-mix(in srgb, #2b2b2b 50%, transparent)'
                    : '#2b2b2b',
                  color: '#fff',
                  cursor: saving ? 'default' : 'pointer',
                },
                onMouseEnter(e) { if (!saving) primaryBtnHover(e, true); },
                onMouseLeave(e) { if (!saving) primaryBtnHover(e, false); },
              }, saving ? (ZH ? '保存中…' : 'Saving…') : (ZH ? '保存安全配置' : 'Save')),
              saveMsg && h('span', {
                key: 'safety-save-status',
                style: { fontSize: '13px',
                  color: saveMsg.ok
                    ? 'var(--dsw-alias-state-success-primary)'
                    : 'var(--dsw-alias-state-error-primary)' },
              }, saveMsg.text),
            ]),
          ]),
        ]);
      }

      function renderAuditTab() {
        return h('div', { key: 'audit-card', style: cardStyle }, [
          h('div', {
            key: 'audit-header',
            style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between',
              marginBottom: '4px' },
          }, [
            h('span', {
              key: 'audit-title',
              style: { fontSize: '14px', fontWeight: 500,
                color: 'var(--dsw-alias-label-primary)' },
            }, t.auditTitle),
            h('button', {
              key: 'audit-refresh',
              type: 'button',
              onClick: () => loadAudit(),
              disabled: auditLoading,
              style: { ...ghostBtnStyle, opacity: auditLoading ? 0.5 : 1 },
              onMouseEnter(e) { if (!auditLoading) ghostBtnHover(e, true); },
              onMouseLeave(e) { if (!auditLoading) ghostBtnHover(e, false); },
            }, [
              icon('M4 4 L9 9 M4 9 L9 4 M5 16 C5 11 8 8 12 8 C16 8 19 11 19 16 M16 14 L19 16 L21 13', { size: 12 }),
              h('span', { key: 'label' }, t.auditRefresh),
            ]),
          ]),
          h('p', {
            key: 'audit-desc',
            style: { margin: '0 0 8px', fontSize: '12px',
              color: 'var(--dsw-alias-label-secondary)', lineHeight: '18px' },
          }, t.auditDesc),
          h('div', {
            key: 'audit-filters',
            style: { display: 'flex', gap: '6px', marginBottom: '10px' },
          }, ['all', 'success', 'failed', 'aborted'].map(f => {
            const labels = { all: t.auditFilterAll, success: t.auditFilterSuccess, failed: t.auditFilterFailed, aborted: t.auditFilterAborted };
            const active = auditFilter === f;
            return h('button', {
              key: 'filter-' + f,
              type: 'button',
              onClick: () => loadAudit(f),
              style: {
                ...ghostBtnStyle,
                fontSize: '11px',
                height: '24px',
                padding: '0 8px',
                background: active ? 'var(--dsw-alias-bg-layer-2)' : 'transparent',
                borderColor: active ? 'var(--dsw-alias-state-business-primary)' : 'var(--dsw-alias-border-l4)',
                color: active ? 'var(--dsw-alias-label-primary)' : 'var(--dsw-alias-label-secondary)',
              },
            }, labels[f]);
          })),
          auditRecords === null
            ? h('div', { key: 'audit-placeholder', style: { fontSize: '12px', color: 'var(--dsw-alias-label-tertiary)' } },
                ZH ? '点「刷新」加载' : 'Click refresh to load')
            : auditRecords.length === 0
              ? h('div', { key: 'audit-empty', style: { fontSize: '12px', color: 'var(--dsw-alias-label-tertiary)' } }, t.auditEmpty)
              : h('div', {
                  key: 'audit-list',
                  style: { display: 'flex', flexDirection: 'column', gap: '6px',
                    maxHeight: '400px', overflowY: 'auto' },
                }, auditRecords.map((r, i) => {
                  const statusColor = r.success
                    ? 'var(--dsw-alias-state-success-primary)'
                    : r.aborted_reason
                      ? 'var(--dsw-alias-state-warning-primary, var(--dsw-alias-state-error-primary))'
                      : 'var(--dsw-alias-state-error-primary)';
                  const statusLabel = r.success
                    ? t.done
                    : r.aborted_reason
                      ? t.stopped
                      : t.failed;
                  return h('div', {
                    key: 'audit-' + i,
                    style: {
                      fontSize: '12px', lineHeight: '18px',
                      padding: '8px 10px',
                      borderRadius: '6px',
                      background: 'var(--dsw-alias-bg-layer-2)',
                      border: '0.5px solid var(--dsw-alias-border-l4)',
                    },
                  }, [
                    h('div', { key: 'row1', style: { display: 'flex', justifyContent: 'space-between' } }, [
                      h('span', { key: 'time', style: { color: 'var(--dsw-alias-label-tertiary)' } },
                        (() => {
                          if (!r.started_at) return '';
                          const d = new Date(r.started_at);
                          return isNaN(d.getTime()) ? r.started_at : d.toLocaleString();
                        })()),
                      h('span', { key: 'status', style: { color: statusColor, fontWeight: 500 } }, statusLabel),
                    ]),
                    h('div', { key: 'row2', style: { color: 'var(--dsw-alias-label-secondary)', marginTop: '2px' } },
                      `${ZH ? '会话' : 'sessions'} ${r.sessions_read || 0} · `
                      + `${ZH ? '批次' : 'batches'} ${r.batches_processed || 0} · `
                      + `${ZH ? '调用' : 'calls'} ${r.llm_calls || 0} · `
                      + `${ZH ? 'token' : 'tokens'} ${r.total_tokens || 0} · `
                      + `${ZH ? '费用' : 'cost'} $${(r.cost || 0).toFixed(4)} · `
                      + `${ZH ? '耗时' : 'time'} ${r.duration_seconds || 0}s`),
                    r.aborted_reason && h('div', { key: 'abort', style: { color: statusColor, marginTop: '2px', fontSize: '11px' } },
                      r.aborted_reason),
                  ]);
                })),
        ]);
      }

      function renderCostTab() {
        return h('div', { key: 'cost-card', style: cardStyle }, [
          h('div', {
            key: 'cost-header',
            style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between',
              marginBottom: '4px' },
          }, [
            h('span', {
              key: 'cost-title',
              style: { fontSize: '14px', fontWeight: 500,
                color: 'var(--dsw-alias-label-primary)' },
            }, t.costTitle),
            h('button', {
              key: 'cost-refresh',
              type: 'button',
              onClick: loadCost,
              disabled: costLoading,
              style: { ...ghostBtnStyle, opacity: costLoading ? 0.5 : 1 },
              onMouseEnter(e) { if (!costLoading) ghostBtnHover(e, true); },
              onMouseLeave(e) { if (!costLoading) ghostBtnHover(e, false); },
            }, [
              icon('M4 4 L9 9 M4 9 L9 4 M5 16 C5 11 8 8 12 8 C16 8 19 11 19 16 M16 14 L19 16 L21 13', { size: 12 }),
              h('span', { key: 'label' }, t.costRefresh),
            ]),
          ]),
          h('p', {
            key: 'cost-desc',
            style: { margin: '0 0 12px', fontSize: '12px',
              color: 'var(--dsw-alias-label-secondary)', lineHeight: '18px' },
          }, t.costDesc),
          costStats && costStats.stats
            ? h('div', {
                key: 'cost-grid',
                style: { display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '12px' },
              }, [
                h('div', { key: 'cost-total', style: costStatBoxStyle },
                  h('div', { style: { fontSize: '11px', color: 'var(--dsw-alias-label-tertiary)' } }, t.costTotal),
                  h('div', { style: { fontSize: '20px', fontWeight: 600, color: 'var(--dsw-alias-state-business-primary)' } },
                    '$' + (costStats.stats.total_cost || 0).toFixed(4))),
                h('div', { key: 'cost-tokens', style: costStatBoxStyle },
                  h('div', { style: { fontSize: '11px', color: 'var(--dsw-alias-label-tertiary)' } }, t.costTokens),
                  h('div', { style: { fontSize: '20px', fontWeight: 600, color: 'var(--dsw-alias-label-primary)' } },
                    (costStats.stats.total_tokens || 0).toLocaleString())),
                h('div', { key: 'cost-runs', style: costStatBoxStyle },
                  h('div', { style: { fontSize: '11px', color: 'var(--dsw-alias-label-tertiary)' } }, t.costRuns),
                  h('div', { style: { fontSize: '20px', fontWeight: 600, color: 'var(--dsw-alias-label-primary)' } },
                    String(costStats.stats.run_count || 0))),
                h('div', { key: 'cost-avg', style: costStatBoxStyle },
                  h('div', { style: { fontSize: '11px', color: 'var(--dsw-alias-label-tertiary)' } }, t.costAvg),
                  h('div', { style: { fontSize: '20px', fontWeight: 600, color: 'var(--dsw-alias-label-primary)' } },
                    '$' + (costStats.stats.avg_cost || 0).toFixed(4))),
                h('div', { key: 'cost-calls', style: costStatBoxStyle },
                  h('div', { style: { fontSize: '11px', color: 'var(--dsw-alias-label-tertiary)' } }, t.costCalls),
                  h('div', { style: { fontSize: '20px', fontWeight: 600, color: 'var(--dsw-alias-label-primary)' } },
                    String(costStats.stats.total_llm_calls || 0))),
                h('div', { key: 'cost-avg-tokens', style: costStatBoxStyle },
                  h('div', { style: { fontSize: '11px', color: 'var(--dsw-alias-label-tertiary)' } }, ZH ? '平均 Token' : 'Avg Tokens'),
                  h('div', { style: { fontSize: '20px', fontWeight: 600, color: 'var(--dsw-alias-label-primary)' } },
                    (costStats.stats.avg_tokens || 0).toLocaleString())),
              ])
            : h('div', { key: 'cost-empty', style: { fontSize: '12px', color: 'var(--dsw-alias-label-tertiary)' } },
                costLoading ? (ZH ? '加载中…' : 'Loading…') : t.costEmpty),
        ]);
      }

      // ===== 主渲染：标题 + TabBar + 活跃 Tab 内容 =====
      // 外层撑满宿主主区域，承担纵向滚动；内层 section 限宽居中。
      // TabBar 固定在顶部（sticky），内容区在下方随 activeTab 切换。
      return h('div', {
        style: {
          height: '100%',
          minHeight: '0',
          overflowY: 'auto',
          padding: '24px 32px',
          boxSizing: 'border-box',
        },
      }, [
        h('section', {
          style: {
            display: 'flex',
            flexDirection: 'column',
            gap: '16px',
            maxWidth: '820px',
            margin: '0 auto',
            color: 'var(--dsw-alias-label-primary)',
            fontFamily: 'var(--dsw-font-family)',
          },
        }, [
          // 标题 + 描述（始终可见，不随 Tab 切换）
          h('h2', {
            key: 'title',
            style: { margin: '0', fontSize: '18px', fontWeight: 600,
              color: 'var(--dsw-alias-label-primary)' },
          }, t.title),
          h('p', {
            key: 'desc',
            style: { margin: '0', fontSize: '13px',
              color: 'var(--dsw-alias-label-secondary, #666)',
              lineHeight: '20px' },
          }, t.desc),

          // Tab 栏
          h(TabBar, { key: 'tabbar' }),

          // 活跃 Tab 的内容
          activeTab === 'run' && renderRunTab(),
          activeTab === 'llm' && renderLLMConfigTab(),
          activeTab === 'recall' && renderRecallTab(),
          activeTab === 'safety' && renderSafetyTab(),
          activeTab === 'audit' && renderAuditTab(),
          activeTab === 'cost' && renderCostTab(),
        ]),
      ]);
    }

    function formatResult(r) {
      const lines = [
        `sessions: ${r.sessions_read}`,
        `messages: ${r.messages_read}`,
        `batches: ${r.batches_processed}`,
        `extracted: ${r.items_extracted}`,
        `after dedup: ${r.items_after_dedup}`,
        `accepted: ${r.accepted}`,
        `conflicts: ${r.conflicts}`,
        `expired: ${r.expired}`,
        `decayed: ${r.decayed}`,
      ];
      if (r.llm_calls !== undefined) {
        lines.push(`llm_calls: ${r.llm_calls}`);
      }
      if (r.total_tokens !== undefined) {
        lines.push(`tokens: ${r.total_tokens} (in=${r.prompt_tokens || 0} / out=${r.completion_tokens || 0})`);
      }
      if (r.cost !== undefined) {
        lines.push(`cost: $${(r.cost || 0).toFixed(6)}`);
      }
      if (r.aborted_reason) {
        lines.push(`aborted: ${r.aborted_reason}`);
      }
      if (r.embedding_warning) {
        lines.push(`embedding: ${r.embedding_warning}`);
      }
      if (r.errors && r.errors.length) {
        lines.push('', 'errors:');
        r.errors.forEach(e => lines.push(`  ${e}`));
      }
      return lines.join('\n');
    }

    // panel id：sidebar entry 和 main slot 共用同一个 id，
    // 点击 sidebar tab 时宿主调 selectPanel(id)，main slot 里 key 匹配的组件渲染到右侧。
    const PANEL_ID = 'dreaming-memory';

    return {
      inject: ['slots'],
      apply(ctx) {
        // 配置面板：插件管理页点进插件后看到的配置 UI
        ctx.slots.inject('plugins.bundle.config', () => ctx.slots.register({
          name: 'plugins.bundle.config',
          key: '@local/dreaming-memory',
        }, ConfigPanel));

        // 主面板：sidebar tab 点击后右侧渲染的内容
        // generator 形式（function* + yield）和 plugin-manager 一致
        ctx.slots.inject('main', function* () {
          yield ctx.slots.register({
            name: 'main',
            key: PANEL_ID,
          }, ConfigPanel);
        });

        // 侧边栏 tab：id 和 main slot 的 key 一致，label 用函数（宿主会调用解析）
        ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
          name: 'sidebar.panellist',
          id: PANEL_ID,
          order: 30,
          label: () => t.title,
        }, SidebarIcon));
      },
    };
  },
});
