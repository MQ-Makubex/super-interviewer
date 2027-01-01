/* Super Interviewer V1.0 — Modular Frontend Controller (Zero Dependencies) */
(function () {
  'use strict';

  const LEVEL_LABELS = { 0: '未摸底', 1: '模糊印象', 2: '提示能顺', 3: '逻辑已通', 4: '可上场', 5: '抗压王牌' };
  const ZONE_BADGES = {
    grounded: { text: '实绩验真', cls: 'mb-pine' },
    stretch_plus_one: { text: '+1级补课', cls: 'mb-gold' },
    defensibility_risk: { text: '穿帮雷区', cls: 'mb-brick' },
    overreach: { text: '超纲', cls: 'mb-brick' },
  };

  const state = {
    workspaces: [], workspaceId: '', workspace: null,
    personas: [], personaId: 'architect',
    providers: [], providerId: 'mock',
    activeNodeId: '', renderedSandboxNodeId: '', sandboxPromptSeed: '',
    showSubqDrawer: false, showRefDrawer: false, lang: 'zh',
    exam: null, examTimer: null, examRemainSec: 1800,
    cheatMd: '', bragMd: '', lanInfo: null,
    offlineMode: false, mobileTab: 'desk', treeFilter: 'all', treeSearch: '', forcedMobileView: false,
    busy: false, activeAbort: null, thinkTimer: null, thinkSec: 0,
    cmdkItems: [], cmdkIdx: 0,
    speakingText: '',
    recorder: null, recChunks: [], recTimer: null, recRemain: 60, recognition: null, timerOnly: false, lastAudioUrl: '',
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  /* XSS-safe lightweight markdown formatter: escapes HTML first */
  function renderRichText(raw) {
    let html = esc(raw || '');
    html = html.replace(/`([^`\n]{1,120})`/g, '<code class="rt-code">$1</code>');
    html = html.replace(/\*\*([^*\n]{1,120})\*\*/g, '<strong>$1</strong>');
    return html;
  }

  let toastTimer = null;
  function toast(msg) {
    const el = $('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
  }

  function copyText(txt) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(() => toast('已复制')).catch(() => fallbackCopy(txt));
    } else fallbackCopy(txt);
  }
  function fallbackCopy(txt) {
    const ta = document.createElement('textarea');
    ta.value = txt;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); toast('已复制'); } finally { document.body.removeChild(ta); }
  }
  window.copyText = copyText;

  /* Offline Web Speech Synthesis Read-Aloud */
  function stopSpeaking() {
    if (window.speechSynthesis) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    state.speakingText = '';
    const btn = $('btn-speak-oral');
    if (btn) btn.textContent = '朗读';
  }
  function toggleSpeakText(text) {
    if (!window.speechSynthesis) { toast('当前浏览器不支持语音朗读'); return; }
    if (state.speakingText) { stopSpeaking(); return; }
    const clean = String(text || '').trim();
    if (!clean) return;
    const utt = new SpeechSynthesisUtterance(clean);
    const hasCjk = /[\u4e00-\u9fff]/.test(clean);
    utt.lang = hasCjk ? 'zh-CN' : 'en-US';
    utt.rate = hasCjk ? 1.05 : 0.96;
    utt.onend = () => stopSpeaking();
    utt.onerror = () => stopSpeaking();
    state.speakingText = clean;
    const btn = $('btn-speak-oral');
    if (btn) btn.textContent = '停止';
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utt);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...opts });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  async function fetchWithTimeout(url, opts = {}, timeoutMs = 2500) {
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      return await fetch(url, { ...opts, signal: ctrl.signal });
    } finally {
      clearTimeout(t);
    }
  }

  function activeNode() {
    return (state.workspace && state.workspace.nodes && state.workspace.nodes.find((n) => n.id === state.activeNodeId)) || null;
  }
  function getActiveSq(n) {
    const sqs = (n && n.sub_questions) || [];
    if (!sqs.length) return null;
    return sqs.find((q) => q.qid === n.active_qid) || sqs[0];
  }

  /* Draft auto-save per (workspace, node, sub_qid) */
  function currentDraftKey() {
    const n = activeNode();
    const sq = getActiveSq(n);
    return `${state.workspaceId || 'ws'}:${n ? n.id : 'none'}:${sq ? sq.qid : 'main'}`;
  }
  function saveCurrentDraft() {
    if (!window.SIMobile || state.exam) return;
    SIMobile.saveDraft(currentDraftKey(), $('answer-input').value);
  }
  function restoreCurrentDraft() {
    if (!window.SIMobile || state.exam) return;
    $('answer-input').value = SIMobile.loadDraft(currentDraftKey());
    autoGrowInput();
  }
  function clearCurrentDraft() {
    if (!window.SIMobile) return;
    SIMobile.clearDraft(currentDraftKey());
  }
  function autoGrowInput() {
    const ta = $('answer-input');
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = Math.min(130, Math.max(36, ta.scrollHeight)) + 'px';
  }

  /* Thinking Skeleton Timer + Abort */
  function startThinking() {
    state.busy = true;
    state.thinkSec = 0;
    clearInterval(state.thinkTimer);
    state.thinkTimer = setInterval(() => {
      state.thinkSec += 1;
      const el = $('think-elapsed');
      if (el) el.textContent = `${state.thinkSec}s`;
    }, 1000);
  }
  function stopThinking() {
    clearInterval(state.thinkTimer);
    state.thinkTimer = null;
    state.activeAbort = null;
    state.busy = false;
  }
  window.cancelActiveTurn = () => {
    if (state.activeAbort) {
      try { state.activeAbort.abort(); } catch (_) {}
    }
    stopThinking();
    renderDesk();
    toast('已取消本次请求');
  };

  function showBanner(kind, htmlContent) {
    const el = $('prov-banner');
    el.className = `prov-banner ${kind}`;
    el.innerHTML = htmlContent;
    el.classList.remove('hidden');
  }
  function renderProviderSelect() {
    $('provider-select').innerHTML = state.providers.map((p) => `<option value="${esc(p.id)}">${p.available ? '●' : '○'} ${esc(p.label)}${p.available ? '' : '（未装）'}</option>`).join('');
    $('provider-select').value = state.providerId;
  }
  function updateProviderHint() {
    const p = state.providers.find((x) => x.id === state.providerId);
    if (!p) return;
    if (!p.available) {
      const cmdHtml = p.install_cmd ? `<code>${esc(p.install_cmd)}</code> <button class="btn btn-sm" type="button" onclick="copyText(${esc(JSON.stringify(p.install_cmd))})">复制命令</button>` : '';
      showBanner('', `<span><strong>${esc(p.label)}</strong> 尚未安装：${esc(p.hint)} ${cmdHtml}</span><span style="display:flex;gap:6px;"><button class="btn btn-sm" type="button" onclick="refreshProviders()">重检</button><button class="btn btn-sm btn-primary" type="button" onclick="switchToMock()">用离线演示</button></span>`);
    } else {
      $('prov-banner').classList.add('hidden');
    }
  }
  window.switchToMock = () => { state.providerId = 'mock'; $('provider-select').value = 'mock'; $('prov-banner').classList.add('hidden'); toast('已切至离线演示引擎'); };
  window.refreshProviders = async () => { const r = await api('/api/providers'); state.providers = r.providers || []; renderProviderSelect(); updateProviderHint(); toast('已重新检测 CLI'); };

  /* Mobile Shell & Status */
  function updateInputPlaceholder() {
    const ta = $('answer-input');
    if (!ta) return;
    const isMob = document.body.classList.contains('mobile-shell');
    if (state.lang === 'en') {
      ta.placeholder = isMob ? 'Answer in simple English...' : 'Simple English is fine — we will forge a crisp 30s spoken version.';
    } else {
      ta.placeholder = isMob ? '用大白话作答，或点键盘语音听写' : '用大白话作答（Cmd/Ctrl + Enter 发送）';
    }
  }
  function syncMobileShellClass() {
    const params = new URLSearchParams(window.location.search);
    const explicit = window.location.pathname.startsWith('/m') || params.get('view') === 'mobile';
    state.forcedMobileView = explicit;
    const active = explicit || window.innerWidth <= 860;
    document.body.classList.toggle('mobile-shell', active);
    document.body.setAttribute('data-mtab', state.mobileTab || 'desk');
    if ($('mm-desktop-back')) $('mm-desktop-back').classList.toggle('hidden', !explicit || window.innerWidth <= 860);
    updateInputPlaceholder();
  }
  function setMobileTab(tab) {
    state.mobileTab = tab;
    document.body.setAttribute('data-mtab', tab);
    document.querySelectorAll('.m-tab-btn').forEach((b) => b.classList.toggle('active', b.getAttribute('data-mtab') === tab));
    if (tab === 'more') refreshMobileMoreStatus();
  }
  function refreshMobileMoreStatus() {
    if (!window.SIMobile) return;
    const q = SIMobile.getQueue();
    const cfg = SIMobile.loadApiConfig();
    const meta = SIMobile.getCacheMeta();
    const hasKey = cfg.mode !== 'offline_only' && Boolean(cfg.apiKey);

    const dot = $('m-conn-dot');
    const mmDot = $('mm-conn-dot');
    const pill = $('mm-conn-pill');
    if (state.offlineMode) {
      const cls = hasKey ? 'm-conn-dot direct' : 'm-conn-dot offline';
      if (dot) dot.className = cls;
      if (mmDot) mmDot.className = cls;
      pill.textContent = hasKey ? `离线直连 · ${cfg.mode}` : '纯离线口袋';
    } else {
      if (dot) dot.className = 'm-conn-dot';
      if (mmDot) mmDot.className = 'm-conn-dot';
      pill.textContent = 'Mac 已连接';
    }

    $('mm-q-count').textContent = String(q.length);
    if ($('m-sync-cnt')) $('m-sync-cnt').textContent = String(q.length);
    $('m-btn-sync').classList.toggle('hidden', q.length === 0 || state.offlineMode);
    if ($('m-more-dot')) $('m-more-dot').classList.toggle('hidden', q.length === 0);
    $('mm-cache-meta').textContent = meta
      ? `本地快照：${meta.lastWorkspaceTitle || meta.lastWorkspaceId} · ${meta.nodeCount} 关 / ${meta.questionCount} 题 · ${meta.lastCachedAt}`
      : '尚未缓存本地快照（连一次 Mac 后自动缓存全量题库）';
    if ($('mm-origin-line')) {
      const host = window.location.host;
      const isRawIp = /^\d+\.\d+\.\d+\.\d+$/.test(window.location.hostname);
      $('mm-origin-line').textContent = state.offlineMode && isRawIp
        ? `当前入口：${host}（数字 IP 可能已变，建议删掉旧图标改用 MacBook-Pro.local:8443 重新添加）`
        : `当前入口：${host}`;
    }
    $('mm-btn-sim-offline').textContent = SIMobile.getForceOffline() ? '退出模拟' : '模拟离线';
    renderHttpsStatusCard();
  }
  function renderHttpsStatusCard() {
    const box = $('mm-https-banner');
    if (!box) return;
    if (window.isSecureContext && window.location.protocol === 'https:') {
      box.className = 'sb-card ok';
      box.style.cssText = 'display:flex;flex-direction:column;gap:3px;font-size:12.5px;border-radius:14px;';
      box.innerHTML = '<strong>HTTPS 安全上下文已激活</strong><span>离线启动与 60s 网页录音均已解锁。</span>';
      box.classList.remove('hidden');
    } else if (window.isSecureContext && (window.location.hostname === '127.0.0.1' || window.location.hostname === 'localhost')) {
      box.className = 'sb-card ok';
      box.style.cssText = 'display:flex;flex-direction:column;gap:3px;font-size:12.5px;border-radius:14px;';
      box.innerHTML = '<strong>本机安全上下文（localhost）</strong><span>手机端请通过 <code>/setup</code> 启用局域网 HTTPS。</span>';
      box.classList.remove('hidden');
    } else if (state.lanInfo && state.lanInfo.https_enabled) {
      box.className = 'sb-card warn';
      box.style.cssText = 'display:flex;flex-direction:column;gap:8px;font-size:12.5px;border-radius:14px;';
      box.innerHTML = '<strong>当前为普通 HTTP，离线启动与网页录音受限</strong><span>20 秒信任一次本机根证书即可永久升级绿锁 HTTPS。</span><a href="/setup" class="btn btn-pine" style="height:36px;border-radius:10px;display:flex;align-items:center;justify-content:center;text-decoration:none;font-size:12.5px;font-weight:700;">升级本机 HTTPS</a>';
      box.classList.remove('hidden');
    } else {
      box.classList.add('hidden');
    }
  }
  function fillMobileApiForm() {
    if (!window.SIMobile) return;
    const cfg = SIMobile.loadApiConfig();
    $('mm-api-mode').value = cfg.mode || 'gemini';
    $('mm-api-model').value = cfg.model || 'gemini-2.5-flash';
    $('mm-api-base').value = cfg.baseUrl || 'https://api.deepseek.com/v1';
    $('mm-api-key').value = cfg.apiKey || '';
    $('mm-base-wrap').classList.toggle('hidden', cfg.mode !== 'openai_compat');
  }
  function mirrorSelectOptions() {
    if ($('mm-ws-select')) { $('mm-ws-select').innerHTML = $('ws-select').innerHTML; $('mm-ws-select').value = state.workspaceId; }
    if ($('mm-persona-select')) { $('mm-persona-select').innerHTML = $('persona-select').innerHTML; $('mm-persona-select').value = state.personaId; }
  }

  /* Smart Highest-ROI Recommendation */
  function pickRecommendedNode() {
    const nodes = (state.workspace && state.workspace.nodes) || [];
    if (!nodes.length) return null;
    const today = new Date().toISOString().slice(0, 10);
    const ranked = nodes.filter((n) => n.id !== state.activeNodeId || nodes.length === 1).map((n) => {
      let score = 0;
      const lvl = n.level || 0;
      if (n.pinned_review) score += 1000;
      if (n.tier_zone === 'defensibility_risk' && lvl < 4) score += 500;
      if (n.next_review_at && n.next_review_at <= today && lvl < 4) score += 300;
      if (lvl === 0) score += 200;
      score += (5 - lvl) * 20;
      return { n, score };
    }).sort((a, b) => b.score - a.score);
    return ranked[0] ? ranked[0].n : nodes[0];
  }
  function jumpToRecommended() {
    const target = pickRecommendedNode();
    if (!target) return;
    if (state.exam) exitExam();
    state.activeNodeId = target.id;
    state.showSubqDrawer = false;
    state.showRefDrawer = false;
    renderAll();
    restoreCurrentDraft();
    if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
    $('answer-input').focus();
    const reason = target.pinned_review ? '回马枪优先' : (target.tier_zone === 'defensibility_risk' ? '穿帮雷区优先' : ((target.level || 0) === 0 ? '闪电摸底免修' : '巩固冲 Lv.4'));
    toast(`今日推荐 [${target.id}]（${reason}）`);
  }

  /* Instant Fuzzy Search (Cmd+K) */
  function buildSearchIndex() {
    const items = [];
    const nodes = (state.workspace && state.workspace.nodes) || [];
    for (const n of nodes) {
      items.push({
        type: 'node',
        nodeId: n.id,
        qid: '',
        title: `[${n.id}] ${n.title}`,
        sub: (n.anchors || []).slice(0, 4).join(' · ') || `Lv.${n.level || 0}/5`,
        tag: `Lv.${n.level || 0}`,
        hay: `${n.id} ${n.title} ${(n.anchors || []).join(' ')}`.toLowerCase(),
      });
      for (const q of (n.sub_questions || [])) {
        items.push({
          type: 'subq',
          nodeId: n.id,
          qid: q.qid,
          title: q.title || q.question,
          sub: `${n.id} · ${n.title}`,
          tag: q.is_core ? '母题' : '追问',
          hay: `${n.id} ${n.title} ${q.title || ''} ${q.question || ''}`.toLowerCase(),
        });
      }
    }
    return items;
  }
  function openCmdk() {
    $('cmdk-modal').classList.remove('hidden');
    $('cmdk-input').value = '';
    state.cmdkIdx = 0;
    renderCmdk('');
    setTimeout(() => $('cmdk-input').focus(), 20);
  }
  function renderCmdk(query) {
    const q = String(query || '').trim().toLowerCase();
    const all = buildSearchIndex();
    const tokens = q ? q.split(/\s+/).filter(Boolean) : [];
    const hits = tokens.length
      ? all.filter((it) => tokens.every((tk) => it.hay.includes(tk)))
      : all.filter((it) => it.type === 'node' || it.tag === '母题');
    state.cmdkItems = hits.slice(0, 30);
    if (state.cmdkIdx >= state.cmdkItems.length) state.cmdkIdx = 0;
    $('cmdk-count').textContent = `${hits.length}`;
    $('cmdk-results').innerHTML = state.cmdkItems.length
      ? state.cmdkItems.map((it, i) => `<button type="button" class="cmdk-item ${i === state.cmdkIdx ? 'active' : ''}" data-cidx="${i}"><span class="cmdk-item-main"><span class="cmdk-item-title">${esc(it.title)}</span><span class="cmdk-item-sub">${esc(it.sub)}</span></span><span class="mini-badge ${it.tag === '母题' ? 'mb-pine' : 'mb-muted'}">${esc(it.tag)}</span></button>`).join('')
      : '<div class="panel-sub" style="padding:18px;text-align:center;">未匹配到相关战区或题目</div>';
    $('cmdk-results').querySelectorAll('[data-cidx]').forEach((btn) => {
      btn.addEventListener('click', () => pickCmdkItem(Number(btn.getAttribute('data-cidx'))));
    });
  }
  async function pickCmdkItem(idx) {
    const it = state.cmdkItems[idx];
    if (!it) return;
    closeModals();
    if (state.exam) exitExam();
    state.activeNodeId = it.nodeId;
    state.showSubqDrawer = false;
    state.showRefDrawer = false;
    if (it.qid) {
      await selectSubQ(it.qid, false);
    } else {
      renderAll();
      restoreCurrentDraft();
    }
    if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
    $('answer-input').focus();
  }

  /* Sync & Offline Mode */
  async function syncOfflineQueueToMac() {
    if (!window.SIMobile) return;
    const q = SIMobile.getQueue();
    if (!q.length) { toast('没有待同步的离线战绩'); return; }
    if (state.offlineMode) { toast('当前离线，回到家连上 Mac 后再同步'); return; }
    if (state.workspaceId === 'demo') { toast('示例库 demo 只读，请切到个人实战库再同步'); return; }
    try {
      toast(`正在同步 ${q.length} 条离线记录...`);
      const res = await api('/api/sync/merge', {
        method: 'POST',
        body: JSON.stringify({ workspace_id: state.workspaceId, ops: q, provider_id: state.providerId }),
      });
      if (!res.ok) { toast(res.warning || '同步被拒绝'); return; }
      SIMobile.removeOpsByIds([...(res.applied_ids || []), ...(res.skipped_ids || [])]);
      if (res.workspace) {
        state.workspace = res.workspace;
        SIMobile.saveWorkspaceCache(res.workspace, state.workspaces);
      }
      await loadWorkspace(state.workspaceId);
      refreshMobileMoreStatus();
      $('prov-banner').classList.add('hidden');
      toast(`已同步 ${res.applied_ids.length} 条（去重 ${res.skipped_ids.length} 条）`);
    } catch (err) { toast(`同步失败：${err.message}`); }
  }
  window.syncOfflineQueueToMac = syncOfflineQueueToMac;

  function enterOfflineMode(reason = '') {
    state.offlineMode = true;
    const cachedWs = window.SIMobile ? SIMobile.loadWorkspaceCache(state.workspaceId) : null;
    const cachedList = window.SIMobile ? SIMobile.loadWorkspaceListCache() : [];
    if (!cachedWs) {
      showBanner('err', '<span>未连上 Mac 且本地暂无缓存快照，请先在同一 Wi-Fi 打开一次本页。</span>');
      refreshMobileMoreStatus();
      return false;
    }
    state.workspaces = cachedList.length ? cachedList : [{ id: cachedWs.workspace_id, label: `${cachedWs.title || cachedWs.workspace_id}（离线）`, is_private: true }];
    state.workspaceId = cachedWs.workspace_id;
    state.workspace = cachedWs;
    state.personas = state.personas.length ? state.personas : [
      { id: 'architect', label: '稳健外企架构师' },
      { id: 'high_qps', label: '高并发一线主管' },
      { id: 'ai_lead', label: 'AI 落地负责人' },
    ];
    $('ws-select').innerHTML = state.workspaces.map((w) => `<option value="${esc(w.id)}">${esc(w.label)}</option>`).join('');
    $('ws-select').value = state.workspaceId;
    $('persona-select').innerHTML = state.personas.map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
    $('persona-select').value = state.personaId;
    if (!state.activeNodeId || !cachedWs.nodes.find((n) => n.id === state.activeNodeId)) {
      state.activeNodeId = cachedWs.nodes[0] ? cachedWs.nodes[0].id : '';
    }
    mirrorSelectOptions();
    renderAll({ forceSandbox: true });
    restoreCurrentDraft();
    refreshMobileMoreStatus();
    const cfg = SIMobile.loadApiConfig();
    const apiTip = (cfg.mode !== 'offline_only' && cfg.apiKey) ? `已就绪直连 ${esc(cfg.mode)}` : '纯离线刷题态';
    showBanner('', `<span>${reason ? esc(reason) + ' · ' : ''}离线口袋已启动（${apiTip} · <code class="mono">${esc(window.location.host)}</code>）</span><button class="btn btn-sm" type="button" onclick="window.location.reload()">重连 Mac</button>`);
    return true;
  }

  /* Boot */
  async function boot() {
    syncMobileShellClass();
    fillMobileApiForm();
    if ($('act-record')) $('act-record').textContent = defaultRecordLabel();
    if ('serviceWorker' in navigator) {
      const hadController = Boolean(navigator.serviceWorker.controller);
      let swReloaded = false;
      navigator.serviceWorker.addEventListener('controllerchange', () => {
        if (hadController && !swReloaded) {
          swReloaded = true;
          window.location.reload();
        }
      });
      navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).then((reg) => {
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState === 'visible') reg.update().catch(() => {});
        });
      }).catch(() => {});
    }
    if (window.SIMobile && SIMobile.getForceOffline()) {
      enterOfflineMode('模拟离线模式');
      return;
    }
    let onlineOk = false;
    try {
      const ping = await fetchWithTimeout('/api/health', {}, 2500);
      onlineOk = ping.ok;
    } catch (_) {
      onlineOk = false;
    }
    if (!onlineOk) {
      enterOfflineMode('Mac 离线或不在同一网络');
      return;
    }
    state.offlineMode = false;
    const [wsRes, provRes, perRes] = await Promise.all([api('/api/workspaces'), api('/api/providers'), api('/api/personas')]);
    state.workspaces = wsRes.workspaces || [];
    state.providers = provRes.providers || [];
    state.providerId = provRes.default_provider || 'mock';
    state.personas = perRes.personas || [];

    $('ws-select').innerHTML = state.workspaces.map((w) => `<option value="${esc(w.id)}">${esc(w.label)}</option>`).join('');
    state.workspaceId = state.workspaces[0] ? state.workspaces[0].id : 'demo';
    $('ws-select').value = state.workspaceId;
    $('persona-select').innerHTML = state.personas.map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
    $('persona-select').value = state.personaId;

    renderProviderSelect();
    updateProviderHint();
    $('cfg-url').value = (provRes.openai_compat && provRes.openai_compat.base_url) || 'http://127.0.0.1:11434/v1';
    $('cfg-model').value = (provRes.openai_compat && provRes.openai_compat.model) || 'qwen2.5:14b';
    try { state.lanInfo = await api('/api/lan_info'); } catch (_) { state.lanInfo = null; }
    await loadWorkspace(state.workspaceId);
    mirrorSelectOptions();
    refreshMobileMoreStatus();

    if (window.SIMobile) {
      const pending = SIMobile.getQueue();
      if (pending.length) {
        showBanner('ok', `<span>检测到 <strong>${pending.length}</strong> 条手机离线战绩，回到 Mac 可一键合并：</span><button class="btn btn-sm btn-pine" type="button" onclick="syncOfflineQueueToMac()">立即同步</button>`);
      } else if (!window.isSecureContext && state.lanInfo && state.lanInfo.https_enabled && document.body.classList.contains('mobile-shell')) {
        showBanner('', '<span>当前是普通 HTTP，离线启动与网页录音被禁用</span><a class="btn btn-sm btn-pine" href="/setup" style="text-decoration:none;">20 秒升级 HTTPS</a>');
      }
    }
  }

  async function loadWorkspace(id) {
    if (state.offlineMode && window.SIMobile) {
      const cached = SIMobile.loadWorkspaceCache(id);
      if (!cached) { toast('该工作区暂无离线缓存'); return; }
      state.workspaceId = cached.workspace_id; state.workspace = cached; state.renderedSandboxNodeId = '';
      if (!state.activeNodeId || !cached.nodes.find((n) => n.id === state.activeNodeId)) {
        state.activeNodeId = cached.nodes[0] ? cached.nodes[0].id : '';
      }
      mirrorSelectOptions(); renderAll(); restoreCurrentDraft(); refreshMobileMoreStatus();
      return;
    }
    const data = await api(`/api/workspace?id=${encodeURIComponent(id)}`);
    state.workspaceId = data.workspace_id; state.workspace = data; state.renderedSandboxNodeId = '';
    if (window.SIMobile) SIMobile.saveWorkspaceCache(data, state.workspaces);
    if (!state.activeNodeId || !data.nodes.find((n) => n.id === state.activeNodeId)) {
      state.activeNodeId = data.nodes[0] ? data.nodes[0].id : '';
    }
    mirrorSelectOptions(); renderAll(); restoreCurrentDraft(); refreshMobileMoreStatus();
  }

  /* Rendering */
  function renderAll({ forceSandbox = false } = {}) {
    renderTree();
    renderDesk();
    const n = activeNode();
    if (forceSandbox || (n && state.renderedSandboxNodeId !== n.id)) {
      renderSandbox();
      state.renderedSandboxNodeId = n ? n.id : '';
    }
    renderBackfillPane();
    renderDiffAndSpots();

    const nodes = (state.workspace && state.workspace.nodes) || [];
    let coreTotal = 0, coreDone = 0, branchTotal = 0;
    for (const x of nodes) {
      const sqs = x.sub_questions || [];
      if (!sqs.length) { coreTotal += 1; if ((x.level || 0) >= 3) coreDone += 1; continue; }
      for (const q of sqs) {
        if (q.is_core) { coreTotal += 1; if (q.practiced) coreDone += 1; }
        else branchTotal += 1;
      }
    }
    const readyNodes = nodes.filter((x) => (x.level || 0) >= 4).length;
    const totalQs = coreTotal + branchTotal;
    $('summary-pill').textContent = `母题 ${coreDone}/${coreTotal} · Lv.4+ ${readyNodes}/${nodes.length}`;
    $('tree-count').textContent = `${nodes.length}关 · ${coreTotal}母题`;
    if ($('cmdk-placeholder')) $('cmdk-placeholder').textContent = `搜索 ${totalQs} 道题与战区...`;
    if ($('m-active-node-id')) $('m-active-node-id').textContent = n ? n.id : '--';
    if ($('m-active-title')) $('m-active-title').textContent = n ? n.title : '超级面试官';
    if ($('m-hero-stat')) $('m-hero-stat').textContent = `${coreDone} / ${coreTotal}`;
    if ($('m-hero-bar')) $('m-hero-bar').style.width = `${coreTotal ? Math.round((coreDone / coreTotal) * 100) : 0}%`;
    if ($('m-hero-sub')) $('m-hero-sub').textContent = `Lv.4+ 已就绪 ${readyNodes} / ${nodes.length} 关`;
  }

  function renderTree() {
    const nodes = (state.workspace && state.workspace.nodes) || [];
    const groups = [['B', '后端与交易'], ['A', 'AI / 视觉'], ['REPO', '源码与排障'], ['JD', 'JD / 题库突击']];
    const today = new Date().toISOString().slice(0, 10);
    const q = state.treeSearch.trim().toLowerCase();
    let html = '';
    for (const [code, label] of groups) {
      let list = nodes.filter((n) => n.track === code).sort((a, b) => (b.pinned_review ? 1 : 0) - (a.pinned_review ? 1 : 0));
      if (state.treeFilter === 'untested') list = list.filter((n) => (n.level || 0) === 0);
      else if (state.treeFilter === 'due') list = list.filter((n) => n.pinned_review || (n.next_review_at && n.next_review_at <= today));
      if (q) {
        list = list.filter((n) => {
          const hay = `${n.id} ${n.title} ${(n.anchors || []).join(' ')} ${(n.sub_questions || []).map((s) => s.title).join(' ')}`.toLowerCase();
          return hay.includes(q);
        });
      }
      if (!list.length) continue;
      html += `<div class="track-label">${esc(label)}</div>`;
      for (const n of list) {
        const lvl = n.level || 0;
        const due = n.pinned_review || (n.next_review_at && n.next_review_at <= today);
        const z = ZONE_BADGES[n.tier_zone] || ZONE_BADGES.grounded;
        const sqs = n.sub_questions || [];
        const coreSqs = sqs.filter((sq) => sq.is_core);
        const coreDone = coreSqs.filter((sq) => sq.practiced).length;
        const sqTag = coreSqs.length
          ? `<span class="mono" style="font-size:10px;color:var(--muted);margin-left:auto;">${coreDone}/${coreSqs.length}</span>`
          : '';
        const badge = n.pinned_review
          ? '<span class="mini-badge mb-brick">回马枪</span>'
          : (lvl >= 4 ? '<span class="mini-badge mb-pine">可上场</span>' : (due ? '<span class="mini-badge mb-brick">待复练</span>' : `<span class="mini-badge ${z.cls}">${n.tier_zone === 'stretch_plus_one' ? '+1级' : (n.tier_zone === 'defensibility_risk' ? '雷区' : 'Lv.' + lvl)}</span>`));
        const segs = Array.from({ length: 5 }, (_, i) => `<span class="seg ${i < lvl ? (lvl >= 4 ? 'on pine' : 'on') : ''}"></span>`).join('');
        html += `<button class="node-item ${n.id === state.activeNodeId ? 'active' : ''} ${lvl >= 4 ? 'ready' : ''}" type="button" data-node="${esc(n.id)}"><div class="node-row"><span class="node-id">${esc(n.id)}</span>${sqTag}${badge}</div><div class="node-title">${esc(n.title)}</div><div class="meter">${segs}</div></button>`;
      }
    }
    $('tree-body').innerHTML = html || '<div class="panel-sub" style="padding:18px;text-align:center;">未找到匹配战区</div>';
    $('tree-body').querySelectorAll('[data-node]').forEach((btn) => btn.addEventListener('click', () => {
      stopSpeaking();
      state.activeNodeId = btn.getAttribute('data-node');
      state.showSubqDrawer = false;
      state.showRefDrawer = false;
      renderAll();
      restoreCurrentDraft();
      if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
    }));
  }

  function renderThinkingCard(label) {
    return `<div class="thinking-card"><div class="thinking-top"><span>${esc(label)} · <span id="think-elapsed" class="mono">${state.thinkSec}s</span></span><button class="btn btn-sm" type="button" onclick="cancelActiveTurn()">取消</button></div><div class="shimmer-bar"></div><div class="shimmer-bar short"></div></div>`;
  }

  function renderDesk() {
    if (state.exam) { renderExamDesk(); return; }
    $('exam-timer-pill').classList.add('hidden');
    $('btn-exam-finish').classList.add('hidden');
    $('btn-exam-exit').classList.add('hidden');
    $('zone-pill').classList.remove('hidden');
    $('stuck-pill').classList.remove('hidden');
    const n = activeNode();
    if (!n) { $('active-title').textContent = '暂无可用战区'; return; }
    const lvl = n.level || 0;
    const z = ZONE_BADGES[n.tier_zone] || ZONE_BADGES.grounded;
    $('active-title').textContent = `[${n.id}] ${n.title}`;
    $('active-meta').textContent = `Lv.${lvl}/5 · ${LEVEL_LABELS[lvl] || ''}${n.next_review_at ? ' · 复练 ' + n.next_review_at : ''}`;
    $('zone-pill').textContent = z.text;
    $('zone-pill').className = `mini-badge ${z.cls}`;
    $('stuck-pill').textContent = `连卡 ${n.stuck_turns || 0}/3`;
    $('stuck-pill').className = `mini-badge ${(n.stuck_turns || 0) >= 2 ? 'mb-brick' : 'mb-muted'}`;

    const r = n.rubric || {};
    $('rubric-bar').innerHTML = [['principle_ok', '核心原理'], ['evidence_ok', '源码证据'], ['fallback_ok', '并发兜底'], ['honesty_ok', '诚实边界']]
      .map(([k, lbl]) => {
        const ok = Boolean(r[k]);
        return `<span class="lamp ${k === 'honesty_ok' ? (ok ? 'on' : 'warn') : (ok ? 'on' : '')}"><span class="lamp-dot"></span>${esc(lbl)}</span>`;
      }).join('');

    const ladder = n.escalation_ladder || [];
    const stepText = ladder.length ? `阶梯 L${Math.min(ladder.length, (n.ladder_step || 0) + 1)}/${ladder.length}` : '自由追问';
    $('anchors-row').innerHTML = (n.anchors || []).map((a) => `<span class="chip">${esc(a)}</span>`).join('') + `<span class="ladder-pill">${esc(stepText)}</span>`;

    renderSubqBar(n);

    const hist = n.history || [];
    let feed = `<div class="bubble interviewer"><div class="bubble-meta"><span>破冰第 1 问</span><span>${esc(n.evidence_contract || '单题追问')}</span></div><div class="bubble-body">${renderRichText(n.opening_question)}</div></div>`;
    for (const m of hist) {
      if (m.role === 'user') {
        feed += `<div class="bubble user"><div class="bubble-meta"><span>${m.is_oral_final ? '脱稿提交' : '我'}</span></div><div class="bubble-body">${renderRichText(m.text)}</div></div>`;
      } else {
        const revealHtml = m.reveal_explanation ? `<div class="reveal-box"><strong>点透 / 补课骨架</strong>\n${renderRichText(m.reveal_explanation)}</div>` : '';
        const alertHtml = m.honesty_warning ? `<div class="honesty-alert">边界提醒：${renderRichText(m.honesty_warning)}</div>` : '';
        const buzzHtml = (m.buzzword_traps || []).map((b) => `<span class="buzz-tag">黑话:${esc(b)}</span>`).join(' ');
        const mainText = [m.ack, m.next_question].filter(Boolean).join('\n\n') || m.text;
        feed += `<div class="bubble interviewer"><div class="bubble-meta"><span>超级面试官 ${buzzHtml}</span><span class="mono">${m.score != null ? m.score + '分' : ''}</span></div><div class="bubble-body">${renderRichText(mainText)}</div>${revealHtml}${alertHtml}</div>`;
      }
    }
    if (state.busy) {
      feed += renderThinkingCard(state.offlineMode ? '正在直连 API 判卷' : `正在判卷 (${state.providerId})`);
    }
    $('chat-feed').innerHTML = feed;
    $('chat-feed').scrollTop = $('chat-feed').scrollHeight;
  }

  function renderSubqBar(n) {
    const bar = $('subq-bar');
    const sqs = n.sub_questions || [];
    if (!sqs.length && !n.doc_path && !n.topic_overview && !n.my_topic_reflection) {
      bar.classList.add('hidden'); bar.innerHTML = ''; return;
    }
    bar.classList.remove('hidden');
    const sq = getActiveSq(n);
    const coreSqs = sqs.filter((q) => q.is_core);
    const branchSqs = sqs.filter((q) => !q.is_core);
    const coreDone = coreSqs.filter((q) => q.practiced).length;
    const isUnlocked = Boolean(!sq || sq.unlocked || sq.practiced);

    const navPool = (sq && sq.is_core && coreSqs.length) ? coreSqs : sqs;
    const navIdx = sq ? navPool.indexOf(sq) : -1;
    const prevQ = navIdx > 0 ? navPool[navIdx - 1].qid : '';
    const nextQ = navIdx >= 0 && navIdx < navPool.length - 1 ? navPool[navIdx + 1].qid : '';
    const tierPill = sq ? (sq.is_core ? '<span class="mini-badge mb-pine">母题</span>' : '<span class="mini-badge mb-muted">追问</span>') : '';

    const renderSqBtn = (q, i, isBranch) => {
      const mark = q.practiced ? `<span class="mini-badge mb-pine">${q.best_score != null ? q.best_score + '分' : '已练'}</span>` : (q.unlocked ? '<span class="mini-badge mb-gold">已解锁</span>' : `<span class="mini-badge mb-muted">${isBranch ? '备用' : '待打'}</span>`);
      return `<button class="sq-item ${sq && q.qid === sq.qid ? 'active' : ''} ${q.practiced ? 'practiced' : ''}" type="button" data-sq="${esc(q.qid)}"><span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${isBranch ? '· ' : ''}${i + 1}. ${esc(q.title)}</span>${mark}</button>`;
    };

    let drawerHtml = '';
    if (state.showSubqDrawer && sqs.length) {
      const coreHtml = coreSqs.length
        ? `<div style="font-size:11px;font-weight:700;color:var(--pine);padding:2px;">必考母题（${coreSqs.length} 题）</div>` + coreSqs.map((q, i) => renderSqBtn(q, i, false)).join('')
        : sqs.map((q, i) => renderSqBtn(q, i, false)).join('');
      const branchHtml = (coreSqs.length && branchSqs.length)
        ? `<details class="branch-group" ${sq && !sq.is_core ? 'open' : ''}><summary>延伸追问弹药库（${branchSqs.length} 题）</summary><div style="display:flex;flex-direction:column;gap:4px;margin-top:5px;">${branchSqs.map((q, i) => renderSqBtn(q, i, true)).join('')}</div></details>`
        : '';
      drawerHtml = `<div class="subq-drawer">${coreHtml}${branchHtml}</div>`;
    }

    let refHtml = '';
    if (state.showRefDrawer) {
      const topicNote = n.my_topic_reflection ? `<details class="ref-topic-note"><summary style="cursor:pointer;font-weight:700;">原始提问背景</summary><div style="margin-top:4px;">${esc(n.my_topic_reflection)}</div></details>` : '';
      const refNoteBlock = `<div class="ref-sec-title"><span>我的思考 / 踩坑笔记</span><div style="display:flex;gap:5px;">${sq ? '<button class="btn btn-sm" type="button" id="btn-reset-sq">重练本题</button>' : ''}<button class="btn btn-sm btn-primary" type="button" id="btn-save-ref">保存</button></div></div><textarea id="my-ref-input" class="ref-input" placeholder="记下你的理解或疑问...">${esc((sq && sq.my_reflection) || '')}</textarea>`;
      if (!isUnlocked) {
        refHtml = `<div class="ref-drawer"><div class="lock-card"><strong>盲测中（先开嘴，后锻造）</strong><br>先用大白话作答第一枪：≥82 分且四灯全亮直接 <strong>免修直通 Lv.4</strong>；有漏洞则基于你的原话锻造 30 秒人话版。真卡死可点「点透」。</div>${refNoteBlock}${topicNote}</div>`;
      } else {
        const flawHtml = sq && sq.last_flaw_diagnosis ? `<div class="flaw-card"><strong>破绽诊断：</strong>${renderRichText(sq.last_flaw_diagnosis)}</div>` : '';
        const rawOral = (sq && (sq.forged_from_my_words || sq.oral_script)) || '';
        const forged = Boolean(sq && sq.forged_from_my_words);
        const oralTitle = forged ? '30 秒上场人话版（基于你原话）' : '30 秒上场人话版（口语标杆）';
        const codeItems = (sq && sq.live_code_evidence) || [];
        const codeHtml = codeItems.length
          ? `<div class="stack" style="gap:6px;"><div class="ref-sec-title"><span>本地真实源码片段</span><span class="mono" style="font-size:10px;color:var(--muted);">${codeItems.length} 段</span></div>${codeItems.map((c) => `<div class="code-ev-box"><div class="code-ev-head">${esc(c.file)}:${c.start_line}-${c.end_line}</div><pre class="code-ev-pre">${esc(c.snippet)}</pre></div>`).join('')}</div>`
          : '';
        const ansDetailHtml = sq && sq.reference_answer
          ? `<details style="font-size:11.5px;"><summary style="cursor:pointer;font-weight:700;color:var(--ink);">展开历史复盘详稿</summary><div class="ref-ans" style="margin-top:5px;">${renderRichText(sq.reference_answer)}</div></details>`
          : '';
        const overviewHtml = n.topic_overview ? `<details style="font-size:11.5px;"><summary style="cursor:pointer;font-weight:700;color:var(--ink);">战区总纲</summary><div class="ref-ans" style="margin-top:5px;">${renderRichText(n.topic_overview)}</div></details>` : '';
        refHtml = `<div class="ref-drawer">${flawHtml}<div class="ref-sec-title"><span>${oralTitle}</span><span class="oral-actions"><button class="btn btn-sm" type="button" id="btn-copy-oral">复制</button><button class="btn btn-sm" type="button" id="btn-speak-oral">${state.speakingText ? '停止' : '朗读'}</button></span></div><div class="oral-card">${renderRichText(rawOral || '提交一轮大白话回答后自动生成。')}</div>${codeHtml}${ansDetailHtml}${refNoteBlock}${topicNote}${overviewHtml}</div>`;
      }
    }

    const toggleLabel = coreSqs.length ? `母题 ${coreDone}/${coreSqs.length}` : `全部 ${sqs.length} 题`;
    const refBtnLabel = isUnlocked ? '人话锻造卡' : '盲测锁定';

    bar.innerHTML = `<div class="subq-head"><div class="subq-label" title="${esc(sq ? sq.title : n.title)}">${tierPill}<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${sq ? `${navIdx + 1}/${navPool.length} · ${esc(sq.title)}` : '本关资料'}</span></div><div class="subq-actions">${navPool.length > 1 ? `<button class="btn btn-sm btn-pill" type="button" id="sq-prev" ${prevQ ? '' : 'disabled'}>‹</button><button class="btn btn-sm btn-pill" type="button" id="sq-next" ${nextQ ? '' : 'disabled'}>›</button>` : ''}${sqs.length ? `<button class="btn btn-sm btn-pill ${state.showSubqDrawer ? 'btn-primary' : ''}" type="button" id="sq-toggle">${toggleLabel}</button>` : ''}<button class="btn btn-sm btn-pill ${state.showRefDrawer ? 'btn-gold' : ''}" type="button" id="ref-toggle">${refBtnLabel}</button>${n.doc_path ? '<button class="btn btn-sm btn-pill" type="button" id="btn-open-manual">手册</button>' : ''}</div></div>${drawerHtml}${refHtml}`;

    if ($('sq-prev')) $('sq-prev').addEventListener('click', () => selectSubQ(prevQ));
    if ($('sq-next')) $('sq-next').addEventListener('click', () => selectSubQ(nextQ));
    if ($('sq-toggle')) $('sq-toggle').addEventListener('click', () => { state.showSubqDrawer = !state.showSubqDrawer; renderSubqBar(activeNode()); });
    if ($('ref-toggle')) $('ref-toggle').addEventListener('click', () => { state.showRefDrawer = !state.showRefDrawer; renderSubqBar(activeNode()); });
    if ($('btn-open-manual')) $('btn-open-manual').addEventListener('click', () => {
      if (sq && !sq.unlocked && !sq.practiced && !window.confirm('当前母题尚未盲答，确定提前看原版手册吗？')) return;
      openManualModal(n.id);
    });
    if ($('btn-save-ref')) $('btn-save-ref').addEventListener('click', saveCurrentReflection);
    if ($('btn-reset-sq') && sq) $('btn-reset-sq').addEventListener('click', () => selectSubQ(sq.qid, true));
    if ($('btn-copy-oral')) $('btn-copy-oral').addEventListener('click', () => copyText((sq && (sq.forged_from_my_words || sq.oral_script)) || ''));
    if ($('btn-speak-oral')) $('btn-speak-oral').addEventListener('click', () => toggleSpeakText((sq && (sq.forged_from_my_words || sq.oral_script)) || ''));
    bar.querySelectorAll('[data-sq]').forEach((btn) => btn.addEventListener('click', () => selectSubQ(btn.getAttribute('data-sq'))));
  }

  async function selectSubQ(qid, resetChat = false) {
    const n = activeNode(); if (!n || !qid) return;
    stopSpeaking();
    if (state.offlineMode) {
      const sq = (n.sub_questions || []).find((q) => q.qid === qid);
      if (!sq) return;
      n.active_qid = qid; n.opening_question = sq.question || sq.title || '';
      if (resetChat) n.history = [];
      state.showSubqDrawer = false;
      if (window.SIMobile) SIMobile.saveWorkspaceCache(state.workspace, null);
      renderAll(); restoreCurrentDraft();
      toast(`已切到：${sq.title.slice(0, 20)}`);
      return;
    }
    try {
      const res = await api('/api/node/select_question', {
        method: 'POST',
        body: JSON.stringify({ workspace_id: state.workspaceId, node_id: n.id, qid, reset_chat: resetChat }),
      });
      const idx = state.workspace.nodes.findIndex((x) => x.id === n.id);
      if (idx >= 0) state.workspace.nodes[idx] = res.node;
      if (window.SIMobile) SIMobile.saveWorkspaceCache(state.workspace, null);
      state.showSubqDrawer = false;
      renderAll(); restoreCurrentDraft();
      const sq = getActiveSq(res.node);
      toast(resetChat ? `已重置并重练「${sq.title.slice(0, 16)}」` : `已切到：${sq.title.slice(0, 20)}`);
    } catch (err) { toast(`切题失败：${err.message}`); }
  }

  async function saveCurrentReflection() {
    const n = activeNode(); if (!n) return;
    const sq = getActiveSq(n);
    const txt = $('my-ref-input') ? $('my-ref-input').value : '';
    if (state.offlineMode && window.SIMobile) {
      if (sq) sq.my_reflection = txt;
      SIMobile.saveWorkspaceCache(state.workspace, null);
      SIMobile.enqueueOp({ type: 'reflection', workspace_id: state.workspaceId, node_id: n.id, qid: sq ? sq.qid : '', my_reflection: txt });
      refreshMobileMoreStatus();
      toast('已离线暂存笔记');
      return;
    }
    try {
      const res = await api('/api/node/reflection', {
        method: 'POST',
        body: JSON.stringify({ workspace_id: state.workspaceId, node_id: n.id, qid: sq ? sq.qid : '', my_reflection: txt }),
      });
      const idx = state.workspace.nodes.findIndex((x) => x.id === n.id);
      if (idx >= 0) state.workspace.nodes[idx] = res.node;
      if (window.SIMobile) SIMobile.saveWorkspaceCache(state.workspace, null);
      toast('已保存思考笔记');
    } catch (err) { toast(`保存失败：${err.message}`); }
  }

  async function openManualModal(nodeId) {
    try {
      const res = await api(`/api/node/manual?workspace_id=${encodeURIComponent(state.workspaceId)}&node_id=${encodeURIComponent(nodeId)}`);
      $('manual-title').textContent = res.title;
      $('manual-meta').textContent = `来源：${res.doc_path}（已脱敏）`;
      $('manual-content').textContent = res.content || '';
      $('manual-modal').classList.remove('hidden');
    } catch (err) { toast(`读取手册失败：${err.message}`); }
  }

  function renderBackfillPane() {
    const n = activeNode();
    const pane = $('backfill-pane');
    if (!n) { pane.innerHTML = ''; return; }
    const bp = n.backfill_pack || {};
    const ladder = n.escalation_ladder || [];
    const z = ZONE_BADGES[n.tier_zone] || ZONE_BADGES.grounded;
    const metrics = (bp.metrics || []).map((m) => `<li>${esc(m)}</li>`).join('') || '<li>核心耗时 / 错误率基线</li>';
    const ladderHtml = ladder.length
      ? ladder.map((s, i) => `<div class="sb-card ${i === (n.ladder_step || 0) ? 'warn' : ''}"><strong>${esc(s.tier)}</strong> · ${esc(s.question)}</div>`).join('')
      : '<div class="panel-sub">暂无预编译阶梯</div>';
    pane.innerHTML = `<div class="sb-box"><div style="display:flex;justify-content:space-between;align-items:center;"><span class="sb-title">+1 级包装口径与补课图</span><span class="mini-badge ${z.cls}">${z.text}</span></div><div class="sb-card ok"><strong>推荐口径：</strong>${esc(bp.framing || '实事求是讲透真实代码与不变量。')}</div><div class="sb-card"><strong>监控指标与合理值</strong><ul class="ba-list" style="margin-top:4px;">${metrics}</ul></div><div class="sb-card"><strong>踩坑剧本：</strong>${esc(bp.incident_script || '准备 1 次真实排障复盘。')}</div><div class="sb-card"><strong>回滚预案：</strong>${esc(bp.rollback_plan || '特征开关灰度，越线一键回退。')}</div><button class="quiz-btn" id="bp-teach-btn" type="button">带我补课并测谎这 30%</button></div><div class="sb-box"><div class="sb-title">4 阶递进追问树（L1 → L4）</div>${ladderHtml}</div>`;
    $('bp-teach-btn').addEventListener('click', () => {
      if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
      submitTurn({ teachBackfill: true });
    });
  }

  /* Sandboxes (6 calc modes + fault_lab) */
  function bindEvents(ids, fn) { ids.forEach((id) => { const el = $(id); if (!el) return; el.addEventListener('input', fn); el.addEventListener('change', fn); }); }
  function quizWithScenario(txt) {
    $('answer-input').value = txt;
    autoGrowInput();
    if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
    $('answer-input').focus();
    toast('已填入沙盘场景，可直接发送过招');
  }
  function renderSandbox() {
    const n = activeNode(); const pane = $('sandbox-pane');
    if (!n) { pane.innerHTML = ''; return; }
    const spec = n.sandbox_spec || {};
    const kind = spec.kind || n.sandbox_type || 'fault_lab';
    if (kind === 'calc') {
      const mode = spec.calc_mode || 'split_penny';
      if (mode === 'split_penny') return renderCalcSplitPenny(pane, spec);
      if (mode === 'perf_etl') return renderCalcPerfEtl(pane, spec);
      if (mode === 'gpu_precision') return renderCalcGpuPrecision(pane, spec);
      if (mode === 'pipeline_speed') return renderCalcPipelineSpeed(pane, spec);
      if (mode === 'funnel_vote') return renderCalcFunnelVote(pane, spec);
      if (mode === 'label_audit') return renderCalcLabelAudit(pane, spec);
    }
    renderFaultLab(pane, spec, n);
  }
  function renderCalcSplitPenny(pane, spec) {
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || '拆单与分摊尾差守恒沙盘')}</div><div class="sb-ctrl"><label>A店满减券</label><input id="sp-coupon" type="range" min="1" max="40" value="10"><span id="sp-coupon-v" class="mono" style="font-weight:700;color:var(--brick);">-¥10</span></div><div class="sb-ctrl"><label>A店件数</label><input id="sp-qty" type="range" min="2" max="5" value="3"><span id="sp-qty-v" class="mono" style="font-weight:700;">3 件</span></div><div class="sb-card ok"><div>Trade 总交易单</div><div class="sb-kv mono" id="sp-trade"></div></div><div class="sb-grid-2"><div class="sb-card"><div id="sp-oa-lbl">Order-A</div><div class="sb-kv mono" id="sp-oa"></div></div><div class="sb-card"><div>Order-B</div><div class="sb-kv mono">¥80.00</div></div></div><div id="sp-items" class="sb-grid-3"></div><div class="sb-eq mono" id="sp-eq"></div><button class="quiz-btn" id="sp-quiz" type="button">拿当前尾差场景考我</button></div>`;
    const run = () => {
      const yuan = Number($('sp-coupon').value), qty = Number($('sp-qty').value);
      const cut = yuan * 100, itemOrig = 10000, orderAOrig = qty * itemOrig, each = Math.round(cut / qty);
      const cuts = Array.from({ length: qty }, (_, i) => (i < qty - 1 ? each : cut - each * (qty - 1)));
      const f = (v) => (v / 100).toFixed(2);
      $('sp-coupon-v').textContent = `-¥${yuan}`; $('sp-qty-v').textContent = `${qty} 件`;
      $('sp-trade').textContent = `¥${f(orderAOrig + 8000 - cut)}`;
      $('sp-oa-lbl').textContent = `Order-A (${qty}×¥100)`; $('sp-oa').textContent = `¥${f(orderAOrig - cut)}`;
      $('sp-items').innerHTML = cuts.map((c, i) => {
        const last = i === qty - 1, diff = c - each;
        return `<div class="sb-card ${last && diff !== 0 ? 'warn' : (last ? 'ok' : '')}"><div>${last ? (diff !== 0 ? `末项(${diff > 0 ? '+' : ''}${diff}分)` : '末项整除') : `Item #${i + 1}`}</div><div class="mono">-¥${f(c)}</div><strong class="mono">退 ¥${f(itemOrig - c)}</strong></div>`;
      }).join('');
      const sumPay = cuts.reduce((a, c) => a + (itemOrig - c), 0), d = cuts[qty - 1] - each;
      $('sp-eq').textContent = `明细合计 ¥${f(sumPay)} == Order-A · ${d === 0 ? '恰好整除' : `末项兜底 ${d > 0 ? '+' : ''}${d} 分`}`;
      state.sandboxPromptSeed = `A店 ${qty} 件 × ¥100 用 ¥${yuan} 券，末项实扣 ¥${f(cuts[qty - 1])}（差 ${d} 分），为什么只能兜底末项不能改总账？`;
    };
    bindEvents(['sp-coupon', 'sp-qty'], run); $('sp-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); run();
  }
  function renderCalcPerfEtl(pane, spec) {
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || 'HAR WebP & ETL 收益沙盘')}</div><div class="sb-ctrl"><label>首屏图片数</label><input id="pe-imgs" type="range" min="10" max="50" value="25"><span id="pe-imgs-v" class="mono" style="font-weight:700;">25 张</span></div><div class="sb-ctrl"><label>改造阶段</label><select id="pe-mode"><option value="after">Java 同步 WebP（3,011 资源 0 缺失）</option><option value="before">改造前：原图直出</option></select></div><div class="sb-grid-2"><div class="sb-card" id="pe-sc"><div>首屏传输体积</div><div class="sb-kv mono" id="pe-sz"></div></div><div class="sb-card" id="pe-tc"><div>最慢横幅耗时</div><div class="sb-kv mono" id="pe-tm"></div></div></div><div class="sb-eq" id="pe-eq"></div><button class="quiz-btn" id="pe-quiz" type="button">拿当前硬账场景考我</button></div>`;
    const run = () => {
      const imgs = Number($('pe-imgs').value), m = $('pe-mode').value; $('pe-imgs-v').textContent = `${imgs} 张`;
      if (m === 'before') { $('pe-sc').className = 'sb-card bad'; $('pe-tc').className = 'sb-card bad'; $('pe-sz').textContent = `${(imgs * 0.99).toFixed(2)} MB`; $('pe-tm').textContent = '17.0s'; $('pe-eq').className = 'sb-eq bad'; $('pe-eq').textContent = '原图直压带宽，旧脚本失稳'; }
      else { $('pe-sc').className = 'sb-card ok'; $('pe-tc').className = 'sb-card ok'; $('pe-sz').textContent = `≈ ${(imgs * 0.08).toFixed(2)} MB`; $('pe-tm').textContent = '< 1.0s'; $('pe-eq').className = 'sb-eq'; $('pe-eq').textContent = 'Java 同步 WebP + 3,011 资源全量对账 0 缺失'; }
      state.sandboxPromptSeed = `首屏 ${imgs} 张图拉 HAR 取证后改 Java 同步 WebP 对账 3,011 资源 0 缺失，如何验证发布零 regressions？`;
    };
    bindEvents(['pe-imgs', 'pe-mode'], run); $('pe-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); run();
  }
  function renderCalcGpuPrecision(pane, spec) {
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || '边缘 GPU 显存与溢出沙盘')}</div><div class="sb-ctrl"><label>运行配置</label><select id="gp-mode"><option value="fp16">AMP FP16 训练（踩坑态）</option><option value="fp32_train">FP32 训练（稳定态）</option><option value="onnx_infer">推理 FP16/ONNX（部署态）</option></select></div><div class="sb-card"><div style="display:flex;justify-content:space-between;font-size:11.5px;margin-bottom:4px;"><span>显存占用 (15.3GB)</span><span id="gp-vt" class="mono" style="font-weight:700;"></span></div><div class="vram-bar"><div id="gp-vf" class="vram-used"></div></div></div><div class="sb-grid-2"><div class="sb-card"><div>GradScaler 跳过</div><div class="sb-kv mono" id="gp-sk"></div></div><div class="sb-card"><div>收敛 / 延迟</div><div class="sb-kv mono" id="gp-lt"></div></div></div><div class="sb-eq" id="gp-eq"></div><button class="quiz-btn" id="gp-quiz" type="button">拿当前精度模式考我</button></div>`;
    const run = () => {
      const m = $('gp-mode').value;
      if (m === 'fp16') { $('gp-vt').textContent = '5.2 / 15.3 GB'; $('gp-vf').style.cssText = 'width:34%;background:var(--brick);'; $('gp-vf').textContent = '34%'; $('gp-sk').textContent = '频繁跳过'; $('gp-lt').textContent = '召回卡死'; $('gp-eq').className = 'sb-eq bad'; $('gp-eq').textContent = 'Turing FP16 分布回归分支反向梯度上溢'; }
      else if (m === 'fp32_train') { $('gp-vt').textContent = '6.5–7.9 GB'; $('gp-vf').style.cssText = 'width:47%;background:var(--gold);'; $('gp-vf').textContent = '47%'; $('gp-sk').textContent = '0% 归零'; $('gp-lt').textContent = '稳定收敛'; $('gp-eq').className = 'sb-eq'; $('gp-eq').textContent = '切 FP32 训练消除溢出，显存不到一半'; }
      else { $('gp-vt').textContent = '2.8 / 15.3 GB'; $('gp-vf').style.cssText = 'width:18%;background:var(--pine);'; $('gp-vf').textContent = '18%'; $('gp-sk').textContent = '推理态'; $('gp-lt').textContent = '1.29–1.47s'; $('gp-eq').className = 'sb-eq'; $('gp-eq').textContent = '训练 FP32 + 推理 FP16/ONNX 兼顾稳定与速度'; }
      state.sandboxPromptSeed = `在 T4 GPU 选择模式 ${m} 时，如何排查数值溢出并验证推理导出没丢精度？`;
    };
    bindEvents(['gp-mode'], run); $('gp-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); run();
  }
  function renderCalcPipelineSpeed(pane, spec) {
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || '13 节点并发提速沙盘')}</div><label class="chk-row"><input type="checkbox" id="ps-w" checked><span>warmup() 常驻显存（省冷加载 ~20s）</span></label><label class="chk-row"><input type="checkbox" id="ps-v" checked><span>QFCA+ 改 PyTorch CUDA 向量化</span></label><label class="chk-row"><input type="checkbox" id="ps-p" checked><span>parallel_group 并发 + 投票账本</span></label><div class="sb-grid-2"><div class="sb-card" id="ps-lc"><div>估算单图耗时</div><div class="sb-kv mono" id="ps-lt"></div></div><div class="sb-card ok"><div>课程迁移</div><div class="sb-kv mono">2.68 → 2.20</div></div></div><div class="sb-eq" id="ps-eq"></div><button class="quiz-btn" id="ps-quiz" type="button">拿当前优化组合考我</button></div>`;
    const run = () => {
      const w = $('ps-w').checked, v = $('ps-v').checked, p = $('ps-p').checked;
      const s = 1.4 + (w ? 0 : 20.0) + (v ? 0 : 14.5) + (p ? 0 : 2.1);
      $('ps-lt').textContent = `${s.toFixed(2)}s`;
      $('ps-lc').className = `sb-card ${w && v && p ? 'ok' : (s > 15 ? 'bad' : 'warn')}`;
      $('ps-eq').className = `sb-eq ${w && v && p ? '' : 'bad'}`;
      $('ps-eq').textContent = w && v && p ? '冷加载归零，单图压回 1.29–1.47s' : '尚有明显阻塞瓶颈';
      state.sandboxPromptSeed = `流水线开关 warmup=${w} CUDA向量化=${v} 并发=${p}，耗时 ${s.toFixed(1)}s，如何防合成数据带偏真实纹理？`;
    };
    bindEvents(['ps-w', 'ps-v', 'ps-p'], run); $('ps-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); run();
  }
  function renderCalcFunnelVote(pane, spec) {
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || '两级漏斗与加权投票沙盘')}</div><div class="sb-ctrl"><label>初筛留存率</label><input id="fv-pass" type="range" min="1" max="30" value="5"><span id="fv-pv" class="mono" style="font-weight:700;">5%</span></div><div class="sb-ctrl"><label>投票阈值</label><input id="fv-th" type="range" min="30" max="90" step="5" value="60"><span id="fv-tv" class="mono" style="font-weight:700;">0.60</span></div><div class="sb-grid-3"><div class="sb-card"><div>M1 (0.5)</div><select id="fv-a" style="width:100%;"><option value="1">命中</option><option value="0">否决</option></select></div><div class="sb-card"><div>M2 (0.3)</div><select id="fv-b" style="width:100%;"><option value="1">命中</option><option value="0">否决</option></select></div><div class="sb-card"><div>M3 (0.2)</div><select id="fv-c" style="width:100%;"><option value="0">否决</option><option value="1">命中</option></select></div></div><div class="sb-grid-2"><div class="sb-card"><div>算力节省</div><div class="sb-kv mono" id="fv-sv"></div></div><div class="sb-card"><div>加权得分</div><div class="sb-kv mono" id="fv-sc"></div></div></div><div class="sb-eq" id="fv-eq"></div><button class="quiz-btn" id="fv-quiz" type="button">拿当前投票组合考我</button></div>`;
    const run = () => {
      const pass = Number($('fv-pass').value), th = Number($('fv-th').value) / 100;
      const sc = Number($('fv-a').value) * 0.5 + Number($('fv-b').value) * 0.3 + Number($('fv-c').value) * 0.2;
      $('fv-pv').textContent = `${pass}%`; $('fv-tv').textContent = th.toFixed(2); $('fv-sv').textContent = `${100 - pass}%`; $('fv-sc').textContent = sc.toFixed(2);
      $('fv-eq').className = `sb-eq ${sc >= th ? '' : 'bad'}`;
      $('fv-eq').textContent = sc >= th ? `${sc.toFixed(2)} ≥ ${th.toFixed(2)} → 放行告警` : `${sc.toFixed(2)} < ${th.toFixed(2)} → 过滤误报`;
      state.sandboxPromptSeed = `两级漏斗初筛放行 ${pass}%，加权投票 ${sc.toFixed(2)}（阈值 ${th.toFixed(2)}），如果其中一个复核模型挂了怎么降级？`;
    };
    bindEvents(['fv-pass', 'fv-th', 'fv-a', 'fv-b', 'fv-c'], run); $('fv-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); run();
  }
  function renderCalcLabelAudit(pane, spec) {
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || '3,954 框画框清洗沙盘')}</div><div class="sb-ctrl"><label>复核方式</label><select id="la-mode"><option value="boxed">画框聚焦重审 + 困难负样本</option><option value="raw">肉眼盲审整图</option></select></div><div class="sb-grid-2"><div class="sb-card" id="la-ec"><div>误判脏标率</div><div class="sb-kv mono" id="la-er"></div></div><div class="sb-card ok"><div>归因偏差纠正</div><div class="sb-kv mono" id="la-fx"></div></div></div><div class="sb-grid-3"><div class="sb-card"><div>总量</div><strong class="mono">3,954</strong></div><div class="sb-card"><div>真实错标</div><strong class="mono">479</strong></div><div class="sb-card"><div>正样本</div><strong class="mono">3,093</strong></div></div><div class="sb-eq" id="la-eq"></div><button class="quiz-btn" id="la-quiz" type="button">拿这次清洗踩坑考我</button></div>`;
    const run = () => {
      const m = $('la-mode').value;
      if (m === 'raw') { $('la-ec').className = 'sb-card bad'; $('la-er').textContent = '≈ 20%'; $('la-fx').textContent = '未纠偏'; $('la-eq').className = 'sb-eq bad'; $('la-eq').textContent = '整图干扰误伤正样本'; }
      else { $('la-ec').className = 'sb-card ok'; $('la-er').textContent = '精准剔除'; $('la-fx').textContent = '纠正 42%'; $('la-eq').className = 'sb-eq'; $('la-eq').textContent = '画框纠偏 42%，补困难负样本压低误报'; }
      state.sandboxPromptSeed = '审 3,954 框纠偏了 42% 归因偏差，如果数据涨到 10 万框怎么避免纯人工看图？';
    };
    bindEvents(['la-mode'], run); $('la-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); run();
  }
  function renderFaultLab(pane, spec, n) {
    const chain = spec.chain || (n.anchors || []).slice(0, 4);
    const faults = spec.faults || [{ label: '高并发重复请求', prompt: `针对「${n.title}」，并发重放两次怎么防重复副作用？`, naive: '直接执行两次写入。', guarded: '唯一幂等键 + 状态条件更新。' }];
    let activeFault = 0, guarded = true;
    pane.innerHTML = `<div class="sb-box"><div class="sb-title">${esc(spec.title || `${n.title} · 故障实验台`)}</div><div class="chain-row">${chain.map((s, i) => `<span class="chain-step">${esc(s)}</span>${i < chain.length - 1 ? '<span class="chain-arrow">→</span>' : ''}`).join('')}</div><div class="fault-pills" id="fl-pills">${faults.map((f, i) => `<button class="fault-btn ${i === 0 ? 'active' : ''}" type="button" data-fidx="${i}">${esc(f.label)}</button>`).join('')}</div><div class="guard-toggle"><button id="fl-on" class="on-guarded" type="button">开启源码护栏</button><button id="fl-off" type="button">关闭护栏裸奔</button></div><div id="fl-res" class="sb-card ok"></div><button id="fl-quiz" class="quiz-btn" type="button">拿当前故障场景考我</button></div>`;
    const paint = () => {
      const f = faults[activeFault];
      $('fl-pills').querySelectorAll('[data-fidx]').forEach((b, i) => b.classList.toggle('active', i === activeFault));
      $('fl-on').className = guarded ? 'on-guarded' : ''; $('fl-off').className = !guarded ? 'on-naive' : '';
      $('fl-res').className = `sb-card ${guarded ? 'ok' : 'bad'}`;
      $('fl-res').innerHTML = guarded ? `<strong>防御生效：</strong>${esc(f.guarded)}` : `<strong>线上翻车：</strong>${esc(f.naive)}`;
      state.sandboxPromptSeed = f.prompt;
    };
    $('fl-pills').querySelectorAll('[data-fidx]').forEach((b) => b.addEventListener('click', () => { activeFault = Number(b.getAttribute('data-fidx')); paint(); }));
    $('fl-on').addEventListener('click', () => { guarded = true; paint(); }); $('fl-off').addEventListener('click', () => { guarded = false; paint(); });
    $('fl-quiz').addEventListener('click', () => quizWithScenario(state.sandboxPromptSeed)); paint();
  }

  function renderDiffAndSpots() {
    const n = activeNode(); if (!n) return;
    $('ba-before').innerHTML = `<div class="ba-head"><span style="color:var(--brick);">Before · 摸底初答</span><span class="mono">${n.before_score != null ? n.before_score + '分' : '--'}</span></div><div>${esc(n.before_answer || '尚未作答')}</div>`;
    const skel = n.after_skeleton || [];
    $('ba-after').innerHTML = `<div class="ba-head"><span style="color:var(--pine);">After · 通关骨架</span><span class="mono">${n.after_score != null ? n.after_score + '分' : '--'}</span></div>${skel.length ? `<ol class="ba-list">${skel.map((s) => `<li>${esc(s)}</li>`).join('')}</ol>` : '<div>答过 1 轮或点「点透 / 补课」自动提炼。</div>'}`;
    const spots = (state.workspace && state.workspace.blind_spots) || [];
    $('spot-list').innerHTML = spots.length ? [...spots].reverse().slice(0, 12).map((s) => `<div class="spot-item"><span class="node-id">${esc(s.node)}</span><span style="flex:1;">${esc(s.text)}</span></div>`).join('') : '<div class="panel-sub">暂无卡壳记录。</div>';
  }

  /* 30m Blind Mock Exam (Online + Offline Direct-API) */
  function fmtMMSS(sec) {
    const s = Math.max(0, sec | 0);
    return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
  }
  function renderExamDesk() {
    const ex = state.exam; if (!ex) return;
    document.body.classList.add('exam-active');
    $('zone-pill').classList.add('hidden');
    $('stuck-pill').classList.add('hidden');
    $('exam-timer-pill').classList.remove('hidden');
    $('exam-timer-pill').textContent = fmtMMSS(state.examRemainSec);
    $('btn-exam-exit').classList.remove('hidden');
    $('btn-exam-finish').classList.toggle('hidden', ex.status === 'finished');
    $('active-title').textContent = ex.offline ? '30m 盲盒模考（离线直连）' : (ex.lang === 'en' ? '30m Blind Mock (EN)' : '30m 全真盲盒模考');
    const doneTurns = (ex.records || []).length;
    $('active-meta').textContent = ex.status === 'finished' ? `已交卷 · 共 ${doneTurns} 轮` : `盲考进行中 · 第 ${Math.min(doneTurns + 1, ex.max_turns)}/${ex.max_turns} 轮`;

    let feed = (ex.turns || []).map((t) => (t.role === 'user'
      ? `<div class="bubble user"><div class="bubble-meta"><span>我</span></div><div class="bubble-body">${renderRichText(t.text)}</div></div>`
      : `<div class="bubble interviewer"><div class="bubble-meta"><span>盲测面试官</span></div><div class="bubble-body">${renderRichText(t.text)}</div></div>`)).join('');

    if (ex.status === 'finished' && ex.verdict) {
      const v = ex.verdict;
      const cls = v.decision.includes('Strong') || v.decision === 'Hire' ? 'vs-hire' : (v.decision.includes('Weak') ? 'vs-weak' : 'vs-no');
      const rx = (v.prescription_node_ids || []).map((nid) => `<button class="btn btn-sm btn-gold" type="button" onclick="jumpFromExam('${esc(nid)}')">去补短板 [${esc(nid)}]</button>`).join('');
      feed += `<div class="verdict-card"><div class="verdict-head"><span class="verdict-stamp ${cls}">${esc(v.decision)}</span><span class="mono" style="font-size:18px;font-weight:800;">${v.overall_score}/100</span></div><div style="font-size:12.5px;color:#CBD5E1;">${esc(v.summary)}</div><div><strong style="font-size:12px;color:#6EE7B7;">加分信号</strong><ul class="verdict-list">${(v.hire_signals || []).map((x) => `<li>${esc(x)}</li>`).join('') || '<li>无</li>'}</ul></div><div><strong style="font-size:12px;color:#FCA5A5;">致命破绽</strong><ul class="verdict-list">${(v.kill_shots || []).map((x) => `<li>${esc(x)}</li>`).join('') || '<li>无明显硬伤</li>'}</ul></div><div class="rx-row">${rx}</div></div>`;
    }
    if (state.busy) feed += renderThinkingCard('盲测面试官判卷中');
    $('chat-feed').innerHTML = feed;
    $('chat-feed').scrollTop = $('chat-feed').scrollHeight;
  }
  window.jumpFromExam = (nid) => { exitExam(); state.activeNodeId = nid; renderAll(); restoreCurrentDraft(); toast(`已切到短板战区 [${nid}]`); };

  async function startExam() {
    if (state.offlineMode && window.SIMobile) {
      try {
        state.exam = SIMobile.startOfflineExam(state.workspace, { duration_min: 30, lang: state.lang, persona: state.personaId });
      } catch (err) { toast(err.message); return; }
      state.examRemainSec = state.exam.duration_sec || 1800;
      clearInterval(state.examTimer);
      state.examTimer = setInterval(() => {
        if (!state.exam || state.exam.status === 'finished') { clearInterval(state.examTimer); return; }
        state.examRemainSec -= 1;
        $('exam-timer-pill').textContent = fmtMMSS(state.examRemainSec);
        if (state.examRemainSec <= 0) finishExam();
      }, 1000);
      if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
      renderExamDesk(); $('answer-input').focus();
      return;
    }
    try {
      toast('正在抽题开启 30m 盲测...');
      const res = await api('/api/exam/start', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, duration_min: 30, lang: state.lang, persona: state.personaId }) });
      state.exam = res.exam;
      state.examRemainSec = res.exam.duration_sec || 1800;
      clearInterval(state.examTimer);
      state.examTimer = setInterval(() => {
        if (!state.exam || state.exam.status === 'finished') { clearInterval(state.examTimer); return; }
        state.examRemainSec -= 1;
        $('exam-timer-pill').textContent = fmtMMSS(state.examRemainSec);
        if (state.examRemainSec <= 0) finishExam();
      }, 1000);
      if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
      renderExamDesk(); $('answer-input').focus();
    } catch (err) { toast(`开启模考失败：${err.message}`); }
  }
  async function finishExam() {
    if (!state.exam || state.busy) return;
    startThinking(); renderExamDesk();
    try {
      if (state.exam.offline && window.SIMobile) {
        state.exam = await SIMobile.finishOfflineExam(state.exam);
      } else {
        const res = await api('/api/exam/finish', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, exam_id: state.exam.exam_id, provider_id: state.providerId }) });
        state.exam = res.exam;
      }
      clearInterval(state.examTimer);
      toast(`判决已出：${state.exam.verdict.decision} (${state.exam.verdict.overall_score}/100)`);
    } catch (err) { toast(`交卷失败：${err.message}`); }
    finally { stopThinking(); renderExamDesk(); }
  }
  function exitExam() {
    clearInterval(state.examTimer); state.examTimer = null; state.exam = null;
    document.body.classList.remove('exam-active');
    renderAll(); restoreCurrentDraft();
  }

  /* Submit Drill / Exam Turn (with AbortController) */
  async function submitTurn({ explicitReveal = false, isOralFinal = false, teachBackfill = false } = {}) {
    if (state.exam && state.exam.status === 'active') {
      const ans = $('answer-input').value.trim();
      if (!ans || state.busy) { if (!ans) toast('请先回答盲测问题'); return; }
      startThinking(); renderExamDesk();
      try {
        if (state.exam.offline && window.SIMobile) {
          state.exam = await SIMobile.runOfflineExamTurn(state.exam, ans);
        } else {
          const res = await api('/api/exam/turn', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, exam_id: state.exam.exam_id, answer: ans, provider_id: state.providerId }) });
          state.exam = res.exam;
        }
        $('answer-input').value = ''; autoGrowInput();
        if (state.exam.status === 'finished') { clearInterval(state.examTimer); toast(`盲测结束：${state.exam.verdict.decision}`); }
      } catch (err) { toast(`盲测报错：${err.message}`); }
      finally { stopThinking(); renderExamDesk(); }
      return;
    }

    const n = activeNode(); if (!n || state.busy) return;
    const answer = $('answer-input').value.trim();
    if (!explicitReveal && !teachBackfill && !answer) { toast('先作答或点「点透 / +1级补课」'); return; }
    const activeSq = getActiveSq(n);
    const wasLocked = Boolean(activeSq && !activeSq.unlocked && !activeSq.practiced);

    if (state.offlineMode && window.SIMobile) {
      startThinking(); renderDesk();
      try {
        const res = await SIMobile.runDirectDrillTurn({
          workspace: state.workspace, node: n, activeSq, answer,
          persona: state.personaId, lang: state.lang,
          explicitReveal, isOralFinal, teachBackfill,
        });
        $('answer-input').value = ''; clearCurrentDraft(); autoGrowInput();
        if (wasLocked || res.fast_tracked) state.showRefDrawer = true;
        refreshMobileMoreStatus();
        if (res.fast_tracked) toast(`一击打穿，[${n.id}] 直通 Lv.4`);
        else if (res.used_direct_api) toast('已通过直连 API 判卷并入同步队列');
        else toast('已离线解锁口语标杆并入同步队列');
      } catch (err) {
        toast(`外出 API 失败：${err.message.slice(0, 60)}`);
      } finally { stopThinking(); renderAll(); }
      return;
    }

    const p = state.providers.find((x) => x.id === state.providerId);
    if (p && !p.available) { updateProviderHint(); toast('当前通道未安装'); return; }
    state.activeAbort = new AbortController();
    startThinking(); renderDesk();
    try {
      const res = await api('/api/drill/turn', {
        method: 'POST',
        signal: state.activeAbort.signal,
        body: JSON.stringify({
          workspace_id: state.workspaceId, node_id: n.id, answer,
          sub_qid: activeSq ? activeSq.qid : '',
          provider_id: state.providerId, persona: state.personaId,
          lang: state.lang, explicit_reveal: explicitReveal, is_oral_final: isOralFinal, teach_backfill: teachBackfill,
        }),
      });
      const idx = state.workspace.nodes.findIndex((x) => x.id === n.id);
      if (idx >= 0) state.workspace.nodes[idx] = res.node;
      state.workspace.sessions_count = res.workspace_summary.sessions_count;
      state.workspace.blind_spots = res.workspace_summary.blind_spots;
      if (window.SIMobile) SIMobile.saveWorkspaceCache(state.workspace, null);
      $('answer-input').value = ''; clearCurrentDraft(); autoGrowInput();
      if (wasLocked || res.fast_tracked) state.showRefDrawer = true;
      if (res.fast_tracked) toast(`一击打穿，[${n.id}] 免修直通 Lv.4`);
      else if (res.leveled_up) toast(`[${n.id}] 升级至 Lv.${res.new_level}`);
      else if (wasLocked) toast('已解锁并锻造 30 秒人话版');
      else if (res.turn.buzzword_traps && res.turn.buzzword_traps.length) toast(`拦截黑话：${res.turn.buzzword_traps.join('、')}`);
    } catch (err) {
      if (err && err.name === 'AbortError') return;
      if (err instanceof TypeError && window.SIMobile && SIMobile.loadWorkspaceCache(state.workspaceId)) {
        state.offlineMode = true; refreshMobileMoreStatus();
        toast('连接 Mac 断开，已自动切至离线口袋');
      } else {
        showBanner('err', `<span><strong>${esc(state.providerId)}</strong> 报错：${esc(err.message)}</span><button class="btn btn-sm btn-primary" type="button" onclick="switchToMock()">切回离线演示</button>`);
        toast(`调用失败：${err.message.slice(0, 60)}`);
      }
    } finally { stopThinking(); renderAll(); }
  }

  /* SQLite Bank */
  async function loadBank(domain = '') {
    const res = await api(`/api/bank/questions?workspace_id=${encodeURIComponent(state.workspaceId)}&domain=${encodeURIComponent(domain)}`);
    const stats = res.stats || { domains: [], totals: {} };
    const domSel = $('bank-domain');
    const cur = domSel.value || domain;
    domSel.innerHTML = `<option value="">全部行业 (${stats.totals.usable || 0})</option>` + stats.domains.map((d) => `<option value="${esc(d.name)}">${esc(d.name)} (${d.count})</option>`).join('');
    domSel.value = cur;
    $('bank-stats').textContent = `可用 ${stats.totals.usable || 0} · 必考 ${stats.totals.starred || 0} · 拉黑 ${stats.totals.blacklisted || 0}`;
    const items = res.questions || [];
    $('bank-list').innerHTML = items.length ? items.map((q) => `<div class="q-card ${q.status === 'starred' ? 'starred' : ''}"><div style="display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;align-items:center;"><div><span class="node-id">${esc(q.domain)}</span> <span class="mini-badge mb-muted">${esc(q.source_kind)}</span> <span class="mini-badge mb-muted">命中 ${q.hit_count}</span></div><div style="display:flex;gap:4px;"><button class="btn btn-sm" type="button" onclick="bankStatus('${esc(q.id)}','${q.status === 'starred' ? 'active' : 'starred'}')">${q.status === 'starred' ? '取消必考' : '标必考'}</button><button class="btn btn-sm" type="button" onclick="bankStatus('${esc(q.id)}','blacklisted')">拉黑</button><button class="btn btn-sm btn-primary" type="button" onclick="bankGraft('${esc(q.id)}')">嫁接成关</button></div></div><div><strong>${esc(q.question_stem)}</strong></div>${q.trap_point ? `<div style="font-size:11.5px;color:#991B1B;">测谎点：${esc(q.trap_point)}</div>` : ''}</div>`).join('') : '<div class="panel-sub">暂无母题。</div>';
  }
  window.bankStatus = async (id, status) => {
    await api('/api/bank/status', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, id, status }) });
    toast(status === 'blacklisted' ? '已拉黑该题' : '已更新状态');
    await loadBank($('bank-domain').value);
  };
  window.bankGraft = async (id) => {
    const res = await api('/api/bank/graft', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, id, allow_stretch: true }) });
    closeModals(); state.activeNodeId = res.created_ids[0] || state.activeNodeId;
    await loadWorkspace(state.workspaceId); toast(`已嫁接 [${res.created_ids[0]}]`);
  };

  /* 60s Microphone & Timer (cross-platform iOS mp4 / Chrome webm) */
  function defaultRecordLabel() {
    return (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) ? '60s 录音' : '60s 计时';
  }
  function pickSupportedAudioMime() {
    if (typeof MediaRecorder === 'undefined' || typeof MediaRecorder.isTypeSupported !== 'function') return '';
    const prefs = [
      'audio/mp4;codecs=mp4a.40.2',
      'audio/mp4',
      'audio/webm;codecs=opus',
      'audio/webm',
      'audio/ogg;codecs=opus',
    ];
    for (const m of prefs) {
      try { if (MediaRecorder.isTypeSupported(m)) return m; } catch (_) {}
    }
    return '';
  }
  function clearAudioPreview() {
    const wrap = $('audio-preview-wrap');
    const a = $('audio-preview');
    if (a) {
      try { a.pause(); } catch (_) {}
      a.removeAttribute('src');
      try { a.load(); } catch (_) {}
    }
    if (state.lastAudioUrl) {
      try { URL.revokeObjectURL(state.lastAudioUrl); } catch (_) {}
      state.lastAudioUrl = '';
    }
    if (wrap) wrap.classList.add('hidden');
  }
  async function toggleRecord() {
    if (state.timerOnly || (state.recorder && state.recorder.state === 'recording')) { stopRecording(); return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === 'undefined') {
      state.timerOnly = true; state.recRemain = 60; paintTimer(); $('answer-input').focus();
      toast('已开启 60s 倒计时（可用手机键盘语音听写）');
      state.recTimer = setInterval(() => { state.recRemain -= 1; paintTimer(); if (state.recRemain <= 0) stopRecording(); }, 1000);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = pickSupportedAudioMime();
      state.recChunks = [];
      const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      state.recorder = rec;
      rec.ondataavailable = (e) => { if (e.data && e.data.size > 0) state.recChunks.push(e.data); };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const actualType = rec.mimeType || (state.recChunks[0] && state.recChunks[0].type) || mime || 'audio/mp4';
        const blob = new Blob(state.recChunks, { type: actualType });
        if (!state.recChunks.length || blob.size === 0) {
          clearAudioPreview();
          toast('录音太短，未录到音频');
          return;
        }
        if (state.lastAudioUrl) {
          try { URL.revokeObjectURL(state.lastAudioUrl); } catch (_) {}
        }
        state.lastAudioUrl = URL.createObjectURL(blob);
        const wrap = $('audio-preview-wrap');
        const a = $('audio-preview');
        a.onerror = () => {
          clearAudioPreview();
          toast('当前浏览器无法回放该录音格式，可切用键盘语音听写');
        };
        a.src = state.lastAudioUrl;
        try { a.load(); } catch (_) {}
        if (wrap) wrap.classList.remove('hidden');
        toast('录音完成，点击播放回听');
      };
      rec.start(500);
      startSR();
      state.recRemain = 60;
      paintTimer();
      state.recTimer = setInterval(() => { state.recRemain -= 1; paintTimer(); if (state.recRemain <= 0) stopRecording(); }, 1000);
    } catch (err) { toast(`麦克风失败：${err.message}`); }
  }
  function startSR() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition; if (!SR) return;
    try {
      const sr = new SR(); sr.lang = state.lang === 'en' ? 'en-US' : 'zh-CN'; sr.continuous = true;
      sr.onresult = (e) => { const t = (e.results[e.results.length - 1] && e.results[e.results.length - 1][0] && e.results[e.results.length - 1][0].transcript) || ''; if (t) { $('answer-input').value = ($('answer-input').value + ' ' + t).trim(); autoGrowInput(); saveCurrentDraft(); } };
      sr.start(); state.recognition = sr;
    } catch (_) {}
  }
  function stopRecording() {
    clearInterval(state.recTimer); state.recTimer = null; state.timerOnly = false;
    if (state.recognition) { try { state.recognition.stop(); } catch (_) {} state.recognition = null; }
    if (state.recorder && state.recorder.state === 'recording') state.recorder.stop();
    const btn = $('act-record');
    if (btn) { btn.textContent = defaultRecordLabel(); btn.classList.remove('recording'); }
  }
  function paintTimer() {
    const btn = $('act-record');
    if (btn && (state.timerOnly || (state.recorder && state.recorder.state === 'recording'))) {
      btn.textContent = `停止 ${state.recRemain}s`; btn.classList.add('recording');
    }
  }

  /* Modals, Cheat Sheet & Backup */
  function closeModals() {
    ['cmdk-modal', 'scout-modal', 'bank-modal', 'config-modal', 'manual-modal', 'mobile-modal', 'cheat-modal'].forEach((id) => {
      if ($(id)) $(id).classList.add('hidden');
    });
  }
  window.closeModals = closeModals;
  document.querySelectorAll('.modal-mask').forEach((mask) => {
    mask.addEventListener('click', (e) => { if (e.target === mask) closeModals(); });
  });

  function setRightTab(which) {
    ['sandbox', 'backfill', 'diff'].forEach((t) => {
      $(`tab-${t}`).classList.toggle('active', t === which);
      $(`${t}-pane`).classList.toggle('hidden', t !== which);
    });
  }
  function setModalTab(which) {
    ['debrief', 'brag', 'cold'].forEach((t) => {
      $(`mtab-${t}`).classList.toggle('active', t === which);
      $(`mpane-${t}`).classList.toggle('hidden', t !== which);
    });
  }
  async function openCheatSheet() {
    try {
      const res = state.offlineMode && window.SIMobile
        ? SIMobile.buildOfflineCheatsheet(state.workspace, state.lang)
        : await api(`/api/workspace/cheatsheet?workspace_id=${encodeURIComponent(state.workspaceId)}&lang=${state.lang}`);
      state.cheatMd = res.markdown || '';
      $('cheat-meta').textContent = `${res.title} · ${res.generated_at}`;
      const rls = (res.redlines || []).map((r) => `<li><strong>[${esc(r.node_id)}] ${esc(r.title)}</strong>：${esc(r.safe_line || '严守实绩边界')}</li>`).join('') + (res.honesty_rules || []).map((h) => `<li>${esc(h)}</li>`).join('');
      const spots = (res.pinned_remedies || []).map((p) => `<li><strong>[${esc(p.node_id)}] ${esc(p.title)}</strong>：${esc(p.line)}</li>`).join('') + (res.recent_spots || []).map((s) => `<li><code>[${esc(s.node)}]</code> ${esc(s.text)}</li>`).join('');
      const metrics = (res.hard_metrics || []).map((m) => `<span class="chip mono">${esc(m)}</span>`).join('');
      const scripts = (res.power_scripts || []).map((p) => `<li><strong>[${esc(p.node_id)}] ${esc(p.title)}</strong>：${esc(p.script)}</li>`).join('');
      $('cheat-body').innerHTML = `<div class="cheat-sec"><h4>一、穿帮雷区与诚实护栏</h4><ul class="ba-list">${rls || '<li>暂无高风险雷区</li>'}</ul></div><div class="cheat-sec"><h4>二、回马枪与近期错题</h4><ul class="ba-list">${spots || '<li>暂无近期盲区</li>'}</ul></div><div class="cheat-sec"><h4>三、30 秒王牌金句与硬数字</h4>${metrics ? `<div class="cheat-metrics">${metrics}</div>` : ''}<ul class="ba-list">${scripts || '<li>答完 1 轮自动沉淀金句</li>'}</ul></div>`;
      $('cheat-modal').classList.remove('hidden');
    } catch (err) { toast(`急救卡失败：${err.message}`); }
  }
  function triggerBackupDownload() {
    if (!state.offlineMode) {
      window.location.href = `/api/workspace/backup?id=${encodeURIComponent(state.workspaceId)}`;
      toast('正在下载工作区完整备份 JSON');
      return;
    }
    if (!window.SIMobile || !state.workspace) { toast('暂无可备份数据'); return; }
    const txt = SIMobile.exportSnapshotJson(state.workspace);
    const blob = new Blob([txt], { type: 'application/json;charset=utf-8' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = `super-interviewer-${state.workspaceId}-pocket.json`; a.click(); URL.revokeObjectURL(a.href);
    toast('已导出离线口袋快照 JSON');
  }
  function toggleLanguage() {
    state.lang = state.lang === 'zh' ? 'en' : 'zh';
    $('btn-lang').textContent = state.lang === 'en' ? 'EN' : '中';
    $('btn-lang').classList.toggle('en-on', state.lang === 'en');
    if ($('m-btn-lang')) {
      $('m-btn-lang').textContent = state.lang === 'en' ? 'EN' : '中';
      $('m-btn-lang').classList.toggle('en-on', state.lang === 'en');
    }
    updateInputPlaceholder();
    toast(state.lang === 'en' ? '已切至 Simple English 口语档' : '已切回中文实战档');
  }

  /* Event Wiring */
  window.addEventListener('resize', syncMobileShellClass);
  window.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openCmdk(); }
    else if (e.key === 'Escape') { closeModals(); }
  });
  $('btn-cmdk').addEventListener('click', openCmdk);
  $('cmdk-input').addEventListener('input', (e) => { state.cmdkIdx = 0; renderCmdk(e.target.value); });
  $('cmdk-input').addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); state.cmdkIdx = Math.min(state.cmdkItems.length - 1, state.cmdkIdx + 1); renderCmdk($('cmdk-input').value); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); state.cmdkIdx = Math.max(0, state.cmdkIdx - 1); renderCmdk($('cmdk-input').value); }
    else if (e.key === 'Enter') { e.preventDefault(); pickCmdkItem(state.cmdkIdx); }
  });

  $('ws-select').addEventListener('change', (e) => loadWorkspace(e.target.value));
  $('persona-select').addEventListener('change', (e) => { state.personaId = e.target.value; mirrorSelectOptions(); toast(`已切换透镜：${e.target.selectedOptions[0].text}`); });
  $('provider-select').addEventListener('change', (e) => { state.providerId = e.target.value; updateProviderHint(); });
  $('btn-ping').addEventListener('click', async () => {
    const p = state.providers.find((x) => x.id === state.providerId);
    if (p && !p.available) { updateProviderHint(); return; }
    showBanner('', `<span>正在验活 <strong>${esc(state.providerId)}</strong>...</span>`);
    try { const res = await api('/api/providers/ping', { method: 'POST', body: JSON.stringify({ provider_id: state.providerId }) }); showBanner(res.ok ? 'ok' : 'err', `<span>${esc(res.message)}</span><button class="btn btn-sm" type="button" onclick="this.parentElement.classList.add('hidden')">收起</button>`); }
    catch (err) { showBanner('err', `<span>${esc(err.message)}</span><button class="btn btn-sm btn-primary" type="button" onclick="switchToMock()">切回演示</button>`); }
  });

  $('tree-search').addEventListener('input', (e) => { state.treeSearch = e.target.value; renderTree(); });
  document.querySelectorAll('.tree-filter-btn').forEach((b) => b.addEventListener('click', () => {
    state.treeFilter = b.getAttribute('data-tf');
    document.querySelectorAll('.tree-filter-btn').forEach((x) => x.classList.toggle('active', x === b));
    renderTree();
  }));

  $('answer-input').addEventListener('input', () => { autoGrowInput(); saveCurrentDraft(); });
  $('answer-input').addEventListener('keydown', (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') submitTurn(); });
  $('btn-send').addEventListener('click', () => submitTurn());
  $('act-reveal').addEventListener('click', () => submitTurn({ explicitReveal: true }));
  $('act-backfill').addEventListener('click', () => submitTurn({ teachBackfill: true }));
  $('act-oral').addEventListener('click', () => submitTurn({ isOralFinal: true }));
  $('act-record').addEventListener('click', toggleRecord);
  if ($('btn-clear-audio')) $('btn-clear-audio').addEventListener('click', clearAudioPreview);

  $('tab-sandbox').addEventListener('click', () => setRightTab('sandbox'));
  $('tab-backfill').addEventListener('click', () => setRightTab('backfill'));
  $('tab-diff').addEventListener('click', () => setRightTab('diff'));

  $('btn-lang').addEventListener('click', toggleLanguage);
  $('btn-diag').addEventListener('click', jumpToRecommended);
  $('btn-exam').addEventListener('click', startExam);
  $('btn-exam-finish').addEventListener('click', finishExam);
  $('btn-exam-exit').addEventListener('click', exitExam);
  $('btn-cheat').addEventListener('click', openCheatSheet);
  $('btn-cheat-copy').addEventListener('click', () => copyText(state.cheatMd));
  $('btn-cheat-dl').addEventListener('click', () => {
    const blob = new Blob([state.cheatMd], { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = `cheatsheet-${state.workspaceId}.md`; a.click(); URL.revokeObjectURL(a.href);
    toast('已下载急救卡 .md');
  });

  $('btn-scout').addEventListener('click', () => {
    if (state.workspace && state.workspace.repo_path && !$('br-repo').value.trim()) $('br-repo').value = state.workspace.repo_path;
    $('scout-modal').classList.remove('hidden');
  });
  $('mtab-debrief').addEventListener('click', () => setModalTab('debrief'));
  $('mtab-brag').addEventListener('click', () => setModalTab('brag'));
  $('mtab-cold').addEventListener('click', () => setModalTab('cold'));

  $('btn-db-submit').addEventListener('click', async () => {
    const company = $('db-company').value.trim(); const raw = $('db-text').value.trim();
    if (state.offlineMode && window.SIMobile) {
      try {
        const res = SIMobile.queueOfflineDebrief(state.workspace, { company_tag: company, raw_debrief: raw, lang: state.lang });
        $('db-text').value = ''; state.activeNodeId = res.node.id; state.showRefDrawer = true;
        closeModals(); renderAll(); refreshMobileMoreStatus();
        if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
        toast(`已离线暂存 [${res.node.id}]`);
      } catch (err) { toast(err.message); }
      return;
    }
    try {
      toast('正在关联源码并锻造补救话术...');
      const res = await api('/api/debrief/ingest', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, company_tag: company, raw_debrief: raw, provider_id: state.providerId, lang: state.lang }) });
      $('db-text').value = '';
      const wsList = await api('/api/workspaces'); state.workspaces = wsList.workspaces || [];
      $('ws-select').innerHTML = state.workspaces.map((w) => `<option value="${esc(w.id)}">${esc(w.label)}</option>`).join('');
      state.workspaceId = res.workspace_id; $('ws-select').value = res.workspace_id;
      state.activeNodeId = res.node.id; state.showRefDrawer = true; state.showSubqDrawer = false;
      closeModals(); await loadWorkspace(res.workspace_id);
      if (document.body.classList.contains('mobile-shell')) setMobileTab('desk');
      toast(`已置顶回马枪 [${res.node.id}]`);
    } catch (err) { toast(`复盘导入失败：${err.message}`); }
  });

  $('btn-br-git').addEventListener('click', async () => {
    try {
      const res = await api('/api/brag/git_preview', { method: 'POST', body: JSON.stringify({ repo_path: $('br-repo').value.trim() }) });
      $('br-commit-wrap').classList.remove('hidden');
      $('br-commit').innerHTML = (res.commits || []).map((c) => `<option value="${esc(c.hash)}">${esc(c.hash)} (${esc(c.date)}) ${esc(c.subject)}</option>`).join('') || '<option value="">无提交记录</option>';
      $('br-diff').textContent = res.diff_excerpt || '';
      toast(`已读取 ${(res.commits && res.commits.length) || 0} 条提交`);
    } catch (err) { toast(`读取 Git 失败：${err.message}`); }
  });
  $('br-commit').addEventListener('change', async (e) => {
    try { const res = await api('/api/brag/git_preview', { method: 'POST', body: JSON.stringify({ repo_path: $('br-repo').value.trim(), commit_ref: e.target.value }) }); $('br-diff').textContent = res.diff_excerpt || ''; } catch (_) {}
  });
  $('btn-br-submit').addEventListener('click', async () => {
    const story = $('br-story').value.trim();
    if (state.offlineMode && window.SIMobile) {
      try {
        const res = SIMobile.queueOfflineBrag(state.workspace, { raw_story: story, lang: state.lang });
        state.bragMd = res.obsidian_markdown || ''; $('br-out').classList.remove('hidden'); $('br-md').textContent = state.bragMd;
        state.activeNodeId = res.node.id; renderAll(); refreshMobileMoreStatus();
        toast(`已离线暂存战功 [${res.node.id}]`);
      } catch (err) { toast(err.message); }
      return;
    }
    try {
      toast('正在冻结战功并生成 Obsidian 卡片...');
      const res = await api('/api/brag/capture', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, repo_path: $('br-repo').value.trim(), commit_ref: $('br-commit').value || '', raw_story: story, provider_id: state.providerId, lang: state.lang }) });
      state.bragMd = res.obsidian_markdown || ''; $('br-out').classList.remove('hidden'); $('br-md').textContent = state.bragMd;
      const wsList = await api('/api/workspaces'); state.workspaces = wsList.workspaces || [];
      $('ws-select').innerHTML = state.workspaces.map((w) => `<option value="${esc(w.id)}">${esc(w.label)}</option>`).join('');
      state.workspaceId = res.workspace_id; $('ws-select').value = res.workspace_id;
      state.activeNodeId = res.node.id; await loadWorkspace(res.workspace_id);
      toast(`已冻结战功 [${res.node.id}]`);
    } catch (err) { toast(`保存战功失败：${err.message}`); }
  });
  $('btn-br-copy').addEventListener('click', () => copyText(state.bragMd));

  $('btn-sc-preview').addEventListener('click', async () => {
    try {
      const res = await api('/api/scout/preview', { method: 'POST', body: JSON.stringify({ repo_path: $('sc-repo').value.trim(), resume_text: $('sc-resume').value.trim(), jd_text: $('sc-jd').value.trim() }) });
      const out = $('sc-preview-out'); out.classList.remove('hidden');
      out.innerHTML = `<div class="sb-card ok"><strong>赛道：</strong>${esc(res.domain)} · <strong>目标：</strong>${esc(res.stretch_tier)}<br><strong>检索词：</strong>${res.search_queries.map(esc).join(' / ')}</div>`
        + (res.smells.length ? res.smells.slice(0, 5).map((s) => `<div class="smell-card"><strong>${esc(s.rule_id)}</strong> (${esc(s.file)}:${s.line})<br>${esc(s.interview_hook)}</div>`).join('') : '<div class="panel-sub">未扫到明显坏味道。</div>');
    } catch (err) { toast(`预览失败：${err.message}`); }
  });
  $('btn-sc-run').addEventListener('click', async () => {
    try {
      toast('正在执行证据对撞并创建独立实战库...');
      const res = await api('/api/onboarding/coldstart', {
        method: 'POST',
        body: JSON.stringify({
          workspace_id: state.workspaceId, create_new: $('sc-new-ws').checked,
          workspace_title: $('sc-title').value.trim(), repo_path: $('sc-repo').value.trim(),
          resume_text: $('sc-resume').value.trim(), jd_text: $('sc-jd').value.trim(),
          notes_markdown: $('sc-notes').value.trim(), provider_id: state.providerId, use_web_search: $('sc-web').checked,
        }),
      });
      const wsList = await api('/api/workspaces'); state.workspaces = wsList.workspaces || [];
      $('ws-select').innerHTML = state.workspaces.map((w) => `<option value="${esc(w.id)}">${esc(w.label)}</option>`).join('');
      state.workspaceId = res.workspace_id; $('ws-select').value = res.workspace_id;
      state.activeNodeId = (res.workspace && res.workspace.nodes && res.workspace.nodes[0] && res.workspace.nodes[0].id) || '';
      closeModals(); await loadWorkspace(res.workspace_id);
      toast(`已建库「${res.workspace.title}」`); $('answer-input').focus();
    } catch (err) { toast(`建库失败：${err.message}`); }
  });

  $('btn-bank').addEventListener('click', async () => { $('bank-modal').classList.remove('hidden'); await loadBank(''); });
  $('bank-domain').addEventListener('change', (e) => loadBank(e.target.value));
  $('btab-list').addEventListener('click', () => { $('btab-list').classList.add('active'); $('btab-paste').classList.remove('active'); $('bpane-list').classList.remove('hidden'); $('bpane-paste').classList.add('hidden'); });
  $('btab-paste').addEventListener('click', () => { $('btab-paste').classList.add('active'); $('btab-list').classList.remove('active'); $('bpane-paste').classList.remove('hidden'); $('bpane-list').classList.add('hidden'); });
  $('btn-paste-submit').addEventListener('click', async () => {
    try {
      const res = await api('/api/bank/paste', { method: 'POST', body: JSON.stringify({ workspace_id: state.workspaceId, domain: $('paste-domain').value.trim(), raw_notes: $('paste-text').value.trim(), provider_id: state.providerId, graft_to_workspace: $('paste-graft').checked }) });
      $('paste-text').value = ''; toast(`已入库 ${res.inserted_ids.length} 题`);
      if (res.created_node_ids.length) { state.activeNodeId = res.created_node_ids[0]; await loadWorkspace(state.workspaceId); }
      $('btab-list').click(); await loadBank('');
    } catch (err) { toast(`入库失败：${err.message}`); }
  });

  $('btn-mobile').addEventListener('click', async () => {
    try {
      const info = await api('/api/lan_info'); state.lanInfo = info;
      $('mob-status').textContent = info.lan_enabled
        ? (info.https_enabled ? `双栈 HTTP(:${info.port}) + HTTPS(:${info.https_port}) 已开启。首次手机点开 /setup 信任一次证书即可永久解锁真离线与录音：` : `局域网监听已开启（:${info.port}），推荐直接打开 /m 专版：`)
        : `当前仅监听本机。请用 python3 server.py --lan --https --port ${info.port} 重启以开启手机访问。`;
      const rows = [];
      if (info.https_enabled) {
        const setupUrl = info.setup_url || `${info.mdns_url}/setup`;
        const httpsMobile = `${info.https_mdns_url}/m`;
        rows.push(`<div class="sb-card warn"><div class="panel-sub">第 1 次手机信任 HTTPS（20 秒）</div><div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;"><span class="mono" style="font-size:12.5px;font-weight:700;">${esc(setupUrl)}</span><button class="btn btn-sm btn-primary" type="button" onclick="copyText(${esc(JSON.stringify(setupUrl))})">复制</button></div></div>`);
        rows.push(`<div class="sb-card ok"><div class="panel-sub">日常 HTTPS 手机专版（真离线 + 录音）</div><div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;"><span class="mono" style="font-size:12.5px;font-weight:700;">${esc(httpsMobile)}</span><button class="btn btn-sm btn-pine" type="button" onclick="copyText(${esc(JSON.stringify(httpsMobile))})">复制</button></div></div>`);
        (info.https_lan_urls || []).forEach((u) => {
          const ipHttps = `${u}/m`;
          rows.push(`<div class="sb-card"><div class="panel-sub">备用局域网 IP HTTPS 地址</div><div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;"><span class="mono" style="font-size:12.5px;font-weight:700;">${esc(ipHttps)}</span><button class="btn btn-sm" type="button" onclick="copyText(${esc(JSON.stringify(ipHttps))})">复制</button></div></div>`);
        });
      } else {
        const mUrl = `${info.mdns_url}/m`;
        rows.push(`<div class="sb-card ok"><div class="panel-sub">手机局域网地址</div><div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;"><span class="mono" style="font-size:13px;font-weight:700;">${esc(mUrl)}</span><button class="btn btn-sm btn-primary" type="button" onclick="copyText(${esc(JSON.stringify(mUrl))})">复制</button></div></div>`);
      }
      rows.push('<div class="sb-card"><div class="panel-sub">本机直接预览</div><div style="margin-top:6px;display:flex;gap:6px;"><a href="/m" class="btn btn-sm btn-pine" style="text-decoration:none;">预览手机版 (/m)</a><a href="/setup" class="btn btn-sm" style="text-decoration:none;">证书安装页 (/setup)</a></div></div>');
      $('mob-urls').innerHTML = rows.join('');
      $('mobile-modal').classList.remove('hidden');
    } catch (err) { toast(`读取地址失败：${err.message}`); }
  });

  /* Mobile Tab & Hub Wiring */
  document.querySelectorAll('.m-tab-btn').forEach((b) => b.addEventListener('click', () => setMobileTab(b.getAttribute('data-mtab'))));
  $('m-title-btn').addEventListener('click', () => setMobileTab('tree'));
  $('m-btn-sync').addEventListener('click', syncOfflineQueueToMac);
  $('m-btn-lang').addEventListener('click', toggleLanguage);
  $('m-btn-cheat').addEventListener('click', openCheatSheet);
  $('m-hero-diag').addEventListener('click', jumpToRecommended);
  $('mm-btn-sync').addEventListener('click', syncOfflineQueueToMac);
  $('mm-btn-reconnect').addEventListener('click', () => { if (window.SIMobile) SIMobile.setForceOffline(false); window.location.reload(); });
  if ($('mm-btn-force-refresh')) {
    $('mm-btn-force-refresh').addEventListener('click', async () => {
      toast('正在清除旧缓存并拉取最新版...');
      if (window.SIMobile) SIMobile.setForceOffline(false);
      try {
        if (window.caches && caches.keys) {
          const keys = await caches.keys();
          await Promise.all(keys.filter((k) => k.startsWith('si-shell-')).map((k) => caches.delete(k)));
        }
        if (navigator.serviceWorker && navigator.serviceWorker.getRegistrations) {
          const regs = await navigator.serviceWorker.getRegistrations();
          await Promise.all(regs.map((r) => r.unregister()));
        }
      } catch (_) {}
      const targetPath = window.location.pathname.startsWith('/m') ? '/m' : '/';
      window.location.replace(`${targetPath}?r=${Date.now()}`);
    });
  }
  $('mm-btn-sim-offline').addEventListener('click', () => {
    if (!window.SIMobile) return;
    const next = !SIMobile.getForceOffline();
    SIMobile.setForceOffline(next);
    if (next) { enterOfflineMode('已开启模拟离线'); setMobileTab('more'); }
    else window.location.reload();
  });
  $('mm-act-debrief').addEventListener('click', () => { setModalTab('debrief'); $('scout-modal').classList.remove('hidden'); });
  $('mm-act-brag').addEventListener('click', () => { setModalTab('brag'); $('scout-modal').classList.remove('hidden'); });
  $('mm-act-exam').addEventListener('click', startExam);
  $('mm-act-cheat').addEventListener('click', openCheatSheet);
  $('mm-ws-select').addEventListener('change', (e) => loadWorkspace(e.target.value));
  $('mm-persona-select').addEventListener('change', (e) => { state.personaId = e.target.value; mirrorSelectOptions(); toast(`已切换透镜：${e.target.selectedOptions[0].text}`); });
  $('mm-btn-bank').addEventListener('click', () => { if (state.offlineMode) { toast('SQLite 母题库需连 Mac（离线已缓存全量题库，可直接点「战区」筛选）'); return; } $('btn-bank').click(); });
  $('mm-api-mode').addEventListener('change', (e) => {
    const mode = e.target.value;
    $('mm-base-wrap').classList.toggle('hidden', mode !== 'openai_compat');
    if (mode === 'gemini' && !$('mm-api-model').value.includes('gemini')) $('mm-api-model').value = 'gemini-2.5-flash';
    if (mode === 'openai_compat' && $('mm-api-model').value.includes('gemini')) $('mm-api-model').value = 'deepseek-chat';
  });
  $('mm-btn-save-api').addEventListener('click', () => {
    if (!window.SIMobile) return;
    const saved = SIMobile.saveApiConfig({ mode: $('mm-api-mode').value, baseUrl: $('mm-api-base').value, model: $('mm-api-model').value, apiKey: $('mm-api-key').value });
    $('mm-api-msg').textContent = `已保存至本机（${saved.mode} / ${saved.model}）`; refreshMobileMoreStatus(); toast('已保存直连 API 配置');
  });
  $('mm-btn-ping-api').addEventListener('click', async () => {
    if (!window.SIMobile) return;
    $('mm-api-msg').textContent = '正在测通...';
    try {
      const cfg = SIMobile.saveApiConfig({ mode: $('mm-api-mode').value, baseUrl: $('mm-api-base').value, model: $('mm-api-model').value, apiKey: $('mm-api-key').value });
      const res = await SIMobile.pingDirectApi(cfg);
      $('mm-api-msg').textContent = res.message; toast(res.ok ? '外出 API 已测通' : '测通未通过');
    } catch (err) { $('mm-api-msg').textContent = err.message; toast('测通失败'); }
  });
  $('mm-btn-export').addEventListener('click', triggerBackupDownload);
  $('mm-btn-import').addEventListener('click', () => $('mm-import-file').click());
  $('mm-import-file').addEventListener('change', async (e) => {
    const file = e.target.files && e.target.files[0]; if (!file || !window.SIMobile) return;
    try {
      const parsed = SIMobile.parseSnapshotJson(await file.text());
      SIMobile.saveWorkspaceCache(parsed.workspace, null);
      (parsed.queue || []).forEach((op) => SIMobile.enqueueOp(op));
      state.workspaceId = parsed.workspace.workspace_id; state.workspace = parsed.workspace;
      state.activeNodeId = (parsed.workspace.nodes[0] && parsed.workspace.nodes[0].id) || '';
      renderAll({ forceSandbox: true }); refreshMobileMoreStatus();
      toast(`已导入 ${parsed.workspace.nodes.length} 关快照`);
    } catch (err) { toast(`导入失败：${err.message}`); }
    e.target.value = '';
  });

  $('btn-config').addEventListener('click', () => $('config-modal').classList.remove('hidden'));
  $('btn-backup-ws').addEventListener('click', triggerBackupDownload);
  $('btn-save-cfg').addEventListener('click', async () => {
    try {
      const payload = { openai_compat: { base_url: $('cfg-url').value.trim(), model: $('cfg-model').value.trim() } };
      const k = $('cfg-key').value.trim(); if (k) payload.openai_compat.api_key = k;
      const res = await api('/api/providers/config', { method: 'POST', body: JSON.stringify(payload) });
      state.providers = res.providers || []; renderProviderSelect(); closeModals(); toast('配置已保存至 private/');
    } catch (err) { toast(`保存失败：${err.message}`); }
  });

  boot().catch((err) => toast(`初始化失败：${err.message}`));
})();
