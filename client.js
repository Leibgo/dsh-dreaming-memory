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
          done: '✓ 完成',
          failed: '✗ 失败',
          resultTitle: '运行结果',
          errorTitle: '错误',
          depHintTitle: '缺少 Python 依赖',
          depHintBody: 'Pipeline 需要 pyyaml 和 zstandard。在插件目录（run_from_config.py 所在目录）执行：',
        }
      : {
          title: 'Dreaming memory',
          desc: 'Offline memory extraction from DSH session logs. Trigger a run below.',
          run: 'Run now',
          running: 'Running…',
          done: '✓ done',
          failed: '✗ failed',
          resultTitle: 'Result',
          errorTitle: 'Error',
          depHintTitle: 'Missing Python dependency',
          depHintBody: 'Pipeline needs pyyaml and zstandard. Run this in the plugin directory (where run_from_config.py lives):',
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
        try {
          const resp = await fetch('/api/dreaming-run', { method: 'POST' });
          const res = await safeJson(resp);
          if (res.ok && res.stdout) {
            try {
              setResult(JSON.parse(res.stdout));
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

      const cardStyle = {
        border: '0.5px solid var(--dsw-alias-settings-card-stroke)',
        borderRadius: '8px',
        background: 'var(--dsw-alias-settings-card-fill)',
        padding: '24px',
        boxShadow: '0 4px 12px rgba(0,0,0,0.05)',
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

      // 外层：撑满宿主主区域，承担上下留白与纵向滚动；
      // 内层 section 限宽并水平居中。与其它插件主面板的留白习惯一致。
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
            gap: '12px',
            maxWidth: '760px',
            margin: '0 auto',
            color: 'var(--dsw-alias-label-primary)',
            fontFamily: 'var(--dsw-font-family)',
          },
        }, [
        // 标题 + 描述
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

        // 配置表单卡片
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
              // 自定义文件路径：弹输入框，读该文件回填配置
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
              // 打开配置文件：在 Finder 中 reveal config.yaml（不存在则自动创建）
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

          // 自定义文件路径输入框（点按钮后展开）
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

          // 所有字段统一进一个两列 CSS Grid；长文本字段 span: true 跨两列
          // store_path 单独提到运行卡片里渲染，不在这里
          h('div', {
            key: 'field-grid',
            style: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '16px' },
          }, FIELDS.filter(f => f.key !== 'store_path').map(renderField)),

          // 保存按钮 + 状态
          h('div', {
            key: 'save-row',
            style: { display: 'flex', gap: '12px', alignItems: 'center', marginTop: '16px' },
          }, [
            // 按钮：深灰黑底（#2b2b2b），hover 更深；禁用态半透明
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
              // 更换存储路径（弹原生目录选择器）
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
              // 打开当前记忆文件夹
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

          // 记忆存储路径：输入框（按钮已移到标题行）
          // 改完点「保存路径」生效，再点「立即运行」落盘到新路径
          renderStorePathField(),

          h('div', {
            key: 'actions',
            style: { display: 'flex', gap: '12px', alignItems: 'center', marginTop: '8px' },
          }, [
            // 保存配置（含路径）：复用配置卡片的 saveConfig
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

        // 结果（直接返回的）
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

        // 依赖缺失提示：stderr 里匹配 No module named 时给安装命令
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
            ? 'cd <插件目录>\npython3.11 -m venv .venv\n.venv/bin/pip install pyyaml zstandard\n\n# Windows PowerShell:\ncd <插件目录>\npy -3.11 -m venv .venv\n.venv\\Scripts\\pip install pyyaml zstandard'
            : 'cd <plugin dir>\npython3.11 -m venv .venv\n.venv/bin/pip install pyyaml zstandard\n\n# Windows PowerShell:\ncd <plugin dir>\npy -3.11 -m venv .venv\n.venv\\Scripts\\pip install pyyaml zstandard'),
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
