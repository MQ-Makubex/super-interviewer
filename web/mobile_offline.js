/* Super Interviewer V0.5 — Offline Pocket Snapshot + Direct-API (BYOK) + Sync Queue */
(function (global) {
  'use strict';

  const KEYS = {
    wsPrefix: 'si_offline_ws_v1:',
    wsList: 'si_offline_wslist_v1',
    meta: 'si_offline_meta_v1',
    queue: 'si_sync_queue_v1',
    apiCfg: 'si_mobile_api_v1',
    forceOffline: 'si_force_offline_v1',
  };

  const DEFAULT_API_CFG = {
    mode: 'gemini',
    apiKey: '',
    model: 'gemini-2.5-flash',
    baseUrl: 'https://api.deepseek.com/v1',
  };

  const BUZZWORD_PATTERNS = [
    { token: '高并发', re: /高并发/ },
    { token: '分布式事务', re: /分布式事务/ },
    { token: '最终一致性', re: /最终一致性/ },
    { token: '解耦', re: /解耦/ },
    { token: '微服务拆分', re: /微服务拆分|拆分微服务/ },
    { token: '性能优化', re: /性能优化|大幅提升/ },
    { token: '高可用', re: /高可用/ },
    { token: '端到端', re: /端到端/ },
    { token: 'eventual consistency', re: /eventual consistency/i },
    { token: 'high availability', re: /high availability/i },
    { token: 'microservices', re: /microservices/i },
    { token: 'decoupled', re: /decoupled/i },
  ];

  const CONCRETE_RE = /(\d+(?:\.\d+)?\s*(?:%|ms|s|秒|分|MB|GB|万|倍|QPS|TPS|张|框|条|行|次))|(:[0-9]+)|([A-Za-z_][A-Za-z0-9_]*\.(?:java|py|ts|js|go|sql))|(唯一约束|幂等|状态机|回滚|熔断|降级|限流|对账|死信|重试|锁|索引|事务|idempotent|unique key|rollback|retry|timeout|circuit breaker|rate limit|reconcil)/i;

  function genOpId(prefix) {
    return `${prefix}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  }

  function safeGet(key, fallback) {
    try {
      const raw = global.localStorage.getItem(key);
      if (raw == null) return fallback;
      return JSON.parse(raw);
    } catch (_) {
      return fallback;
    }
  }

  function safeSet(key, val) {
    try {
      global.localStorage.setItem(key, JSON.stringify(val));
      return true;
    } catch (_) {
      return false;
    }
  }

  function nowStr() {
    const d = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function todayIso() {
    return new Date().toISOString().slice(0, 10);
  }

  function addDaysIso(days) {
    const d = new Date();
    d.setDate(d.getDate() + days);
    return d.toISOString().slice(0, 10);
  }

  /* ==== Snapshot Cache ==== */
  function saveWorkspaceCache(ws, wsList) {
    if (!ws || !ws.workspace_id) return false;
    const ok = safeSet(KEYS.wsPrefix + ws.workspace_id, ws);
    if (Array.isArray(wsList) && wsList.length) {
      safeSet(KEYS.wsList, wsList);
    }
    const qCount = (ws.nodes || []).reduce((acc, n) => acc + ((n.sub_questions || []).length || 1), 0);
    safeSet(KEYS.meta, {
      lastCachedAt: nowStr(),
      lastWorkspaceId: ws.workspace_id,
      lastWorkspaceTitle: ws.title || ws.workspace_id,
      nodeCount: (ws.nodes || []).length,
      questionCount: qCount,
    });
    return ok;
  }

  function loadWorkspaceCache(wsId) {
    const meta = safeGet(KEYS.meta, null);
    const id = wsId || (meta && meta.lastWorkspaceId) || 'personal';
    return safeGet(KEYS.wsPrefix + id, null) || safeGet(KEYS.wsPrefix + 'personal', null) || safeGet(KEYS.wsPrefix + 'demo', null);
  }

  function loadWorkspaceListCache() {
    const list = safeGet(KEYS.wsList, []);
    return Array.isArray(list) ? list : [];
  }

  function getCacheMeta() {
    return safeGet(KEYS.meta, null);
  }

  function exportSnapshotJson(workspace) {
    const payload = {
      schema: 'super-interviewer-pocket-v1',
      exported_at: nowStr(),
      workspace: workspace || null,
      queue: getQueue(),
    };
    return JSON.stringify(payload, null, 2);
  }

  function parseSnapshotJson(rawText) {
    const obj = JSON.parse(String(rawText || ''));
    if (obj && obj.workspace && Array.isArray(obj.workspace.nodes)) {
      return {
        workspace: obj.workspace,
        queue: Array.isArray(obj.queue) ? obj.queue : [],
      };
    }
    if (obj && Array.isArray(obj.nodes)) {
      return { workspace: obj, queue: [] };
    }
    throw new Error('JSON 格式不匹配：需要包含 workspace.nodes');
  }

  /* ==== Sync Queue ==== */
  function getQueue() {
    const q = safeGet(KEYS.queue, []);
    return Array.isArray(q) ? q : [];
  }

  function enqueueOp(op) {
    const q = getQueue();
    const item = Object.assign({ op_id: genOpId(op.type || 'op'), created_at: nowStr() }, op);
    q.push(item);
    safeSet(KEYS.queue, q.slice(-300));
    return item;
  }

  function removeOpsByIds(ids) {
    const drop = new Set(ids || []);
    const next = getQueue().filter((x) => !drop.has(x.op_id));
    safeSet(KEYS.queue, next);
    return next;
  }

  function clearQueue() {
    safeSet(KEYS.queue, []);
  }

  /* ==== Direct API Config (BYOK, stored ONLY in browser localStorage) ==== */
  function loadApiConfig() {
    const saved = safeGet(KEYS.apiCfg, {});
    return Object.assign({}, DEFAULT_API_CFG, saved && typeof saved === 'object' ? saved : {});
  }

  function saveApiConfig(cfg) {
    const merged = Object.assign({}, DEFAULT_API_CFG, loadApiConfig(), cfg || {});
    merged.apiKey = String(merged.apiKey || '').trim();
    merged.model = String(merged.model || 'gemini-2.5-flash').trim();
    merged.baseUrl = String(merged.baseUrl || DEFAULT_API_CFG.baseUrl).trim().replace(/\/+$/, '');
    safeSet(KEYS.apiCfg, merged);
    return merged;
  }

  function getForceOffline() {
    return Boolean(safeGet(KEYS.forceOffline, false));
  }

  function setForceOffline(flag) {
    safeSet(KEYS.forceOffline, Boolean(flag));
  }

  /* ==== Offline Cheatsheet (JS port of core/exam.py::build_cheatsheet) ==== */
  function getActiveSq(node) {
    const sqs = (node && node.sub_questions) || [];
    if (!sqs.length) return null;
    return sqs.find((q) => q.qid === node.active_qid) || sqs[0];
  }

  function buildOfflineCheatsheet(workspace, lang) {
    const ws = workspace || { workspace_id: 'offline', title: '离线口袋', nodes: [], blind_spots: [], honesty_rules: [] };
    const nodes = ws.nodes || [];
    const redlines = [];
    const pinnedRemedies = [];
    const powerScripts = [];

    for (const n of nodes) {
      const sq = getActiveSq(n) || {};
      if (n.tier_zone === 'defensibility_risk') {
        redlines.push({
          node_id: n.id,
          title: n.title,
          anchors: (n.anchors || []).slice(0, 4),
          safe_line: String(sq.forged_from_my_words || sq.oral_script || (n.backfill_pack && n.backfill_pack.framing) || '').slice(0, 180),
        });
      }
      if (n.pinned_review) {
        pinnedRemedies.push({
          node_id: n.id,
          title: n.title,
          line: String(sq.forged_from_my_words || sq.oral_script || '').slice(0, 160),
        });
      }
      for (const s of n.sub_questions || []) {
        const script = String(s.forged_from_my_words || ((s.unlocked || s.practiced) ? s.oral_script : '') || '').trim();
        if (script && powerScripts.length < 8) {
          powerScripts.push({
            node_id: n.id,
            title: String(s.title || n.title),
            script: script.slice(0, 220),
          });
        }
      }
    }

    const recentSpots = [...(ws.blind_spots || [])].reverse().slice(0, 6);
    const blob = [
      ...powerScripts.map((p) => p.script),
      ...nodes.map((n) => (n.anchors || []).join(' ')),
    ].join(' ');
    const metrics = [];
    const re = /\b\d+(?:\.\d+)?(?:%|ms|s|GB|MB|万|亿|倍|QPS)\b/g;
    let m;
    while ((m = re.exec(blob)) !== null) {
      if (!metrics.includes(m[0])) metrics.push(m[0]);
      if (metrics.length >= 12) break;
    }

    const lines = [
      '---',
      `date: ${todayIso()}`,
      `workspace: ${ws.workspace_id || 'offline'}`,
      'tags: [interview-cheatsheet, emergency, offline]',
      '---',
      '',
      `# 考前 15 分钟一页纸急救卡 · ${ws.title || ''}`,
      '',
      '## 一、🔴 穿帮雷区与诚实护栏',
    ];
    for (const r of ws.honesty_rules || []) lines.push(`- ${r}`);
    for (const rl of redlines) lines.push(`- **[${rl.node_id}] ${rl.title}**：${rl.safe_line || '严守实绩边界'}`);
    lines.push('', '## 二、🔥 回马枪与近期高频盲区');
    for (const pr of pinnedRemedies) lines.push(`- **[${pr.node_id}] ${pr.title}**：${pr.line}`);
    for (const sp of recentSpots) lines.push(`- \`[${sp.node || ''}]\` ${sp.text || ''}`);
    lines.push('', '## 三、🗣️ 30 秒王牌金句 & 硬数字');
    if (metrics.length) lines.push(`- **核心硬数字**：${metrics.join(' · ')}`);
    for (const ps of powerScripts) lines.push(`- **[${ps.node_id}] ${ps.title}**：${ps.script}`);

    return {
      workspace_id: ws.workspace_id || 'offline',
      title: ws.title || '',
      generated_at: nowStr() + '（离线本地缓存）',
      honesty_rules: ws.honesty_rules || [],
      redlines,
      pinned_remedies: pinnedRemedies,
      recent_spots: recentSpots,
      power_scripts: powerScripts,
      hard_metrics: metrics,
      markdown: lines.join('\n') + '\n',
      lang: lang || 'zh',
    };
  }

  /* ==== Direct-API Helpers (Gemini & OpenAI-compatible) ==== */
  function detectBuzzwords(text) {
    const t = String(text || '');
    if (!t || CONCRETE_RE.test(t)) return [];
    const hits = [];
    for (const item of BUZZWORD_PATTERNS) {
      if (item.re.test(t)) hits.push(item.token);
      if (hits.length >= 3) break;
    }
    return hits;
  }

  function extractJsonObject(rawText) {
    const s = String(rawText || '').trim();
    const fenced = s.match(/```(?:json)?\s*([\s\S]*?)```/i);
    const cand = fenced ? fenced[1].trim() : s;
    try {
      return JSON.parse(cand);
    } catch (_) {
      const start = cand.indexOf('{');
      const end = cand.lastIndexOf('}');
      if (start >= 0 && end > start) {
        try {
          return JSON.parse(cand.slice(start, end + 1));
        } catch (__) {
          return null;
        }
      }
      return null;
    }
  }

  async function callDirectLlm(cfg, systemPrompt, userPrompt, expectJson) {
    const mode = cfg.mode || 'gemini';
    const key = String(cfg.apiKey || '').trim();
    if (!key) throw new Error('未填写外出 API Key');

    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 35000);
    try {
      if (mode === 'gemini') {
        const model = encodeURIComponent(cfg.model || 'gemini-2.5-flash');
        const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(key)}`;
        const body = {
          systemInstruction: { parts: [{ text: systemPrompt }] },
          contents: [{ role: 'user', parts: [{ text: userPrompt }] }],
          generationConfig: Object.assign(
            { temperature: 0.4, maxOutputTokens: 1200 },
            expectJson ? { responseMimeType: 'application/json' } : {}
          ),
        };
        const res = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
          signal: ctrl.signal,
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error((data.error && data.error.message) || `Gemini HTTP ${res.status}`);
        }
        const parts = (data.candidates && data.candidates[0] && data.candidates[0].content && data.candidates[0].content.parts) || [];
        return parts.map((p) => p.text || '').join('').trim();
      }

      const base = String(cfg.baseUrl || DEFAULT_API_CFG.baseUrl).replace(/\/+$/, '');
      const url = `${base}/chat/completions`;
      const body = {
        model: cfg.model || 'deepseek-chat',
        temperature: 0.4,
        messages: [
          { role: 'system', content: systemPrompt },
          { role: 'user', content: userPrompt },
        ],
      };
      if (expectJson) body.response_format = { type: 'json_object' };
      const res = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${key}`,
        },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error((data.error && data.error.message) || `API HTTP ${res.status}`);
      }
      return String((data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content) || '').trim();
    } finally {
      clearTimeout(timer);
    }
  }

  async function pingDirectApi(cfg) {
    const activeCfg = cfg || loadApiConfig();
    if (activeCfg.mode === 'offline_only') {
      return { ok: true, message: '当前为纯离线刷题模式（不调用 API，零费用）' };
    }
    if (!String(activeCfg.apiKey || '').trim()) {
      return { ok: false, message: '请先填写 API Key（Gemini 可在 Google AI Studio 免费领取会员额度）' };
    }
    const text = await callDirectLlm(
      activeCfg,
      'You are a concise health-check responder. Reply in one short line.',
      'Reply strictly: OK',
      false
    );
    return { ok: true, message: `✅ 直连成功（${activeCfg.mode} / ${activeCfg.model}）：${text.slice(0, 40)}` };
  }

  function applyTurnToWorkspace(workspace, node, activeSq, params, evalResult, usedDirectApi) {
    const wasUntested = (node.level || 0) === 0;
    const isFirstBlindAttempt = wasUntested && !params.explicitReveal && !params.teachBackfill && Boolean(params.answer);
    const rb = Object.assign(
      { principle_ok: false, evidence_ok: false, fallback_ok: false, honesty_ok: true },
      node.rubric || {},
      evalResult.rubric || {}
    );
    const allGreen = Boolean(rb.principle_ok && rb.evidence_ok && rb.fallback_ok && rb.honesty_ok);
    const buzz = Array.isArray(evalResult.buzzword_traps) ? evalResult.buzzword_traps : [];
    const score = typeof evalResult.score === 'number' ? Math.max(0, Math.min(100, Math.round(evalResult.score))) : null;

    let newLevel = node.level || 0;
    let fastTracked = false;
    if (isFirstBlindAttempt && score !== null && score >= 82 && allGreen && buzz.length === 0) {
      newLevel = Math.max(newLevel, 4);
      fastTracked = true;
    } else if (score !== null) {
      if (params.isOralFinal && score >= 80 && allGreen) newLevel = Math.max(newLevel, 4);
      else if (score >= 78 && allGreen) newLevel = Math.max(newLevel, 3);
      else if (score >= 60) newLevel = Math.max(newLevel, 2);
      else if (score > 0) newLevel = Math.max(newLevel, 1);
    }

    const leveledUp = newLevel > (node.level || 0);
    node.level = newLevel;
    node.rubric = rb;
    node.last_practiced_at = todayIso();
    node.next_review_at = addDaysIso(newLevel >= 4 ? 3 : 1);
    if (score !== null) {
      node.after_score = score;
      if (node.before_score == null && params.answer) {
        node.before_score = score;
        node.before_answer = String(params.answer).slice(0, 280);
      }
    }
    if (Array.isArray(evalResult.after_skeleton) && evalResult.after_skeleton.length) {
      node.after_skeleton = evalResult.after_skeleton.slice(0, 6).map(String);
    }

    const userMsg = params.answer || (params.explicitReveal ? '（请求直接点透）' : (params.teachBackfill ? '（请求 +1 级补课）' : ''));
    node.history = node.history || [];
    if (userMsg) {
      node.history.push({ role: 'user', text: userMsg, is_oral_final: Boolean(params.isOralFinal), offline_sync: true });
    }
    const turnPayload = {
      role: 'interviewer',
      ack: String(evalResult.ack || ''),
      next_question: String(evalResult.next_question || ''),
      reveal_explanation: String(evalResult.reveal_explanation || ''),
      honesty_warning: String(evalResult.honesty_warning || ''),
      buzzword_traps: buzz,
      score,
      offline_sync: true,
    };
    node.history.push(turnPayload);

    if (activeSq) {
      activeSq.unlocked = true;
      activeSq.practiced = true;
      if (score !== null) {
        activeSq.best_score = activeSq.best_score == null ? score : Math.max(activeSq.best_score, score);
      }
      if (evalResult.your_voice_oral_script) activeSq.forged_from_my_words = String(evalResult.your_voice_oral_script);
      if (evalResult.flaw_diagnosis) activeSq.last_flaw_diagnosis = String(evalResult.flaw_diagnosis);
    }

    workspace.sessions_count = (workspace.sessions_count || 0) + 1;
    saveWorkspaceCache(workspace, null);

    enqueueOp({
      type: 'drill_sync',
      workspace_id: workspace.workspace_id,
      node_id: node.id,
      sub_qid: activeSq ? activeSq.qid : '',
      answer: userMsg,
      is_oral_final: Boolean(params.isOralFinal),
      turn: turnPayload,
      score,
      new_level: newLevel,
      rubric: rb,
      forged_from_my_words: (activeSq && activeSq.forged_from_my_words) || '',
      last_flaw_diagnosis: (activeSq && activeSq.last_flaw_diagnosis) || '',
      after_skeleton: node.after_skeleton || [],
      used_direct_api: Boolean(usedDirectApi),
    });

    return {
      node,
      fast_tracked: fastTracked,
      leveled_up: leveledUp,
      new_level: newLevel,
      turn: turnPayload,
      used_direct_api: Boolean(usedDirectApi),
      workspace_summary: {
        sessions_count: workspace.sessions_count,
        blind_spots: workspace.blind_spots || [],
      },
    };
  }

  async function runDirectDrillTurn(params) {
    const cfg = params.cfg || loadApiConfig();
    const { workspace, node, activeSq, answer, persona, lang, explicitReveal, isOralFinal, teachBackfill } = params;
    const buzz = detectBuzzwords(answer);
    const hasKey = cfg.mode !== 'offline_only' && Boolean(String(cfg.apiKey || '').trim());

    if (!hasKey) {
      const refOral = (activeSq && (activeSq.forged_from_my_words || activeSq.oral_script)) || (node.backfill_pack && node.backfill_pack.framing) || '已解锁本题参考答案与口语稿，对照自查后可直接记下思考笔记。';
      const offlineEval = {
        ack: explicitReveal
          ? '📴 离线口袋已为你点透并解锁本题口语稿（未配外出 API Key，零流量消耗）。'
          : teachBackfill
            ? '📴 离线口袋已展开本题 +1 级补课要点与 30 秒口语标杆。'
            : (buzz.length
              ? `📴 已本地记录你的回答（检测到黑话：${buzz.join('、')}，建议补上具体数字/护栏）。已为你解锁口语标杆对照！`
              : '📴 已本地记录你的回答并解锁 30 秒口语标杆。回家连上 Mac 后可一键同步战绩！'),
        next_question: '对照「🔓 破绽&人话锻造卡」自查漏掉哪句硬护栏；想外出实时 AI 追问可在「离线/更多」填入 Gemini API Key。',
        reveal_explanation: explicitReveal || teachBackfill ? refOral : '',
        honesty_warning: '',
        buzzword_traps: buzz,
        score: null,
        rubric: node.rubric || {},
        flaw_diagnosis: buzz.length ? `离线拦截到空洞术语（${buzz.join('、')}），缺少具体阈值/源码或回滚兜底。` : '',
        your_voice_oral_script: '',
        after_skeleton: node.after_skeleton || [],
      };
      return applyTurnToWorkspace(workspace, node, activeSq, params, offlineEval, false);
    }

    const langRule = lang === 'en'
      ? 'Respond in Simple Spoken Engineering English (active voice, short punchy sentences, everyday engineering words).'
      : 'Respond in blunt, plain-spoken Chinese (senior engineer tone, zero fluff, zero AI corporate prose).';
    const systemPrompt = [
      'You are Super Interviewer, a sharp Socratic technical interviewer.',
      `Persona lens: ${persona || 'architect'}.`,
      langRule,
      'Ask AT MOST ONE follow-up question in next_question.',
      'Return STRICT JSON ONLY with keys:',
      '{"ack":string,"next_question":string,"score":0-100,"rubric":{"principle_ok":bool,"evidence_ok":bool,"fallback_ok":bool,"honesty_ok":bool},"flaw_diagnosis":string,"your_voice_oral_script":string,"honesty_warning":string,"reveal_explanation":string,"after_skeleton":[string,string,string]}',
      'In your_voice_oral_script, rewrite the candidate answer into a crisp 30-second spoken version grounded in their own words.',
    ].join('\n');
    const userPrompt = [
      `Stage: [${node.id}] ${node.title}`,
      `Anchors: ${(node.anchors || []).join(' | ')}`,
      `Current Question: ${(activeSq && activeSq.question) || node.opening_question || ''}`,
      `Reference Guide (for grading only): ${String((activeSq && activeSq.reference_answer) || '').slice(0, 900)}`,
      `Mode: explicit_reveal=${Boolean(explicitReveal)}, teach_backfill=${Boolean(teachBackfill)}, is_oral_final=${Boolean(isOralFinal)}`,
      `Buzzwords flagged locally: ${buzz.join(', ') || 'none'}`,
      `Candidate Answer: ${answer || '(requested reveal/backfill)'}`,
    ].join('\n');

    const raw = await callDirectLlm(cfg, systemPrompt, userPrompt, true);
    const parsed = extractJsonObject(raw) || {
      ack: raw.slice(0, 600),
      next_question: '',
      score: null,
      rubric: node.rubric || {},
      flaw_diagnosis: '',
      your_voice_oral_script: '',
      honesty_warning: '',
      reveal_explanation: explicitReveal ? raw.slice(0, 600) : '',
      after_skeleton: [],
    };
    parsed.buzzword_traps = buzz;
    return applyTurnToWorkspace(workspace, node, activeSq, params, parsed, true);
  }

  /* ==== Offline Queue Helpers for Debrief & Brag ==== */
  function queueOfflineDebrief(workspace, { company_tag, raw_debrief, lang }) {
    const clean = String(raw_debrief || '').trim();
    if (!clean) throw new Error('请填写刚才真机卡壳的问题');
    const company = String(company_tag || '真机复盘').trim();
    const nid = `REV-L${String((workspace.nodes || []).length + 1).padStart(2, '0')}`;
    const localNode = {
      id: nid,
      track: 'B',
      title: `${company} · 离线回马枪`,
      anchors: [company, '待同步Mac关联源码'],
      level: 1,
      tier_zone: 'defensibility_risk',
      pinned_review: true,
      opening_question: clean.slice(0, 140),
      history: [],
      rubric: { principle_ok: false, evidence_ok: false, fallback_ok: false, honesty_ok: true },
      sub_questions: [{
        qid: `${nid}-Q01`,
        title: clean.slice(0, 32),
        question: clean.slice(0, 160),
        is_core: true,
        unlocked: true,
        practiced: false,
        my_reflection: clean,
        reference_answer: '（离线暂存：回家连上 Mac 同步后，将自动关联本地源码并生成正式 REV 补救卡）',
        oral_script: clean.slice(0, 160),
        forged_from_my_words: '',
        last_flaw_diagnosis: '离线已抓包留存，同步回 Mac 后自动完成源码核对与 SQLite 标星。',
      }],
      active_qid: `${nid}-Q01`,
    };
    workspace.nodes.unshift(localNode);
    saveWorkspaceCache(workspace, null);
    enqueueOp({ type: 'debrief', workspace_id: workspace.workspace_id, company_tag: company, raw_debrief: clean, lang: lang || 'zh' });
    return { node: localNode, queued: true };
  }

  function queueOfflineBrag(workspace, { raw_story, lang }) {
    const clean = String(raw_story || '').trim();
    if (!clean) throw new Error('请填写 30 秒战功口述');
    const nid = `BRAG-L${String((workspace.nodes || []).length + 1).padStart(2, '0')}`;
    const localNode = {
      id: nid,
      track: 'REPO',
      title: `离线战功 · ${clean.slice(0, 18)}`,
      anchors: ['离线暂存', '待同步Mac'],
      level: 2,
      tier_zone: 'grounded',
      pinned_review: false,
      opening_question: `用 30 秒讲讲这段战功的排查与结果：${clean.slice(0, 80)}`,
      history: [],
      rubric: { principle_ok: true, evidence_ok: false, fallback_ok: false, honesty_ok: true },
      sub_questions: [{
        qid: `${nid}-Q01`,
        title: clean.slice(0, 28),
        question: `用 30 秒讲讲：${clean.slice(0, 120)}`,
        is_core: true,
        unlocked: true,
        practiced: false,
        my_reflection: clean,
        reference_answer: clean,
        oral_script: clean,
      }],
      active_qid: `${nid}-Q01`,
    };
    workspace.nodes.push(localNode);
    saveWorkspaceCache(workspace, null);
    enqueueOp({ type: 'brag', workspace_id: workspace.workspace_id, raw_story: clean, lang: lang || 'zh' });
    const md = `---\ndate: ${todayIso()}\ntags: [brag-doc, offline-draft]\n---\n\n# ${localNode.title}\n\n${clean}\n`;
    return { node: localNode, obsidian_markdown: md, queued: true };
  }

  function saveDraft(key, text) {
    try {
      const k = 'si_draft_v1:' + String(key || 'default');
      if (!text) global.localStorage.removeItem(k);
      else global.localStorage.setItem(k, String(text));
    } catch (_) {}
  }

  function loadDraft(key) {
    try {
      return global.localStorage.getItem('si_draft_v1:' + String(key || 'default')) || '';
    } catch (_) {
      return '';
    }
  }

  function clearDraft(key) {
    saveDraft(key, '');
  }

  function startOfflineExam(workspace, opts) {
    const o = opts || {};
    const nodes = (workspace && workspace.nodes) || [];
    if (!nodes.length) throw new Error('离线题库为空，请先连一次 Mac 缓存题库');
    const cfg = loadApiConfig();
    if (cfg.mode === 'offline_only' || !String(cfg.apiKey || '').trim()) {
      throw new Error('离线盲测需要外出 API Key，请先到「我的」填入 Gemini Key（连 Mac 则零 Key 可用）');
    }
    const ranked = [...nodes].sort((a, b) => {
      const score = (n) => (n.pinned_review ? 100 : 0) + (n.tier_zone === 'defensibility_risk' ? 60 : 0) + (5 - (n.level || 0)) * 5;
      return score(b) - score(a);
    });
    const picked = ranked.slice(0, 5);
    const first = picked[0];
    const firstQ = (getActiveSq(first) && getActiveSq(first).question) || first.opening_question || first.title;
    const intro = o.lang === 'en'
      ? `30-minute blind mock (offline Direct-API). No hints, no labels. First question:\n\n${firstQ}`
      : `30 分钟全真盲盒模考已开始（离线直连 API）。不亮题签、无提示，直接开打第一题：\n\n${firstQ}`;
    return {
      exam_id: genOpId('oex'),
      offline: true,
      status: 'active',
      lang: o.lang || 'zh',
      persona: o.persona || 'architect',
      duration_sec: (o.duration_min || 30) * 60,
      max_turns: picked.length,
      queue: picked.map((n) => n.id),
      queue_nodes: picked.map((n) => ({
        id: n.id,
        title: n.title,
        anchors: (n.anchors || []).slice(0, 4),
        question: (getActiveSq(n) && getActiveSq(n).question) || n.opening_question || n.title,
      })),
      turns: [{ role: 'interviewer', text: intro }],
      records: [],
      verdict: null,
    };
  }

  async function runOfflineExamTurn(examState, answer, cfg) {
    const activeCfg = cfg || loadApiConfig();
    const idx = examState.records.length;
    const curNode = examState.queue_nodes[Math.min(idx, examState.queue_nodes.length - 1)];
    const nextNode = examState.queue_nodes[idx + 1] || null;
    const buzz = detectBuzzwords(answer);
    const langRule = examState.lang === 'en'
      ? 'Respond in crisp Simple Spoken Engineering English.'
      : 'Respond in blunt, plain-spoken Chinese (senior Bar Raiser tone).';
    const sys = [
      'You are a strict Bar Raiser running a blind mock interview.',
      langRule,
      'Grade the candidate answer strictly (0-100) and reply with ONE terse line + the next question.',
      'Return STRICT JSON ONLY: {"score":number,"flaw":string,"reply":string}',
    ].join('\n');
    const usr = [
      `Current topic (hidden from candidate): [${curNode.id}] ${curNode.title} (${curNode.anchors.join(', ')})`,
      `Question asked: ${curNode.question}`,
      `Candidate answer: ${answer}`,
      `Local buzzwords detected: ${buzz.join(', ') || 'none'}`,
      nextNode ? `Next topic to transition into: ${nextNode.title} — ${nextNode.question}` : 'This is the final round; acknowledge briefly without asking a new question.',
    ].join('\n');

    const raw = await callDirectLlm(activeCfg, sys, usr, true);
    const parsed = extractJsonObject(raw) || { score: 65, flaw: '', reply: raw.slice(0, 400) };
    const score = typeof parsed.score === 'number' ? Math.max(0, Math.min(100, Math.round(parsed.score))) : 65;

    examState.turns.push({ role: 'user', text: answer });
    examState.records.push({
      node_id: curNode.id,
      title: curNode.title,
      score,
      flaw: String(parsed.flaw || ''),
      buzzwords: buzz,
    });
    examState.turns.push({ role: 'interviewer', text: String(parsed.reply || (nextNode ? nextNode.question : '本轮结束，正在出判决。')) });

    if (examState.records.length >= examState.max_turns) {
      return finishOfflineExam(examState, activeCfg);
    }
    return examState;
  }

  async function finishOfflineExam(examState, cfg) {
    if (examState.status === 'finished' && examState.verdict) return examState;
    const activeCfg = cfg || loadApiConfig();
    const avg = examState.records.length
      ? Math.round(examState.records.reduce((s, r) => s + (r.score || 0), 0) / examState.records.length)
      : 0;
    const weakIds = [...examState.records]
      .sort((a, b) => a.score - b.score)
      .filter((r) => r.score < 78)
      .map((r) => r.node_id)
      .slice(0, 3);
    const fallbackDecision = avg >= 86 ? 'Strong Hire' : avg >= 76 ? 'Hire' : avg >= 62 ? 'Weak Hire' : 'No Hire';
    let verdict = {
      decision: fallbackDecision,
      overall_score: avg,
      summary: examState.lang === 'en' ? `Offline blind mock completed (${examState.records.length} rounds).` : `离线盲盒模考完成，共 ${examState.records.length} 轮。`,
      hire_signals: examState.records.filter((r) => r.score >= 76).map((r) => `[${r.node_id}] ${r.title} (${r.score})`),
      kill_shots: examState.records.filter((r) => r.score < 72).map((r) => `[${r.node_id}] ${r.flaw || '深度证据或兜底不足'} (${r.score})`),
      prescription_node_ids: weakIds.length ? weakIds : examState.queue.slice(0, 2),
    };
    if (examState.records.length && activeCfg.mode !== 'offline_only' && activeCfg.apiKey) {
      try {
        const raw = await callDirectLlm(
          activeCfg,
          'You are a Bar Raiser hiring committee chair. Return STRICT JSON ONLY: {"decision":"Strong Hire"|"Hire"|"Weak Hire"|"No Hire","overall_score":number,"summary":string,"hire_signals":[string],"kill_shots":[string]}',
          `Records: ${JSON.stringify(examState.records)}`,
          true
        );
        const p = extractJsonObject(raw);
        if (p && p.decision) {
          verdict = Object.assign(verdict, p, { prescription_node_ids: weakIds.length ? weakIds : examState.queue.slice(0, 2) });
        }
      } catch (_) {}
    }
    examState.status = 'finished';
    examState.verdict = verdict;
    return examState;
  }

  global.SIMobile = {
    saveWorkspaceCache,
    loadWorkspaceCache,
    loadWorkspaceListCache,
    getCacheMeta,
    exportSnapshotJson,
    parseSnapshotJson,
    getQueue,
    enqueueOp,
    removeOpsByIds,
    clearQueue,
    loadApiConfig,
    saveApiConfig,
    getForceOffline,
    setForceOffline,
    saveDraft,
    loadDraft,
    clearDraft,
    buildOfflineCheatsheet,
    pingDirectApi,
    runDirectDrillTurn,
    startOfflineExam,
    runOfflineExamTurn,
    finishOfflineExam,
    queueOfflineDebrief,
    queueOfflineBrag,
    detectBuzzwords,
  };
})(window);
