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
  getFolders: (dir) => request('/folders' + (dir ? `?dir=${encodeURIComponent(dir)}` : '')),
  getFolder: (id) => request(`/folders/${id}`),
  deleteFolder: (id) => request(`/folders/${id}`, { method: 'DELETE' }),
  scanFolder: (id) => request(`/folders/${id}/scan`, { method: 'POST' }),
  scanFolderByName: (name) => request('/folders/scan', { method: 'POST', body: JSON.stringify({ name }) }),
  scanFolderByPath: (path) => request('/folders/scan', { method: 'POST', body: JSON.stringify({ path }) }),
  scanAll: () => request('/folders/scan-all', { method: 'POST' }),
  setCover: (id, coverImage) => request(`/folders/${id}/cover`, {
    method: 'PUT',
    body: JSON.stringify({ cover_image: coverImage }),
  }),
  // 目录封面（分类/演员目录 kind=dir 手动配的封面）
  getDirCover: (path) => request('/dir-cover' + (path ? `?path=${encodeURIComponent(path)}` : '')),
  setDirCover: (path, coverPreviewId) => request('/dir-cover', {
    method: 'PUT',
    body: JSON.stringify({ path, cover_preview_id: coverPreviewId }),
  }),
  deleteDirCover: (path) => request('/dir-cover' + (path ? `?path=${encodeURIComponent(path)}` : ''), { method: 'DELETE' }),
  getDirCoverUrl: (coverPreviewId) => coverPreviewId ? `${BASE}/previews/${coverPreviewId}/thumbnail` : '',
  clearPreviews: (id) => request(`/folders/${id}/clear-previews`, { method: 'POST' }),
  setVideoType: (id, type) => request(`/folders/${id}/video-type`, {
    method: 'PUT',
    body: JSON.stringify({ video_type: type }),
  }),
  moveFolder: (id, target) => request(`/folders/${id}/move`, {
    method: 'POST',
    body: JSON.stringify({ target }),
  }),
  moveFoldersBatch: (ids, target) => request('/folders/move-batch', {
    method: 'POST',
    body: JSON.stringify({ folder_ids: ids, target }),
  }),
  fetchMetadata: (id) => request(`/folders/${id}/fetch-metadata`, { method: 'POST' }),
  fetchAllMetadata: () => request('/folders/fetch-all-metadata', { method: 'POST' }),
  getMetadataUrl: (localPath) => {
    if (!localPath) return ''
    const rel = localPath.replace(/\\/g, '/')
    const idx = rel.indexOf('metadata/')
    return idx >= 0 ? '/' + rel.slice(idx) : ''
  },

  // Videos
  getVideo: (id) => request(`/videos/${id}`),
  deleteVideo: (id) => request(`/videos/${id}`, { method: 'DELETE' }),

  // Previews
  getPreviewUrl: (id) => `${BASE}/previews/${id}/image`,   // 原图（详情/大图/预览编辑）
  getThumbnailUrl: (id) => `${BASE}/previews/${id}/thumbnail`, // 缩略图（列表/封面）
  getHemisphereUrl: (id) => `${BASE}/previews/${id}/hemisphere`,
  reRenderPreview: (id, params) => request(`/previews/${id}/re-render`, {
    method: 'POST',
    body: JSON.stringify(params),
  }),
  getCoverUrl: (coverImage) => {
    if (!coverImage) return ''
    // cover_image 是 preview ID 数字，列表/封面用缩略图（小图，快）
    return `${BASE}/previews/${coverImage}/thumbnail`
  },

  // Scan status
  getScanStatus: () => request('/scan/status'),
  cancelScan: () => request('/scan/cancel', { method: 'POST' }),

  // Disk usage
  getDiskUsage: () => request('/disk-usage'),

  // Config
  getConfig: () => request('/config'),
  updateConfig: (data) => request('/config', { method: 'PUT', body: JSON.stringify(data) }),

}
