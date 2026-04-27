// Video Gateway - Complete Frontend Application
const App = {
  currentPage: 'dashboard',
  currentTaskId: null,
  models: [],
  providers: [],

  async init() {
    this.setupNavigation();
    await this.loadModels();
    this.loadPage('dashboard');
  },

  toast(msg, type = 'info') {
    const c = document.getElementById('toast-container');
    const el = document.createElement('div');
    el.className = `toast toast-${type}`;
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity 0.3s'; setTimeout(() => el.remove(), 300); }, 3500);
  },

  // Load model list from API
  async loadModels() {
    try {
      const data = await API.getModels();
      this.models = data.models || [];
    } catch { this.models = []; }
  },

  // Get models matching a capability, filtered by model pool prefs
  getModelsByCapability(cap) {
    let prefs = {};
    try { prefs = JSON.parse(localStorage.getItem('vg_model_prefs') || '{}'); } catch {}
    return this.models.filter(m => {
      if (!(m.capabilities || []).includes(cap)) return false;
      const key = `${m.provider || 'unknown'}/${m.name}`;
      // Default to enabled if no preference saved
      return prefs[key] !== false;
    });
  },
  getProviderForModel(modelName) {
    const m = this.models.find(x => x.name === modelName || x.id === modelName);
    return m ? (m.provider || '') : '';
  },

  // Navigation
  setupNavigation() {
    window.addEventListener('hashchange', () => {
      const page = location.hash.replace('#', '') || 'dashboard';
      if (page !== this.currentPage) this.loadPage(page);
    });
  },

  async loadPage(page) {
    this.currentTaskId = null;
    this.currentPage = page;
    document.querySelectorAll('.nav-item').forEach(el => el.classList.toggle('active', el.dataset.page === page));
    const content = document.getElementById('page-content');
    content.innerHTML = '<div class="loading-overlay"><div class="spinner"></div> 加载中...</div>';

    try {
      switch (page) {
        case 'dashboard': await this.renderDashboard(content); break;
        case 'settings': await this.renderSettings(content); break;
        case 'scenario1': await this.renderScenario1(content); break;
        case 'scenario2': await this.renderScenario2(content); break;
        case 'scenario3': await this.renderScenario3(content); break;
        case 'batch': await this.renderBatch(content); break;
        case 'tasks': await this.renderTasks(content); break;
        default: content.innerHTML = '<div class="empty-state"><div class="empty-icon">📄</div><p>页面未找到</p></div>';
      }
    } catch (e) {
      content.innerHTML = `<div class="empty-state"><div class="empty-icon">⚠️</div><p>加载失败: ${e.message}</p></div>`;
    }
  },

  // ==================== DASHBOARD ====================
  async renderDashboard(container) {
    let modelsData, healthData;
    try {
      [modelsData, healthData] = await Promise.all([API.getModels(), API.getAccountHealth()]);
    } catch { modelsData = { models: [] }; healthData = { accounts: [] }; }

    const totalModels = modelsData.models.length;
    const accounts = healthData.accounts || [];
    const healthy = accounts.filter(a => a.healthy).length;
    const total = accounts.length;
    const activeTasks = accounts.reduce((s, a) => s + (a.active_tasks || 0), 0);

    container.innerHTML = `
      <div class="page-header" style="display:flex;justify-content:space-between;align-items:flex-start">
        <div><h2>📊 控制面板</h2><p>视频生成网关运行状态</p></div>
        <button class="btn btn-outline btn-sm" onclick="App.refreshDashboard()">🔄 刷新</button>
      </div>
      <div class="grid-4">
        <div class="stat-card"><div class="stat-value">${totalModels}</div><div class="stat-label">可用模型</div></div>
        <div class="stat-card"><div class="stat-value">${healthy}/${total}</div><div class="stat-label">健康账号</div></div>
        <div class="stat-card"><div class="stat-value">${activeTasks}</div><div class="stat-label">进行中任务</div></div>
        <div class="stat-card"><div class="stat-value">${total}</div><div class="stat-label">总账号数</div></div>
      </div>
      <div class="card">
        <div class="card-header"><span class="card-title">厂商健康状态</span></div>
        <div id="health-list">${this.renderHealthList(accounts)}</div>
      </div>
      <div class="card">
        <div class="card-header">
          <span class="card-title">最近任务</span>
          <a class="btn btn-outline btn-sm" href="#tasks">查看全部</a>
        </div>
        <div id="recent-tasks"><div class="loading-overlay"><div class="spinner spinner-sm"></div> 加载中...</div></div>
      </div>
    `;

    try {
      const tasksData = await API.listTasks('limit=10');
      const el = document.getElementById('recent-tasks');
      if (!tasksData.tasks || tasksData.tasks.length === 0) {
        el.innerHTML = '<div class="empty-state" style="padding:20px"><p>暂无任务</p></div>';
      } else {
        el.innerHTML = tasksData.tasks.map(t => `<div class="task-item" onclick="App.showTaskDetail('${t.id}')" style="cursor:pointer">
          <div class="task-info">
            <div class="task-model">${t.model || t.id.slice(0, 8)}</div>
            <div class="task-meta">${t.provider || ''} · ${this.formatDate(t.created_at)}</div>
          </div>
          <span class="badge badge-${t.status === 'completed' ? 'success' : t.status === 'failed' ? 'danger' : t.status === 'running' ? 'warning' : 'primary'}">${t.status}</span>
        </div>`).join('');
      }
    } catch { document.getElementById('recent-tasks').innerHTML = '<div class="empty-state" style="padding:20px"><p>加载失败</p></div>'; }
  },

  async refreshDashboard() {
    const content = document.getElementById('page-content');
    await this.renderDashboard(content);
    this.toast('已刷新', 'success');
  },

  renderHealthList(accounts) {
    if (!accounts || accounts.length === 0) return '<div class="empty-state" style="padding:16px"><p>暂无账号</p></div>';
    const byProvider = {};
    accounts.forEach(a => {
      if (!byProvider[a.provider]) byProvider[a.provider] = [];
      byProvider[a.provider].push(a);
    });
    return Object.entries(byProvider).map(([provider, accts]) => `<div style="margin-bottom:12px">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
        <strong>${provider}</strong> <span>${accts.filter(a => a.healthy).length}/${accts.length} 健康</span>
      </div>
      ${accts.map(a => `<div style="display:flex;justify-content:space-between;padding:6px 10px;background:var(--bg);border-radius:4px;margin-bottom:4px;font-size:13px">
        <span>${a.account_id}</span>
        <span><span class="badge badge-${a.healthy ? 'success' : 'danger'}">${a.healthy ? '● 在线' : '○ 离线'}</span> RPM ${a.current_rpm}/${a.rpm_limit}</span>
      </div>`).join('')}
    </div>`).join('');
  },

  // ==================== TASK LIST PAGE ====================
  async renderTasks(container) {
    container.innerHTML = `
      <div class="page-header"><h2>📋 任务管理</h2><p>查看和管理所有生成任务</p></div>
      <div class="card">
        <div class="card-header">
          <span class="card-title">所有任务</span>
          <div style="display:flex;gap:8px">
            <select id="task-filter-status" onchange="App.refreshTaskList()">
              <option value="">全部状态</option>
              <option value="pending">等待中</option>
              <option value="running">进行中</option>
              <option value="completed">已完成</option>
              <option value="failed">失败</option>
              <option value="cancelled">已取消</option>
            </select>
            <button class="btn btn-outline btn-sm" onclick="App.refreshTaskList()">🔄</button>
          </div>
        </div>
        <div id="task-list-content"><div class="loading-overlay"><div class="spinner"></div> 加载中...</div></div>
      </div>
    `;
    await this.refreshTaskList();
  },

  async refreshTaskList() {
    const el = document.getElementById('task-list-content');
    if (!el) return;
    const status = document.getElementById('task-filter-status')?.value || '';
    try {
      const data = await API.listTasks(status ? `status=${status}&limit=50` : 'limit=50');
      if (!data.tasks || data.tasks.length === 0) {
        el.innerHTML = '<div class="empty-state" style="padding:40px"><p>暂无任务</p></div>'; return;
      }
      el.innerHTML = data.tasks.map(t => `<div class="task-item">
        <div class="task-info">
          <div class="task-model">${t.model || t.id.slice(0, 8)}</div>
          <div class="task-meta">${t.provider || ''} · ${this.formatDate(t.created_at)} ${t.duration_ms ? '· ' + (t.duration_ms/1000).toFixed(1) + 's' : ''}</div>
          ${t.media_urls && t.media_urls.length ? `<div style="margin-top:4px;font-size:12px">📎 ${t.media_urls.length} 个文件</div>` : ''}
        </div>
        <div style="display:flex;align-items:center;gap:8px">
          <span class="badge badge-${t.status === 'completed' ? 'success' : t.status === 'failed' ? 'danger' : t.status === 'running' ? 'warning' : 'primary'}">${t.status}</span>
          ${t.status === 'running' || t.status === 'pending' ? `<button class="btn btn-danger btn-sm" onclick="App.cancelTask('${t.id}')">取消</button>` : ''}
        </div>
      </div>`).join('');
    } catch { el.innerHTML = '<div class="empty-state" style="padding:40px"><p>加载失败</p></div>'; }
  },

  async cancelTask(id) {
    if (!confirm('确定取消此任务?')) return;
    try {
      await API.cancelTask(id);
      this.toast('任务已取消', 'success');
      this.refreshTaskList();
    } catch (e) { this.toast(e.message, 'error'); }
  },

  async showTaskDetail(id) {
    try {
      const task = await API.getTask(id);
      const msg = `ID: ${task.id}\n模型: ${task.model}\n厂商: ${task.provider}\n状态: ${task.status}\n错误: ${task.error_message || '无'}\n媒体: ${(task.media_urls || []).join(', ') || '无'}`;
      alert(msg);
    } catch (e) { this.toast(e.message, 'error'); }
  },

  formatDate(iso) {
    if (!iso) return '';
    try { return new Date(iso).toLocaleString(); } catch { return iso; }
  },

  // ==================== SETTINGS ====================
  async renderSettings(container) {
    container.innerHTML = `
      <div class="page-header"><h2>⚙️ API 配置</h2><p>管理各厂商的 API Key 和模型调度池</p></div>
      <div id="providers-settings"><div class="loading-overlay"><div class="spinner"></div> 加载中...</div></div>
    `;
    try {
      const data = await API.getSettings();
      this.providers = data.providers || [];
      this.renderProviderSettings();
      this.renderModelPoolConfig();
    } catch (e) {
      document.getElementById('providers-settings').innerHTML = `<div class="empty-state" style="padding:40px"><p>加载失败: ${e.message}</p></div>`;
    }
  },

  renderModelPoolConfig() {
    const el = document.getElementById('providers-settings');
    if (!el) return;

    // Read model enabled state from localStorage
    let modelPrefs = {};
    try { modelPrefs = JSON.parse(localStorage.getItem('vg_model_prefs') || '{}'); } catch {}

    const allModels = this.models.length ? this.models : [];
    const byProvider = {};
    allModels.forEach(m => {
      const p = m.provider || 'unknown';
      if (!byProvider[p]) byProvider[p] = [];
      byProvider[p].push(m);
    });

    let sectionHtml = `<div class="card" style="margin-top:20px">
      <div class="card-header"><span class="card-title">🧠 模型调度池配置</span></div>
      <div class="card-desc" style="margin-bottom:12px">勾选要加入调度池的模型，未勾选的模型将不会出现在场景页面中</div>`;

    for (const [provider, models] of Object.entries(byProvider)) {
      sectionHtml += `<div style="margin-bottom:12px">
        <strong style="font-size:14px">${provider}</strong>
        <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:6px">
          ${models.map(m => {
            const key = `${provider}/${m.name}`;
            // Default to enabled if no preference saved
            const enabled = modelPrefs[key] !== false;
            return `<label class="model-option" style="cursor:pointer;font-size:12px;padding:6px 12px;${enabled ? 'selected' : ''}"
              onclick="App.toggleModelPref('${provider}', '${m.name}', this)">
              <input type="checkbox" ${enabled ? 'checked' : ''} style="display:none"> ${m.name}
            </label>`;
          }).join('')}
        </div>
      </div>`;
    }
    sectionHtml += `</div>`;
    el.innerHTML += sectionHtml;
  },

  toggleModelPref(provider, modelName, el) {
    const key = `${provider}/${modelName}`;
    let prefs = {};
    try { prefs = JSON.parse(localStorage.getItem('vg_model_prefs') || '{}'); } catch {}
    const current = prefs[key] !== false;
    prefs[key] = !current;
    localStorage.setItem('vg_model_prefs', JSON.stringify(prefs));
    el.classList.toggle('selected');
    el.querySelector('input[type="checkbox"]').checked = !current;
    this.toast(`${modelName} ${!current ? '已加入' : '已移出'}调度池`, 'info');
  },

  renderProviderSettings() {
    const el = document.getElementById('providers-settings');
    if (!el) return;
    el.innerHTML = this.providers.map(p => {
      const accts = p.accounts.length ? p.accounts : [{ id: 'default', api_key: '', api_secret: '', base_url: '' }];
      return `
      <div class="card" id="provider-card-${p.name}">
        <div class="card-header">
          <div>
            <span class="card-title">${p.name}</span>
            <span class="provider-chip" style="margin-left:8px">
              <span class="dot ${accts.some(a => a.enabled) ? 'online' : 'offline'}"></span>
              <span class="acct-count">${accts.length}</span> 账号
            </span>
          </div>
          <span class="badge badge-${p.has_runtime_overrides ? 'warning' : 'primary'}">${p.has_runtime_overrides ? '已自定义' : '默认'}</span>
        </div>
        <div class="card-desc" style="margin-bottom:12px">${p.description || ''}</div>
        <div class="accounts-container" id="accts-${p.name}">
          ${accts.map((a, i) => this.renderAccountFields(p.name, a, i)).join('')}
        </div>
        <div style="margin-top:8px">
          <button class="btn btn-outline btn-sm" onclick="App.addAccount('${p.name}')">+ 添加账号</button>
        </div>
        <div class="grid-2" style="margin-top:12px">
          <div></div>
          <div class="form-group">
            <label>测试连接</label>
            <div style="display:flex;gap:8px">
              <select class="test-model" data-provider="${p.name}" style="flex:1">
                <option value="">默认模型</option>
                ${(p.models || []).map(m => `<option value="${m.name}">${m.name}</option>`).join('')}
              </select>
              <button class="btn btn-outline btn-sm test-btn" onclick="App.testProvider('${p.name}')">测试</button>
            </div>
            <div id="test-result-${p.name}" class="hint" style="margin-top:6px"></div>
          </div>
        </div>
        <div style="display:flex;gap:8px;margin-top:12px;padding-top:12px;border-top:1px solid var(--border)">
          <button class="btn btn-primary btn-sm" onclick="App.saveProvider('${p.name}')">💾 保存配置</button>
          <button class="btn btn-outline btn-sm" onclick="App.resetProvider('${p.name}')">↺ 重置为默认</button>
        </div>
      </div>`;
    }).join('');
  },

  // Per-provider auth metadata (researched from actual API docs)
  providerAuthInfo: {
    kling:     { auth: 'Bearer 或 MD5 签名', keyLabel: 'API Key', secretLabel: 'API Secret (用于 MD5 签名)',  secretReq: false, keyHint: '开通可灵 API 后获取的 access_key', secretHint: '用于请求签名, 不填则用 Bearer 认证', urlHint: 'https://api-beijing.klingai.com' },
    runway:    { auth: 'X-API-Key 自定义头', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'Runway 平台 API Key', urlHint: 'https://api.runway.team/v1' },
    luma:      { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'Luma 平台 API Key', urlHint: 'https://api.lumalabs.ai/v1' },
    seedance:  { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: '火山方舟 API Key', urlHint: 'https://ark.cn-beijing.volces.com' },
    jimeng:    { auth: 'HMAC-SHA256 V4 签名', keyLabel: 'Access Key', secretLabel: 'Secret Key', secretReq: true, keyHint: '火山引擎 access key', secretHint: '火山引擎 secret key (必填, 用于 V4 签名)', urlHint: 'https://visual.volcengineapi.com' },
    vidu:      { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: '阿里云百炼 API Key', urlHint: 'https://dashscope.aliyuncs.com/api/v1' },
    minimax:   { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'MiniMax 平台 API Key', urlHint: 'https://api.minimaxi.com/v1' },
    wan:       { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: '阿里云百炼 API Key', urlHint: 'https://dashscope.aliyuncs.com/api/v1' },
    sora:      { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'OpenAI API Key', urlHint: 'https://api.openai.com/v1' },
    veo:       { auth: 'x-goog-api-key 头', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'Google AI Studio API Key', urlHint: 'https://generativelanguage.googleapis.com/v1' },
    cogvideo:  { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: '智谱 AI API Key', urlHint: 'https://open.bigmodel.cn/api/paas/v4' },
    pixverse:  { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'PixVerse 平台 API Key', urlHint: 'https://api.pixverse.ai/v1' },
    pika:      { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'Pika API Key (需合作申请)', urlHint: 'https://api.pika.art/v1' },
    midjourney:{ auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: '第三方 Discord 桥接 API Key', urlHint: '需第三方服务商提供' },
    comfyui:   { auth: '无 / Bearer (可选)', keyLabel: 'API Key (可选)', secretLabel: null, secretReq: false, keyHint: '自建 ComfyUI 可不填', urlHint: 'http://localhost:8188' },
    seedream:  { auth: 'Bearer Token (OpenAI 兼容)', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: '火山方舟 API Key', urlHint: 'https://ark.cn-beijing.volces.com/api/v3' },
    stability: { auth: 'Bearer Token', keyLabel: 'API Key', secretLabel: null, secretReq: false, keyHint: 'Stability AI API Key', urlHint: 'https://api.stability.ai/v2beta' },
  },

  renderAccountFields(provider, account, index) {
    const info = this.providerAuthInfo[provider] || {};
    const aid = account.id || `account-${index}`;
    const uid = `${provider}-${index}`;
    return `<div class="account-entry" id="acct-entry-${uid}" style="border:1px solid var(--border);border-radius:var(--radius-sm);padding:12px;margin-bottom:10px">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
        <input class="account-id" value="${aid}" placeholder="取个好记的名字，如：主账号/备用1" style="width:auto;min-width:200px;font-size:13px;padding:6px 10px">
        <button class="btn btn-danger btn-sm" onclick="App.removeAccount('${provider}', '${uid}')" title="删除此账号">✕</button>
      </div>
      <div style="font-size:11px;color:var(--text-dim);margin-bottom:8px">认证方式: ${info.auth || 'Bearer Token'}</div>
      <div class="grid-2" style="gap:8px">
        <div class="form-group" style="margin:0">
          <label style="font-size:11px">${info.keyLabel || 'API Key'} <span style="color:var(--danger)">*</span> ${account.api_key && account.api_key.includes('****') ? `<span style="color:var(--warning)">(已配置)</span>` : ''}</label>
          <input type="text" class="settings-key" value="${account.api_key || ''}" placeholder="${info.keyHint || 'API Key'}">
        </div>
        ${info.secretLabel ? `<div class="form-group" style="margin:0">
          <label style="font-size:11px">${info.secretLabel} ${info.secretReq ? '<span style="color:var(--danger)">*</span>' : ''}</label>
          <input type="text" class="settings-secret" value="${account.api_secret || ''}" placeholder="${info.secretHint || 'API Secret'}">
        </div>` : ''}
        <div class="form-group" style="margin:0">
          <label style="font-size:11px">Base URL</label>
          <input type="text" class="settings-base-url" value="${account.base_url || ''}" placeholder="${info.urlHint || 'Base URL'}">
        </div>
        <div class="form-group" style="margin:0;display:flex;align-items:flex-end;padding-bottom:4px;gap:12px">
          <label style="font-size:11px"><input type="checkbox" class="settings-enabled" ${account.enabled !== false ? 'checked' : ''}> 启用</label>
          <div><label style="font-size:11px">权重 <input type="number" class="settings-weight" value="${account.weight || 10}" min="1" max="100" style="width:60px;padding:4px 6px"></label></div>
        </div>
      </div>
    </div>`;
  },

  addAccount(provider) {
    const container = document.getElementById(`accts-${provider}`);
    if (!container) return;
    const count = container.children.length;
    const uid = `${provider}-new-${Date.now()}`;
    const dummy = { id: `account-${count + 1}`, api_key: '', api_secret: '', base_url: '', enabled: true, weight: 10 };
    container.insertAdjacentHTML('beforeend', this.renderAccountFields(provider, dummy, uid));
    this.toast('已添加新账号', 'info');
  },

  removeAccount(provider, uid) {
    const entry = document.getElementById(`acct-entry-${uid}`);
    if (!entry) return;
    if (!confirm('确定删除此账号?')) return;
    const container = document.getElementById(`accts-${provider}`);
    const count = container ? container.children.length : 0;
    if (count <= 1) { this.toast('至少保留一个账号', 'error'); return; }
    entry.remove();
    const span = document.querySelector(`#provider-card-${provider} .acct-count`);
    if (span) span.textContent = container.children.length;
    this.toast('账号已删除', 'info');
  },

  async saveProvider(name) {
    const container = document.getElementById(`accts-${name}`);
    if (!container) { this.toast('未找到账号配置', 'error'); return; }
    const entries = container.querySelectorAll('.account-entry');
    const accounts = [];
    entries.forEach(entry => {
      accounts.push({
        id: entry.querySelector('.account-id')?.value || 'default',
        api_key: entry.querySelector('.settings-key')?.value || '',
        api_secret: entry.querySelector('.settings-secret')?.value || '',
        base_url: entry.querySelector('.settings-base-url')?.value || '',
        enabled: entry.querySelector('.settings-enabled')?.checked !== false,
        weight: parseInt(entry.querySelector('.settings-weight')?.value) || 10,
      });
    });
    try {
      await API.updateProvider(name, { accounts });
      this.toast(`${name} 配置已保存 (${accounts.length} 个账号)`, 'success');
      const data = await API.getSettings();
      this.providers = data.providers || [];
      this.renderProviderSettings();
      this.renderModelPoolConfig();
    } catch (e) { this.toast(`保存失败: ${e.message}`, 'error'); }
  },

  async resetProvider(name) {
    if (!confirm(`确定重置 ${name} 的配置?`)) return;
    try {
      await API.deleteProvider(name);
      this.toast(`${name} 已重置为默认`, 'success');
      const data = await API.getSettings();
      this.providers = data.providers || [];
      this.renderProviderSettings();
    } catch (e) { this.toast(`重置失败: ${e.message}`, 'error'); }
  },

  async testProvider(name) {
    const btn = document.querySelector(`.test-btn[onclick*="'${name}'"]`);
    const resultEl = document.getElementById(`test-result-${name}`);
    const modelSelect = document.querySelector(`.test-model[data-provider="${name}"]`);
    const keyInput = document.querySelector(`#provider-card-${name} .settings-key`);
    btn.disabled = true; btn.innerHTML = '<div class="spinner spinner-sm"></div> 测试中...';
    resultEl.textContent = '';
    try {
      const res = await API.testConnection({ provider: name, api_key: keyInput ? keyInput.value : '', model: modelSelect ? modelSelect.value : '' });
      resultEl.innerHTML = res.status === 'ok'
        ? '<span style="color:var(--success)">✅ 连接成功</span>'
        : `<span style="color:var(--danger)">❌ ${res.message}</span>`;
      if (res.status === 'ok') this.toast(`${name} 连接成功`, 'success');
    } catch (e) { resultEl.innerHTML = `<span style="color:var(--danger)">❌ ${e.message}</span>`; }
    btn.disabled = false; btn.textContent = '测试';
  },

  // ==================== SCENARIO 1: Image Generation ====================
  async renderScenario1(container) {
    // Seedream models for image generation
    const i2iModels = this.getModelsByCapability('text-to-image');
    const models = i2iModels.length ? i2iModels : [
      { name: 'doubao-seedream-5-0-260128', provider: 'seedream' },
      { name: 'doubao-seedream-4-5-251128', provider: 'seedream' },
      { name: 'doubao-seedream-4-0-250828', provider: 'seedream' },
    ];

    container.innerHTML = `
      <div class="page-header"><h2>🖼️ 生成参考图</h2><p>使用图像生成模型创建高质量参考图，支持文生图和图生图</p></div>
      <div class="grid-2">
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">生成参数</span></div>
            <div class="form-group">
              <label>选择模型</label>
              <div class="model-selector" id="s1-models">
                ${models.map((m, i) => `<div class="model-option ${i === 0 ? 'selected' : ''}" data-model="${m.name}" onclick="App.selectModelOption('s1', this)">${m.name.replace(/^doubao-seedream-/, 'Seedream ').replace(/-/g, ' ')}</div>`).join('')}
              </div>
            </div>
            <div class="form-group">
              <label>提示词 (Prompt) <span style="color:var(--danger)">*</span></label>
              <textarea id="s1-prompt" rows="3" placeholder="描述图像内容，如：一只穿着宇航服的柯基在月球上，电影级光照，4K 画质"></textarea>
            </div>
            <div class="form-group">
              <label>负面提示 (Negative Prompt)</label>
              <input id="s1-neg" placeholder="不想出现的内容，如：模糊、低质量、变形">
            </div>
            <div class="form-group">
              <label>参考图 (可选，用于图生图)</label>
              <div class="upload-area" id="s1-upload" onclick="App.triggerUpload('s1')">
                <div id="s1-placeholder">点击上传参考图片</div>
                <img id="s1-preview" class="upload-preview" style="display:none">
              </div>
              <input type="file" id="s1-file" accept="image/*" style="display:none" onchange="App.handleUpload('s1', this)">
              <button class="btn btn-outline btn-sm" onclick="App.clearUpload('s1')" style="margin-top:4px;display:none" id="s1-clear">清除</button>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>尺寸</label>
                <select id="s1-size"><option value="2K">2K (高清)</option><option value="3K">3K (超清)</option></select>
              </div>
              <div class="form-group">
                <label>宽高比</label>
                <select id="s1-aspect">
                  <option value="16:9">16:9 (横屏)</option>
                  <option value="9:16">9:16 (竖屏)</option>
                  <option value="1:1">1:1 (方形)</option>
                  <option value="4:3">4:3</option>
                  <option value="3:4">3:4</option>
                  <option value="21:9">21:9 (超宽)</option>
                </select>
              </div>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>输出格式</label>
                <select id="s1-format"><option value="png">PNG</option><option value="jpeg">JPEG</option></select>
              </div>
              <div class="form-group">
                <label>生成数量</label>
                <select id="s1-n"><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option></select>
              </div>
            </div>
            <div class="form-group">
              <label>随机种子 (Seed, 0=随机)</label>
              <input id="s1-seed" type="number" value="0" min="0" max="999999">
            </div>
            <div class="form-group" style="display:flex;gap:16px">
              <label><input type="checkbox" id="s1-watermark" checked> 水印</label>
              <label><input type="checkbox" id="s1-websearch"> 联网搜索</label>
            </div>
            <button class="btn btn-primary btn-block" id="s1-submit" onclick="App.runScenario1()">🎨 生成参考图</button>
          </div>
        </div>
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">生成结果</span></div>
            <div id="s1-result" class="result-box"><div class="empty-state" style="padding:20px"><p>填写左侧参数后开始生成</p></div></div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">历史记录</span><button class="history-toggle" onclick="App.toggleHistory('s1')">📋 显示</button></div>
            <div id="s1-history" class="history-panel" style="display:none"></div>
          </div>
        </div>
      </div>`;
    this.loadHistory('s1');
  },

  async runScenario1() {
    const btn = document.getElementById('s1-submit');
    const resultEl = document.getElementById('s1-result');
    const prompt = document.getElementById('s1-prompt').value.trim();
    if (!prompt) { this.toast('请输入提示词', 'error'); return; }

    btn.disabled = true; btn.innerHTML = '<div class="spinner spinner-sm"></div> 生成中...';
    resultEl.innerHTML = '<div class="loading-overlay"><div class="spinner"></div> 提交任务...</div>';

    try {
      const params = {
        model: this.getSelectedModel('s1'),
        prompt,
        task_type: 'text-to-image',
        resolution: document.getElementById('s1-size').value,
        aspect_ratio: document.getElementById('s1-aspect').value,
        output_format: document.getElementById('s1-format').value,
        n: parseInt(document.getElementById('s1-n').value),
        watermark: document.getElementById('s1-watermark').checked,
      };
      const seed = parseInt(document.getElementById('s1-seed').value);
      if (seed > 0) params.seed = seed;
      const neg = document.getElementById('s1-neg').value.trim();
      if (neg) params.negative_prompt = neg;
      if (document.getElementById('s1-websearch').checked) params.web_search = true;
      const img = this.getUploadedImage('s1');
      if (img) params.image_url = img;

      const resp = await API.submitTask(params);
      resultEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 任务已提交 (${resp.id.slice(0, 8)})...</div>`;

      const task = await API.pollTask(resp.id, (t) => {
        resultEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 处理中... ${t.progress || ''}</div>`;
      });

      if (task.status === 'completed') {
        const urls = task.media_urls || [];
        if (urls.length > 0) {
          resultEl.innerHTML = `<div style="margin-bottom:8px;color:var(--success)">✅ 生成完成 (${urls.length} 张)</div>
            <div class="media-grid">${urls.map(u => `<div class="media-item"><a href="${u}" target="_blank"><img src="${u}" alt="生成图片"></a></div>`).join('')}</div>`;
          this.toast('参考图生成完成', 'success');
          this.saveHistory('s1', { model: params.model, prompt, urls, status: 'completed', type: 'seedream' });
        } else {
          resultEl.innerHTML = '<div style="color:var(--warning)">⚠️ 完成但未获取到图片 URL</div>';
        }
      } else if (task.status === 'failed') {
        resultEl.innerHTML = `<div style="color:var(--danger)">❌ 失败: ${task.error_message || '未知'}</div>`;
        this.toast('生成失败', 'error');
      }
    } catch (e) {
      resultEl.innerHTML = `<div style="color:var(--danger)">❌ 错误: ${e.message}</div>`;
      this.toast(e.message, 'error');
    }
    btn.disabled = false; btn.innerHTML = '🎨 生成参考图';
  },

  // ==================== SCENARIO 2: Image-to-Video ====================
  async renderScenario2(container) {
    const models = this.getModelsByCapability('image-to-video');
    const displayModels = models.length ? models : [
      { name: 'jimeng_ti2v_v30_pro', provider: 'jimeng' },
      { name: 'kling-v3-omni', provider: 'kling' },
      { name: 'kling-v2.6', provider: 'kling' },
      { name: 'doubao-seedance-2-0-260128', provider: 'seedance' },
      { name: 'vidu/viduq3-pro_img2video', provider: 'vidu' },
    ];

    container.innerHTML = `
      <div class="page-header"><h2>🎞️ 分镜图生成视频</h2><p>上传参考图作为首帧，生成连贯的视频片段，支持多模态参考</p></div>
      <div class="grid-2">
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">视频参数</span></div>
            <div class="form-group">
              <label>选择模型</label>
              <div class="model-selector" id="s2-models" style="max-height:120px;overflow-y:auto">
                ${displayModels.map((m, i) => `<div class="model-option ${i === 0 ? 'selected' : ''}" data-model="${m.name}" onclick="App.selectModelOption('s2', this)">${m.name}</div>`).join('')}
              </div>
            </div>
            <div class="form-group">
              <label>参考图 (分镜图) <span style="color:var(--danger)">*</span></label>
              <div class="upload-area" id="s2-upload" onclick="App.triggerUpload('s2')">
                <div id="s2-placeholder">点击上传分镜参考图片</div>
                <img id="s2-preview" class="upload-preview" style="display:none">
              </div>
              <input type="file" id="s2-file" accept="image/*" style="display:none" onchange="App.handleUpload('s2', this)">
              <button class="btn btn-outline btn-sm" onclick="App.clearUpload('s2')" style="margin-top:4px;display:none" id="s2-clear">清除</button>
            </div>
            <div class="form-group">
              <label>视频描述</label>
              <textarea id="s2-prompt" rows="3" placeholder="描述视频内容和运镜方式，如：镜头缓慢推进，夕阳照耀着城市天际线，电影级画质"></textarea>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>时长 (秒)</label>
                <select id="s2-duration"><option value="3">3</option><option value="5" selected>5</option><option value="8">8</option><option value="10">10</option><option value="15">15</option></select>
              </div>
              <div class="form-group">
                <label>宽高比</label>
                <select id="s2-aspect"><option value="16:9">16:9</option><option value="9:16">9:16</option><option value="1:1">1:1</option><option value="4:3">4:3</option><option value="3:4">3:4</option></select>
              </div>
            </div>
            <div class="form-group">
              <label>负面提示</label>
              <input id="s2-neg" placeholder="不想出现的内容">
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>随机种子</label>
                <input id="s2-seed" type="number" value="0" min="0">
              </div>
              <div class="form-group" style="display:flex;align-items:flex-end;padding-bottom:4px">
                <label><input type="checkbox" id="s2-sound"> 生成音效</label>
              </div>
            </div>
            <button class="btn btn-primary btn-block" id="s2-submit" onclick="App.runScenario2()">🎬 生成视频</button>
          </div>
        </div>
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">生成结果</span></div>
            <div id="s2-result" class="result-box"><div class="empty-state" style="padding:20px"><p>上传分镜图并填写描述后开始生成</p></div></div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">历史记录</span><button class="history-toggle" onclick="App.toggleHistory('s2')">📋 显示</button></div>
            <div id="s2-history" class="history-panel" style="display:none"></div>
          </div>
        </div>
      </div>`;
    this.loadHistory('s2');
  },

  async runScenario2() {
    const btn = document.getElementById('s2-submit');
    const resultEl = document.getElementById('s2-result');
    const image = this.getUploadedImage('s2');
    if (!image) { this.toast('请上传参考图', 'error'); return; }

    btn.disabled = true; btn.innerHTML = '<div class="spinner spinner-sm"></div> 生成中...';
    resultEl.innerHTML = '<div class="loading-overlay"><div class="spinner"></div> 提交任务...</div>';

    try {
      const params = {
        model: this.getSelectedModel('s2'),
        prompt: document.getElementById('s2-prompt').value.trim() || 'generate video from reference image',
        task_type: 'image-to-video',
        image_url: image,
        duration: parseInt(document.getElementById('s2-duration').value),
        aspect_ratio: document.getElementById('s2-aspect').value,
      };
      const seed = parseInt(document.getElementById('s2-seed').value);
      if (seed > 0) params.seed = seed;
      const neg = document.getElementById('s2-neg').value.trim();
      if (neg) params.negative_prompt = neg;
      if (document.getElementById('s2-sound').checked) {
        const model = params.model;
        if (model.includes('kling') || model.includes('viduq3') || model.includes('seedance')) {
          if (!params.extra_params) params.extra_params = {};
          params.extra_params.sound = true;
        }
      }

      const resp = await API.submitTask(params);
      resultEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 任务已提交 (${resp.id.slice(0, 8)})...</div>`;

      const task = await API.pollTask(resp.id, (t) => {
        resultEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 视频生成中... ${t.progress || ''}</div>`;
      });

      if (task.status === 'completed') {
        const urls = task.media_urls || [];
        if (urls.length > 0) {
          resultEl.innerHTML = `<div style="margin-bottom:8px;color:var(--success)">✅ 视频生成完成</div>
            <div class="media-grid">${urls.map(u => `<div class="media-item"><video src="${u}" controls preload="metadata"></video></div>`).join('')}</div>`;
          this.toast('视频生成完成', 'success');
          this.saveHistory('s2', { model: params.model, prompt: params.prompt, urls, status: 'completed', type: 'i2v' });
        } else {
          resultEl.innerHTML = '<div style="color:var(--warning)">⚠️ 完成但未获取到视频 URL</div>';
        }
      } else if (task.status === 'failed') {
        resultEl.innerHTML = `<div style="color:var(--danger)">❌ 失败: ${task.error_message || '未知'}</div>`;
        this.toast('生成失败', 'error');
      }
    } catch (e) {
      resultEl.innerHTML = `<div style="color:var(--danger)">❌ 错误: ${e.message}</div>`;
      this.toast(e.message, 'error');
    }
    btn.disabled = false; btn.innerHTML = '🎬 生成视频';
  },

  // ==================== SCENARIO 3: Text-to-Video ====================
  async renderScenario3(container) {
    const models = this.getModelsByCapability('text-to-video');
    const displayModels = models.length ? models : [
      { name: 'kling-v3-omni', provider: 'kling' },
      { name: 'kling-v2.6', provider: 'kling' },
      { name: 'kling-video-o1', provider: 'kling' },
      { name: 'doubao-seedance-2-0-260128', provider: 'seedance' },
      { name: 'wan2.5-t2v-preview', provider: 'wan' },
      { name: 'ray-2', provider: 'luma' },
    ];

    container.innerHTML = `
      <div class="page-header"><h2>🎬 直接生成视频</h2><p>通过文字描述直接生成视频，支持多种最新视频生成模型</p></div>
      <div class="grid-2">
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">视频参数</span></div>
            <div class="form-group">
              <label>选择模型</label>
              <div class="model-selector" id="s3-models" style="max-height:120px;overflow-y:auto">
                ${displayModels.map((m, i) => `<div class="model-option ${i === 0 ? 'selected' : ''}" data-model="${m.name}" onclick="App.selectModelOption('s3', this)">${m.name}</div>`).join('')}
              </div>
            </div>
            <div class="form-group">
              <label>提示词 <span style="color:var(--danger)">*</span></label>
              <textarea id="s3-prompt" rows="3" placeholder="描述视频内容，如：电影级画面，一只雄鹰在雪山之巅翱翔，阳光洒在羽毛上，镜头围绕飞行"></textarea>
            </div>
            <div class="form-group">
              <label>参考图 (可选，支持图生视频的模型)</label>
              <div class="upload-area" id="s3-upload" onclick="App.triggerUpload('s3')">
                <div id="s3-placeholder">点击上传参考图片</div>
                <img id="s3-preview" class="upload-preview" style="display:none">
              </div>
              <input type="file" id="s3-file" accept="image/*" style="display:none" onchange="App.handleUpload('s3', this)">
              <button class="btn btn-outline btn-sm" onclick="App.clearUpload('s3')" style="margin-top:4px;display:none" id="s3-clear">清除</button>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>时长 (秒)</label>
                <select id="s3-duration"><option value="3">3</option><option value="5" selected>5</option><option value="8">8</option><option value="10">10</option><option value="15">15</option></select>
              </div>
              <div class="form-group">
                <label>宽高比</label>
                <select id="s3-aspect"><option value="16:9">16:9</option><option value="9:16">9:16</option><option value="1:1">1:1</option><option value="4:3">4:3</option><option value="21:9">21:9</option></select>
              </div>
            </div>
            <div class="form-group">
              <label>负面提示</label>
              <input id="s3-neg" placeholder="不想出现的内容">
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>随机种子</label>
                <input id="s3-seed" type="number" value="0" min="0">
              </div>
              <div class="form-group" style="display:flex;align-items:flex-end;padding-bottom:4px">
                <label><input type="checkbox" id="s3-sound"> 生成音效</label>
              </div>
            </div>
            <button class="btn btn-primary btn-block" id="s3-submit" onclick="App.runScenario3()">🚀 生成视频</button>
          </div>
        </div>
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">生成结果</span></div>
            <div id="s3-result" class="result-box"><div class="empty-state" style="padding:20px"><p>填写左侧参数后开始生成</p></div></div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">历史记录</span><button class="history-toggle" onclick="App.toggleHistory('s3')">📋 显示</button></div>
            <div id="s3-history" class="history-panel" style="display:none"></div>
          </div>
        </div>
      </div>`;
    this.loadHistory('s3');
  },

  async runScenario3() {
    const btn = document.getElementById('s3-submit');
    const resultEl = document.getElementById('s3-result');
    const prompt = document.getElementById('s3-prompt').value.trim();
    if (!prompt) { this.toast('请输入提示词', 'error'); return; }

    btn.disabled = true; btn.innerHTML = '<div class="spinner spinner-sm"></div> 生成中...';
    resultEl.innerHTML = '<div class="loading-overlay"><div class="spinner"></div> 提交任务...</div>';

    try {
      const params = {
        model: this.getSelectedModel('s3'),
        prompt,
        task_type: 'text-to-video',
        duration: parseInt(document.getElementById('s3-duration').value),
        aspect_ratio: document.getElementById('s3-aspect').value,
      };
      const img = this.getUploadedImage('s3');
      if (img) { params.image_url = img; params.task_type = 'image-to-video'; }
      const seed = parseInt(document.getElementById('s3-seed').value);
      if (seed > 0) params.seed = seed;
      const neg = document.getElementById('s3-neg').value.trim();
      if (neg) params.negative_prompt = neg;
      if (document.getElementById('s3-sound').checked) {
        if (!params.extra_params) params.extra_params = {};
        params.extra_params.sound = true;
      }

      const resp = await API.submitTask(params);
      resultEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 任务已提交 (${resp.id.slice(0, 8)})...</div>`;

      const task = await API.pollTask(resp.id, (t) => {
        resultEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 视频生成中... ${t.progress || ''}</div>`;
      });

      if (task.status === 'completed') {
        const urls = task.media_urls || [];
        if (urls.length > 0) {
          resultEl.innerHTML = `<div style="margin-bottom:8px;color:var(--success)">✅ 视频生成完成</div>
            <div class="media-grid">${urls.map(u => `<div class="media-item"><video src="${u}" controls preload="metadata"></video></div>`).join('')}</div>`;
          this.toast('视频生成完成', 'success');
          this.saveHistory('s3', { model: params.model, prompt, urls, status: 'completed', type: 't2v' });
        } else {
          resultEl.innerHTML = '<div style="color:var(--warning)">⚠️ 完成但未获取到视频 URL</div>';
        }
      } else if (task.status === 'failed') {
        resultEl.innerHTML = `<div style="color:var(--danger)">❌ 失败: ${task.error_message || '未知'}</div>`;
        this.toast('生成失败', 'error');
      }
    } catch (e) {
      resultEl.innerHTML = `<div style="color:var(--danger)">❌ 错误: ${e.message}</div>`;
      this.toast(e.message, 'error');
    }
    btn.disabled = false; btn.innerHTML = '🚀 生成视频';
  },

  // ==================== BATCH GENERATION ====================
  async renderBatch(container) {
    // Filter by model pool prefs
    let prefs = {};
    try { prefs = JSON.parse(localStorage.getItem('vg_model_prefs') || '{}'); } catch {}
    const allModels = (this.models.length ? this.models : []).filter(m => {
      const key = `${m.provider || 'unknown'}/${m.name}`;
      return prefs[key] !== false;
    });

    container.innerHTML = `
      <div class="page-header"><h2>📦 批量生成</h2><p>批量提交多个任务，系统自动调度分配模型和 API 进行生成</p></div>
      <div class="grid-2">
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">批量参数</span></div>
            <div class="form-group">
              <label>生成模式</label>
              <select id="batch-mode" onchange="App.toggleBatchMode()">
                <option value="multi-prompt">多提示词相同模型</option>
                <option value="multi-model">相同提示词多模型对比</option>
              </select>
            </div>
            <div class="form-group" id="batch-model-group">
              <label>选择模型</label>
              <select id="batch-model">
                <option value="">自动调度 (让网关选择最优模型)</option>
                ${allModels.map(m => `<option value="${m.name}">${m.name} (${m.provider})</option>`).join('')}
              </select>
            </div>
            <div class="form-group" id="batch-models-group" style="display:none">
              <label>选择多个模型对比</label>
              <div id="batch-model-checkboxes" style="max-height:150px;overflow-y:auto;border:1px solid var(--border);border-radius:var(--radius-sm);padding:8px">
                ${allModels.map(m => `<label style="display:block;padding:4px 0;font-size:13px">
                  <input type="checkbox" class="batch-model-cb" value="${m.name}"> ${m.name} <span style="color:var(--text-dim)">(${m.provider})</span>
                </label>`).join('')}
              </div>
            </div>
            <div class="form-group">
              <label>提示词 (每行一个)</label>
              <textarea id="batch-prompts" rows="5" placeholder="每行输入一个提示词&#10;如：&#10;一只猫在草地上打滚&#10;一只狗在海滩奔跑&#10;夕阳下的城市天际线"></textarea>
              <div class="hint">支持 .txt 文件导入</div>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label>任务类型</label>
                <select id="batch-task-type">
                  <option value="text-to-video">文生视频</option>
                  <option value="image-to-video">图生视频</option>
                  <option value="text-to-image">文生图</option>
                </select>
              </div>
              <div class="form-group">
                <label>宽高比</label>
                <select id="batch-aspect"><option value="16:9">16:9</option><option value="9:16">9:16</option><option value="1:1">1:1</option></select>
              </div>
            </div>
            <div class="form-group">
              <label>时长 (秒)</label>
              <select id="batch-duration"><option value="5" selected>5</option><option value="10">10</option></select>
            </div>
            <button class="btn btn-primary btn-block" id="batch-submit" onclick="App.runBatchTasks()">📦 批量提交</button>
          </div>
        </div>
        <div>
          <div class="card">
            <div class="card-header"><span class="card-title">批量进度</span></div>
            <div id="batch-progress"><div class="empty-state" style="padding:20px"><p>配置参数后点击提交</p></div></div>
          </div>
          <div class="card">
            <div class="card-header"><span class="card-title">批量结果</span></div>
            <div id="batch-result" class="result-box"><div class="empty-state" style="padding:20px"><p>等待生成完成</p></div></div>
          </div>
        </div>
      </div>`;
  },

  toggleBatchMode() {
    const mode = document.getElementById('batch-mode').value;
    document.getElementById('batch-model-group').style.display = mode === 'multi-prompt' ? 'block' : 'none';
    document.getElementById('batch-models-group').style.display = mode === 'multi-model' ? 'block' : 'none';
  },

  async runBatchTasks() {
    const btn = document.getElementById('batch-submit');
    const progressEl = document.getElementById('batch-progress');
    const resultEl = document.getElementById('batch-result');
    const mode = document.getElementById('batch-mode').value;
    const prompts = document.getElementById('batch-prompts').value.split('\n').map(s => s.trim()).filter(Boolean);

    if (prompts.length === 0) { this.toast('请输入至少一个提示词', 'error'); return; }
    if (prompts.length > 20) { this.toast('单次最多 20 个任务', 'error'); return; }

    btn.disabled = true; btn.innerHTML = '<div class="spinner spinner-sm"></div> 提交中...';
    progressEl.innerHTML = `<div class="loading-overlay"><div class="spinner"></div> 准备提交 ${prompts.length} 个任务...</div>`;
    resultEl.innerHTML = '';

    // Build task list
    let tasks = [];
    const taskType = document.getElementById('batch-task-type').value;
    const aspectRatio = document.getElementById('batch-aspect').value;
    const duration = parseInt(document.getElementById('batch-duration').value);

    if (mode === 'multi-prompt') {
      const model = document.getElementById('batch-model').value;
      for (const prompt of prompts) {
        tasks.push({ model: model || undefined, prompt, task_type: taskType, aspect_ratio: aspectRatio, duration });
      }
    } else {
      const checkedModels = [...document.querySelectorAll('.batch-model-cb:checked')].map(cb => cb.value);
      if (checkedModels.length === 0) { this.toast('请至少选择一个模型', 'error'); btn.disabled = false; btn.innerHTML = '📦 批量提交'; return; }
      for (const model of checkedModels) {
        for (const prompt of prompts) {
          tasks.push({ model, prompt, task_type: taskType, aspect_ratio: aspectRatio, duration });
        }
      }
    }

    // Display progress table
    const totalTasks = tasks.length;
    progressEl.innerHTML = `
      <div style="margin-bottom:12px">共 ${totalTasks} 个任务</div>
      <div id="batch-task-table" style="font-size:13px">
        ${tasks.map((t, i) => `<div class="task-item" id="batch-task-${i}">
          <div class="task-info">
            <div class="task-model">${t.model || '自动调度'}</div>
            <div class="task-meta">${t.prompt.slice(0, 30)}...</div>
          </div>
          <span id="batch-status-${i}" class="badge badge-primary">等待中</span>
        </div>`).join('')}
      </div>
      <div style="margin-top:8px;text-align:center;color:var(--text-dim)" id="batch-summary">0/${totalTasks} 完成</div>
    `;

    // Submit tasks
    let completedCount = 0;
    let failedCount = 0;
    const allResults = [];

    const submitOne = async (task, index) => {
      const statusEl = document.getElementById(`batch-status-${index}`);
      try {
        statusEl.className = 'badge badge-warning'; statusEl.textContent = '提交中...';
        const resp = await API.submitTask(task);
        statusEl.textContent = '进行中...';

        const finalTask = await API.pollTask(resp.id, (t) => {
          statusEl.textContent = t.progress ? `${t.progress}%` : '进行中...';
        });

        if (finalTask.status === 'completed') {
          statusEl.className = 'badge badge-success'; statusEl.textContent = '✅ 完成';
          allResults.push({ index, task, result: finalTask, success: true });
          completedCount++;
        } else {
          statusEl.className = 'badge badge-danger'; statusEl.textContent = '❌ 失败';
          allResults.push({ index, task, result: finalTask, success: false });
          failedCount++;
        }
      } catch (e) {
        statusEl.className = 'badge badge-danger'; statusEl.textContent = '⚠️ 错误';
        allResults.push({ index, task, result: { error_message: e.message }, success: false });
        failedCount++;
      }
      document.getElementById('batch-summary').textContent = `${completedCount}/${totalTasks} 完成 (${failedCount} 失败)`;
    };

    // Submit concurrently (max 5 at a time)
    const concurrency = 5;
    const queue = tasks.map((t, i) => () => submitOne(t, i));
    for (let i = 0; i < queue.length; i += concurrency) {
      const batch = queue.slice(i, i + concurrency).map(fn => fn());
      await Promise.allSettled(batch);
    }

    btn.disabled = false; btn.innerHTML = '📦 批量提交';

    // Show results
    const successResults = allResults.filter(r => r.success);
    const mediaUrls = successResults.flatMap(r => (r.result.media_urls || []));

    if (mediaUrls.length > 0) {
      const isVideo = tasks[0]?.task_type?.includes('video');
      resultEl.innerHTML = `<div style="margin-bottom:8px;color:var(--success)">✅ 批量完成: ${completedCount} 成功, ${failedCount} 失败</div>
        <div style="margin-bottom:8px;font-size:13px;color:var(--text-dim)">共 ${mediaUrls.length} 个媒体文件</div>
        <div class="media-grid">${mediaUrls.map(u => `<div class="media-item">${isVideo ? `<video src="${u}" controls preload="metadata"></video>` : `<a href="${u}" target="_blank"><img src="${u}" alt="生成"></a>`}</div>`).join('')}</div>`;
      this.toast(`批量完成: ${completedCount} 成功`, 'success');
    } else {
      resultEl.innerHTML = `<div style="color:var(--warning)">⚠️ 批量完成: ${completedCount} 成功, ${failedCount} 失败 (无媒体文件)</div>`;
    }

    // Save batch history
    const history = JSON.parse(localStorage.getItem('vg_batch_history') || '[]');
    history.unshift({ time: new Date().toISOString(), total: totalTasks, completed: completedCount, failed: failedCount, mode });
    if (history.length > 20) history.pop();
    localStorage.setItem('vg_batch_history', JSON.stringify(history));
  },
  selectModelOption(scenario, el) {
    document.querySelectorAll(`#s${scenario}-models .model-option`).forEach(o => o.classList.remove('selected'));
    el.classList.add('selected');
  },

  getSelectedModel(scenario) {
    const sel = document.querySelector(`#s${scenario}-models .model-option.selected`);
    return sel ? sel.dataset.model : '';
  },

  triggerUpload(scenario) { document.getElementById(`${scenario}-file`).click(); },

  handleUpload(scenario, input) {
    const file = input.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (e) => {
      const preview = document.getElementById(`${scenario}-preview`);
      const placeholder = document.getElementById(`${scenario}-placeholder`);
      if (preview) { preview.src = e.target.result; preview.style.display = 'block'; }
      if (placeholder) placeholder.style.display = 'none';
      document.getElementById(`${scenario}-upload`).classList.add('has-image');
      const clear = document.getElementById(`${scenario}-clear`);
      if (clear) clear.style.display = 'inline-flex';
    };
    reader.readAsDataURL(file);
  },

  clearUpload(scenario) {
    const file = document.getElementById(`${scenario}-file`);
    if (file) file.value = '';
    const preview = document.getElementById(`${scenario}-preview`);
    if (preview) { preview.src = ''; preview.style.display = 'none'; }
    const placeholder = document.getElementById(`${scenario}-placeholder`);
    if (placeholder) placeholder.style.display = 'block';
    document.getElementById(`${scenario}-upload`).classList.remove('has-image');
    const clear = document.getElementById(`${scenario}-clear`);
    if (clear) clear.style.display = 'none';
  },

  getUploadedImage(scenario) {
    const preview = document.getElementById(`${scenario}-preview`);
    return preview && preview.src && preview.src.startsWith('data:') ? preview.src : null;
  },

  // ==================== HISTORY ====================
  getHistoryKey(scenario) { return `vg_history_${scenario}`; },

  saveHistory(scenario, entry) {
    const key = this.getHistoryKey(scenario);
    const history = JSON.parse(localStorage.getItem(key) || '[]');
    entry.time = new Date().toISOString();
    history.unshift(entry);
    if (history.length > 50) history.pop();
    localStorage.setItem(key, JSON.stringify(history));
  },

  loadHistory(scenario) {
    const el = document.getElementById(`${scenario}-history`);
    if (!el) return;
    const history = JSON.parse(localStorage.getItem(this.getHistoryKey(scenario)) || '[]');
    if (history.length === 0) {
      el.innerHTML = '<div class="empty-state" style="padding:16px"><p>暂无历史记录</p></div>'; return;
    }
    el.innerHTML = history.slice(0, 15).map((h, i) => `<div class="task-item" style="cursor:pointer" onclick="App.loadHistoryEntry('${scenario}', ${i})">
      <div class="task-info">
        <div class="task-model">${h.model}</div>
        <div class="task-meta">${this.formatDate(h.time)} · ${(h.prompt || '').slice(0, 30)}${(h.prompt || '').length > 30 ? '...' : ''}</div>
      </div>
      <span class="badge badge-${h.status === 'completed' ? 'success' : 'danger'}">${h.status}</span>
    </div>`).join('');
  },

  loadHistoryEntry(scenario, index) {
    const history = JSON.parse(localStorage.getItem(this.getHistoryKey(scenario)) || '[]');
    const entry = history[index];
    if (!entry || !entry.urls || entry.urls.length === 0) return;
    const resultEl = document.getElementById(`${scenario}-result`);
    if (!resultEl) return;
    const isVideo = entry.type === 'i2v' || entry.type === 't2v';
    resultEl.innerHTML = `<div style="margin-bottom:8px;color:var(--text-dim)">📋 历史记录: ${entry.model} · ${this.formatDate(entry.time)}</div>
      <div class="media-grid">${entry.urls.map(u => isVideo
        ? `<div class="media-item"><video src="${u}" controls preload="metadata"></video></div>`
        : `<div class="media-item"><a href="${u}" target="_blank"><img src="${u}" alt="生成图片"></a></div>`
      ).join('')}</div>`;
    this.toast('已加载历史记录', 'info');
  },

  toggleHistory(scenario) {
    const el = document.getElementById(`${scenario}-history`);
    if (el) {
      const show = el.style.display === 'none';
      el.style.display = show ? 'block' : 'none';
      if (show) this.loadHistory(scenario);
    }
  },
};

document.addEventListener('DOMContentLoaded', () => App.init());
