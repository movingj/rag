// API 基址：
// - 本地开发：默认 /api，由 vite.config.js 的 proxy 转发到 127.0.0.1:8000
// - 前后端分开部署：构建时注入 VITE_API_BASE=https://<后端域名>/api
const API_BASE = (import.meta.env?.VITE_API_BASE ?? '/api').replace(/\/+$/, '');

async function request(path, options = {}) {
  const resp = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detail = data.detail;
    throw new Error(typeof detail === 'string' ? detail : `HTTP ${resp.status}`);
  }
  return data;
}

export const api = {
  health: () => request('/healthz'),
  stats: () => request('/stats'),
  ingest: (texts, options = {}) =>
    request('/ingest', { method: 'POST', body: JSON.stringify({ texts, ...options }) }),
  documents: (limit = 100, offset = 0) => request(`/documents?limit=${limit}&offset=${offset}`),
  deleteDocument: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  query: (question, topK = 3) =>
    request('/query', { method: 'POST', body: JSON.stringify({ question, top_k: topK }) }),
  retrieve: (q, topK = 3) => request(`/retrieve?q=${encodeURIComponent(q)}&top_k=${topK}`),
  getConfig: () => request('/config'),
  saveConfig: (cfg) => request('/config', { method: 'PUT', body: JSON.stringify(cfg) }),
  testConfig: (payload) => request('/config/test', { method: 'POST', body: JSON.stringify(payload) }),
};

export async function listImports() {
  const resp = await fetch(`${API_BASE}/imports`);
  return (await resp.json()).tasks;
}

export async function cancelImport(id) {
  const resp = await fetch(`${API_BASE}/imports/${id}/cancel`, { method: 'POST' });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${resp.status}`);
  }
  return data;
}

/**
 * 分片上传：把文件切成 512KB 分片依次上传，最后合并创建导入任务。
 * @param {File} file 待上传文件
 * @param {object} options { chunk, chunk_size, chunk_overlap }
 * @param {function} onProgress (percent: 0-100) 上传进度回调
 */
export async function uploadChunked(file, options = {}, onProgress = null) {
  const CHUNK_SIZE = 512 * 1024; // 512KB 分片
  const total = Math.max(1, Math.ceil(file.size / CHUNK_SIZE));
  const taskId = `up_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;

  const opts = {
    chunk: options.chunk ?? true,
    chunk_size: options.chunk_size ?? 500,
    chunk_overlap: options.chunk_overlap ?? 50,
  };

  for (let i = 0; i < total; i++) {
    const blob = file.slice(i * CHUNK_SIZE, (i + 1) * CHUNK_SIZE);
    const form = new FormData();
    form.append('file', blob, `${file.name}.part${i}`);
    form.append('task_id', taskId);
    form.append('chunk_index', String(i));
    form.append('total_chunks', String(total));
    form.append('filename', file.name);

    const resp = await fetch(`${API_BASE}/imports/upload-chunk`, { method: 'POST', body: form });
    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      throw new Error(typeof data.detail === 'string' ? data.detail : `分片 ${i + 1}/${total} 上传失败`);
    }
    if (onProgress) onProgress(Math.round(((i + 1) / total) * 100));
  }

  // 全部分片就绪 → 合并创建导入任务
  const form = new FormData();
  form.append('chunk', opts.chunk ? 'true' : 'false');
  form.append('chunk_size', String(opts.chunk_size));
  form.append('chunk_overlap', String(opts.chunk_overlap));
  const resp = await fetch(`${API_BASE}/imports/${taskId}/complete`, { method: 'POST', body: form });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : `导入任务创建失败（HTTP ${resp.status}）`);
  }
  return data;
}
