// 本地开发默认走 Vite 代理；部署时可用 VITE_API_BASE 指定后端地址。
const API_BASE = (import.meta.env?.VITE_API_BASE ?? '/api').replace(/\/+$/, '');

async function request(path, options = {}) {
  const isForm = options.body instanceof FormData;
  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: isForm ? options.headers : { 'Content-Type': 'application/json', ...options.headers },
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
  return data;
}

export const api = {
  health: () => request('/healthz'),
  stats: () => request('/stats'),
  query: (question, top_k = 3) =>
    request('/query', { method: 'POST', body: JSON.stringify({ question, top_k }) }),
  retrieve: (q, top_k = 5) =>
    request(`/retrieve?q=${encodeURIComponent(q)}&top_k=${top_k}`),
  documents: (limit = 100, offset = 0) =>
    request(`/documents?limit=${limit}&offset=${offset}`),
  deleteDocument: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  ingestFile: (file, asyncMode = false) => {
    const form = new FormData();
    form.append('file', file);
    return request(asyncMode ? '/imports' : '/ingest/file', { method: 'POST', body: form });
  },
  importStatus: (taskId) => request(`/imports/${taskId}`),
};
