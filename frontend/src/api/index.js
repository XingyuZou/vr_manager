const BASE = '/api'

async function request(url, options = {}) {
  const res = await fetch(BASE + url, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.error || `HTTP ${res.status}`)
  }
  return res.json()
}

export const api = {
  // Folders
  getFolders: () => request('/folders'),
  getFolder: (id) => request(`/folders/${id}`),
  deleteFolder: (id) => request(`/folders/${id}`, { method: 'DELETE' }),
  scanFolder: (id) => request(`/folders/${id}/scan`, { method: 'POST' }),
  scanFolderByName: (name) => request('/folders/scan', { method: 'POST', body: JSON.stringify({ name }) }),
  scanAll: () => request('/folders/scan-all', { method: 'POST' }),
  setCover: (id, coverImage) => request(`/folders/${id}/cover`, {
    method: 'PUT',
    body: JSON.stringify({ cover_image: coverImage }),
  }),
  clearPreviews: (id) => request(`/folders/${id}/clear-previews`, { method: 'POST' }),
  clearActors: (id) => request(`/folders/${id}/clear-actors`, { method: 'POST' }),

  // Videos
  getVideo: (id) => request(`/videos/${id}`),
  deleteVideo: (id) => request(`/videos/${id}`, { method: 'DELETE' }),

  // Previews
  getPreviewUrl: (id) => `${BASE}/previews/${id}/image`,
  getHemisphereUrl: (id) => `${BASE}/previews/${id}/hemisphere`,
  reRenderPreview: (id, params) => request(`/previews/${id}/re-render`, {
    method: 'POST',
    body: JSON.stringify(params),
  }),
  getCoverUrl: (coverImage) => {
    if (!coverImage) return ''
    // cover_image 是 preview ID 数字，直接构造 URL
    return `${BASE}/previews/${coverImage}/image`
  },

  // Scan status
  getScanStatus: () => request('/scan/status'),
  cancelScan: () => request('/scan/cancel', { method: 'POST' }),

  // Disk usage
  getDiskUsage: () => request('/disk-usage'),

  // Config
  getConfig: () => request('/config'),
  updateConfig: (data) => request('/config', { method: 'PUT', body: JSON.stringify(data) }),

  // Actors
  getActors: () => request('/actors'),
  getActorFolders: (id) => request(`/actors/${id}/folders`),
  getActorAvatarUrl: (id) => `${BASE}/actors/${id}/avatar`,
  updateActor: (id, data) => request(`/actors/${id}`, {
    method: 'PUT',
    body: JSON.stringify(data),
  }),
}
