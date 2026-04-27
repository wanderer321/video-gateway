// API Client for Video Gateway
const API = {
  async request(method, path, body) {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    if (body) opts.body = JSON.stringify(body);
    const resp = await fetch(path, opts);
    const data = await resp.json();
    if (!resp.ok && !data.status) throw new Error(data.detail || data.message || 'Request failed');
    return data;
  },

  // Health
  health() { return this.request('GET', '/health'); },

  // Models
  getModels() { return this.request('GET', '/v1/models'); },

  // Tasks
  submitTask(params) { return this.request('POST', '/v1/generate', params); },
  getTask(id) { return this.request('GET', `/v1/tasks/${id}`); },
  listTasks(params = '') { return this.request('GET', `/v1/tasks?${params}`); },
  cancelTask(id) { return this.request('DELETE', `/v1/tasks/${id}`); },

  // Settings
  getSettings() { return this.request('GET', '/api/settings'); },
  getProviders() { return this.request('GET', '/api/settings/providers'); },
  updateProvider(name, config) { return this.request('PUT', `/api/settings/providers/${name}`, config); },
  deleteProvider(name) { return this.request('DELETE', `/api/settings/providers/${name}`); },
  testConnection(params) { return this.request('POST', '/api/settings/test', params); },

  // Account health
  getAccountHealth() { return this.request('GET', '/v1/accounts/health'); },

  // Poll helper
  async pollTask(taskId, onUpdate, interval = 3000, maxTime = 300000) {
    const start = Date.now();
    return new Promise((resolve, reject) => {
      const poll = async () => {
        try {
          const task = await this.getTask(taskId);
          if (onUpdate) onUpdate(task);
          if (task.status === 'completed') return resolve(task);
          if (task.status === 'failed') return resolve(task);
          if (task.status === 'cancelled') return resolve(task);
          if (Date.now() - start > maxTime) return resolve(task);
          setTimeout(poll, interval);
        } catch (e) {
          reject(e);
        }
      };
      poll();
    });
  }
};
