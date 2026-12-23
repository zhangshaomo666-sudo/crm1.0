export const TYPES = ['代理', '项目', 'C端']
export const STAGES = ['初次接触', '需求沟通', '方案报价', '谈判跟进', '合作细节', '成交', '搁置', '流失']
export const PRIORITIES = ['高', '中', '低']
export const CHANNELS = ['电话', '微信', '邮件', '拜访', '线上会议', '展会', '推荐', '官方', '资源', '其他']
export const FOLLOWUP_METHODS = ['线上会议', '拜访', '来访', '微信', '电话', '邮件']
export const FOLLOWUP_RESULTS = ['有意向', '实质性洽谈', '需再跟进', '暂无意向', '成交', '搁置', '流失']

export const ROLE_LABELS = {
  decision_maker: '决策层',
  company_leader: '公司负责人',
  department_manager: '部门负责人',
  salesperson: '一线业务员',
  presales_support: '售前支持',
  marketing: '市场运营',
  system_admin: '系统管理员',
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

export function displayName(name) {
  return typeof name === 'string' ? name.replace(/[（(]\s*演示\s*[）)]\s*$/u, '').trim() : ''
}

export function userName(users, id) {
  const user = Array.isArray(users) ? users.find((item) => item.user_id === id) : null
  return displayName(user?.name) || id || '--'
}

export function roleLabel(role) {
  return ROLE_LABELS[role] || role || '--'
}

export function hasAmount(record) {
  return Boolean(record && Object.prototype.hasOwnProperty.call(record, 'estimated_amount'))
}
