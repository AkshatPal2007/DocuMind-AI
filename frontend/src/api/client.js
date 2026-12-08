import { supabase } from '../lib/supabase';

const API_BASE = (import.meta.env.VITE_API_BASE || '/api').replace(/\/$/, '');

async function request(path, options = {}, authenticated = true) {
  const headers = { ...options.headers };
  if (authenticated) {
    const { data: { session } } = await supabase.auth.getSession();
    if (session) headers.Authorization = `Bearer ${session.access_token}`;
  }

  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  } catch {
    throw new Error('The API could not be reached. The demo may be waking up. Try again shortly.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const detail = data?.detail;
    throw new Error(
      typeof detail === 'string' ? detail :
        Array.isArray(detail) ? detail[0]?.msg :
          'The API did not return a response. Try again shortly.',
    );
  }
  return data;
}

export const api = {
  uploadFile(file, semantic = false) {
    const body = new FormData();
    body.append('file', file);
    return request(semantic ? '/upload?semantic=true' : '/upload', { method: 'POST', body });
  },

  agentChat(question, k = 6, model = null, fileName = null, temperature = null, deep = false) {
    return request('/agent-chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, deep, k, model, file_name: fileName, temperature }),
    });
  },

  async getModels() {
    return (await request('/models', {}, false)).models;
  },

  async getFiles() {
    return (await request('/files')).files;
  },

  deleteFile(fileName) {
    return request(`/files/${encodeURIComponent(fileName)}`, { method: 'DELETE' });
  },
};
