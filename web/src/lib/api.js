async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : `HTTP ${response.status}: ${JSON.stringify(data?.detail || '')}`)
  return data
}

function write(path, method, data) {
  return request(path, { method, body: JSON.stringify(data) })
}

export const api = {
  graph: (limit = 100) => request(`/osint/graph?limit=${limit}`),
  article: (url) => request(`/article?url=${encodeURIComponent(url)}`),
  nodeData: (id) => request(`/osint/node-data?nodeId=${encodeURIComponent(id)}`),
  templates: () => request('/osint/templates'),
  saveTemplate: (data) => write('/osint/templates', 'POST', data),
  updateTemplate: (id, data) => write(`/osint/templates/${encodeURIComponent(id)}`, 'PUT', data),
  deleteTemplate: (id) => request(`/osint/templates/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  createNode: (data) => write('/osint/nodes', 'POST', data),
  updateNode: (id, data) => write(`/osint/nodes/${encodeURIComponent(id)}`, 'PUT', data),
  deleteNode: (id) => request(`/osint/nodes/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  updateProjection: (id, paths) => write(`/osint/nodes/${encodeURIComponent(id)}/projection`, 'PUT', { paths }),
  savePositions: (positions) => write('/osint/positions', 'POST', positions),
  createQuestion: (data) => write('/osint/questions', 'POST', data),
  createBatch: (data) => write('/osint/questions/batch', 'POST', data),
  updateQuestion: (id, data) => write(`/osint/questions/${id}`, 'PUT', data),
  saveDecision: (id, data) => write(`/osint/questions/${id}/decision`, 'POST', data),
  review: (id, accepted) => write(`/osint/questions/${id}/review`, 'POST', { accepted }),
  deleteQuestion: (id) => request(`/osint/questions/${id}`, { method: 'DELETE' }),
}

export const ruleApi = {
  banks: () => request('/osint/rule-sets'),
  createBank: (data) => write('/osint/rule-sets', 'POST', data),
  editBank: (id, data) => write(`/osint/rule-sets/${encodeURIComponent(id)}`, 'PUT', data),
  deleteBank: (id) => request(`/osint/rule-sets/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  setAutomatic: (id, enabled) => write(`/osint/rule-sets/${encodeURIComponent(id)}/automatic`, 'PATCH', { enabled }),
  attach: (nodeId, bankId, data) => write(`/osint/nodes/${encodeURIComponent(nodeId)}/rule-sets/${encodeURIComponent(bankId)}`, 'PUT', data),
  detach: (nodeId, bankId) => request(`/osint/nodes/${encodeURIComponent(nodeId)}/rule-sets/${encodeURIComponent(bankId)}`, { method: 'DELETE' }),
  createRelation: (data) => write('/osint/relations', 'POST', data),
  createBatch: (data) => write('/osint/relations/batch', 'POST', data),
  editRelation: (id, data) => write(`/osint/relations/${encodeURIComponent(id)}`, 'PUT', data),
  rebindRelation: (id, data) => write(`/osint/relations/${encodeURIComponent(id)}/nodes`, 'PUT', data),
  saveResult: (id, data) => write(`/osint/relations/${encodeURIComponent(id)}/decision`, 'POST', data),
}


export const flowApi = {
  createPreset: (name) => write(`/osint/flows/presets/${encodeURIComponent(name)}`, 'POST', {}),
  routes: () => request('/osint/flows'),
  saveRun: (data) => write('/osint/flows/runs', 'POST', data),
}
