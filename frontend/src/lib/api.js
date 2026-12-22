const BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

export class ApiError extends Error {
  constructor(message, status, details = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

function errorMessage(payload, status) {
  const detail = payload?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((entry) => {
      const field = Array.isArray(entry.loc) ? entry.loc.filter((key) => key !== 'body' && key !== 'query').join('.') : ''
      return field ? `${field}：${entry.msg}` : entry.msg
    }).join('；')
  }
  return {
    401: '身份无效或已停用，请重新选择演示账号',
    403: '当前身份没有此操作权限',
    404: '未找到可见客户',
    422: '请检查填写内容',
  }[status] || `请求失败（${status}）`
}

function queryString(filters = {}) {
  const parameters = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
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
      throw new ApiError('无法连接后端，请检查服务是否已启动', 0)
    }

    if (response.ok) return response
    const raw = await response.text()
    let payload = null
    try {
      payload = raw ? JSON.parse(raw) : null
    } catch {
      throw new ApiError('后端响应格式异常，请检查接口代理配置', response.status)
    }
    throw new ApiError(errorMessage(payload, response.status), response.status, payload)
  }

  async function request(path, options = {}) {
    const response = await fetchResponse(path, options)
    if (response.status === 204) return null
    try { return await response.json() }
    catch { throw new ApiError('后端响应格式异常，请检查接口代理配置', response.status) }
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
