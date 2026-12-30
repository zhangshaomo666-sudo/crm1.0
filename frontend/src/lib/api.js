const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

export class ApiError extends Error {
  constructor(message, status, details = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

function errorMessage(payload, status, path) {
  if (status === 401) return '账号无效或已停用，请选择可用账号'
  if (status === 403 && path === '/api/users') return '账号信息加载失败，请联系管理员'
  const detail = payload?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((entry) => {
      const field = Array.isArray(entry.loc) ? entry.loc.filter((key) => key !== 'body' && key !== 'query').join('.') : ''
      return field ? `${field}：${entry.msg}` : entry.msg
    }).join('；')
  }
  return {
    403: '无此操作权限',
    404: '未找到客户',
    422: '请检查填写内容',
  }[status] || `请求失败（${status}）`
}

function queryString(filters = {}) {
  const parameters = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (Array.isArray(value)) {
      value.forEach(item => parameters.append(key, item))
    } else if (value !== undefined && value !== null && value !== '') {
      parameters.set(key, String(value))
    }
  })
  const query = parameters.toString()
  return query ? `?${query}` : ''
}

export function createApi(getUserId) {
  async function fetchResponse(path, { method = 'GET', body, signal, accept = 'application/json' } = {}) {
    const headers = { Accept: accept, 'X-Client-Source': 'web' }
    const userId = typeof getUserId === 'function' ? getUserId() : getUserId
    if (userId) headers['X-User-Id'] = userId
    if (body !== undefined) headers['Content-Type'] = 'application/json'

    let response
    try {
      response = await fetch(`${BASE_URL}${path}`, {
        method,
        headers,
        signal,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      })
    } catch (error) {
      if (error.name === 'AbortError') throw error
      throw new ApiError('暂时无法连接服务，请稍后重试', 0)
    }

    if (response.ok) return response
    const raw = await response.text()
    let payload = null
    try {
      payload = raw ? JSON.parse(raw) : null
    } catch {
      throw new ApiError('服务响应异常，请稍后重试', response.status)
    }
    throw new ApiError(errorMessage(payload, response.status, path), response.status, payload)
  }

  async function request(path, options = {}) {
    const response = await fetchResponse(path, options)
    if (response.status === 204) return null
    try { return await response.json() }
    catch { throw new ApiError('服务响应异常，请稍后重试', response.status) }
  }

  async function download(path, signal) {
    const response = await fetchResponse(path, { signal, accept: 'text/csv' })
    const disposition = response.headers.get('content-disposition') || ''
    const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)
    const plain = disposition.match(/filename="?([^";]+)"?/i)
    let filename = 'crm-export.csv'
    try { filename = encoded ? decodeURIComponent(encoded[1]) : plain?.[1] || filename } catch { /* Safe fallback. */ }
    return { blob: await response.blob(), filename }
  }

  return {
    request,
    users: (signal) => request('/api/users', { signal }),
    departments: (signal) => request('/api/departments', { signal }),
    me: (signal) => request('/api/me', { signal }),
    config: (signal) => request('/api/meta/config', { signal }),
    filterOptions: (signal) => request('/api/customers/filter-options', { signal }),
    adminDicts: (signal) => request('/api/admin/dicts', { signal }),
    toggleDictStatus: (dictType, code, enabled, signal) => request(
      `/api/admin/dicts/${encodeURIComponent(dictType)}/${encodeURIComponent(code)}/status`,
      { method: 'PATCH', body: { enabled }, signal },
    ),
    migrateDictItem: (payload, signal) => request('/api/admin/dicts/migrate', {
      method: 'POST', body: payload, signal,
    }),
    auditLogs: (filters = {}, signal) => request(`/api/audit-logs${queryString(filters)}`, { signal }),
    checkDuplicate: (filters = {}, signal) => request(`/api/customers/check-duplicate${queryString(filters)}`, { signal }),
    exportCustomers: (filters = {}, signal) => {
      const { limit, offset, ...criteria } = filters
      return download(`/api/customers/export${queryString(criteria)}`, signal)
    },
    exportAuditLogs: (filters = {}, signal) => {
      const { limit, offset, ...criteria } = filters
      return download(`/api/audit-logs/export${queryString(criteria)}`, signal)
    },
    customers: (filters = {}, signal) => request(`/api/customers${queryString(filters)}`, { signal }),
    summary: (filters = {}, signal) => {
      const { limit, offset, ...criteria } = filters
      return request(`/api/dashboard/summary${queryString(criteria)}`, { signal })
    },
    growth: (filters = {}, signal) => request(`/api/dashboard/growth-trends${queryString(filters)}`, { signal }),
    detail: (id, signal) => request(`/api/customers/${encodeURIComponent(id)}`, { signal }),
    createCustomer: (payload, signal) => request('/api/customers', { method: 'POST', body: payload, signal }),
    updateCustomer: (id, payload, signal) => request(`/api/customers/${encodeURIComponent(id)}`, {
      method: 'PATCH', body: payload, signal,
    }),
    assignCustomer: (id, payload, signal) => request(`/api/customers/${encodeURIComponent(id)}/assignment`, {
      method: 'PATCH', body: payload, signal,
    }),
    addFollowup: (id, payload, signal) => request(`/api/customers/${encodeURIComponent(id)}/followups`, {
      method: 'POST', body: payload, signal,
    }),
  }
}

export function saveDownload({ blob, filename }) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
