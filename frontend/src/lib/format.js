export const FOLLOWUP_METHODS = ['线上会议', '拜访', '来访', '微信', '电话', '邮件']
export const FOLLOWUP_RESULTS = ['有意向', '实质性洽谈', '需再跟进', '暂无意向', '成交', '搁置', '流失']

export const ROLE_LABELS = {
  company_leader: '总负责人',
  ai_expert: 'AI专家',
  ai_generalist: 'AI综合专家',
}

const dateTimeFormatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

function parseDateTime(value) {
  if (!value) return null
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value
  let source = String(value)
  // SQLite returns UTC timestamps without a timezone suffix.
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(source) && !/(Z|[+-]\d{2}:?\d{2})$/i.test(source)) source += 'Z'
  const parsed = new Date(source)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

export function formatDateTime(value) {
  const date = parseDateTime(value)
  if (!date) return '--'
  const parts = Object.fromEntries(dateTimeFormatter.formatToParts(date).map(({ type, value }) => [type, value]))
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`
}

export function formatDate(value) {
  if (!value) return '--'
  const source = String(value)
  return /^\d{4}-\d{2}-\d{2}/.test(source) ? source.slice(0, 10) : '--'
}

export function formatAmount(value) {
  if (value === undefined || value === null || value === '') return '--'
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '--'
  return amount.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export function displayName(name, role) {
  if (role === 'ai_generalist') return ROLE_LABELS.ai_generalist
  return typeof name === 'string' ? name.replace(/[（(]\s*演示\s*[）)]\s*$/u, '').trim() : ''
}

export function identityLabel(user) {
  const name = displayName(user.name)
  const title = user.job_title?.trim() || ROLE_LABELS[user.role]
  return !title || title === name || name === ROLE_LABELS[user.role] ? title || name : `${title} · ${name}`
}

const roleOrder = { company_leader: 0, ai_generalist: 1, ai_expert: 2 }
const personOrder = { ceo: 0, guo: 1, sales_a: 0, sales_b: 1, sales_c: 2, sales_d: 3 }

export function sortPeople(users, roles = []) {
  const templateOrder = Object.fromEntries(roles.map((role, index) => [role.code, index]))
  return [...users].sort((a, b) =>
    (templateOrder[a.role] ?? roleOrder[a.role] ?? 100) - (templateOrder[b.role] ?? roleOrder[b.role] ?? 100)
    || (personOrder[a.user_id] ?? 4) - (personOrder[b.user_id] ?? 4)
    || a.user_id.localeCompare(b.user_id))
}

export function userName(users, id) {
  const user = Array.isArray(users) ? users.find((item) => item.user_id === id) : null
  if (user?.name === ROLE_LABELS.ai_generalist && user.job_title) return user.job_title
  return displayName(user?.name, user?.role) || id || '--'
}

export function roleLabel(role) {
  return ROLE_LABELS[role] || role || '--'
}

export function hasAmount(record) {
  return Boolean(record && Object.prototype.hasOwnProperty.call(record, 'estimated_amount'))
}
