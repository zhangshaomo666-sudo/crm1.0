<script setup>
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import logo from './assets/tsingwin-logo.png'
import CrmSidebar from './components/CrmSidebar.vue'
import CustomerDrawer from './components/CustomerDrawer.vue'
import CustomerForm from './components/CustomerForm.vue'
import DictManager from './components/DictManager.vue'
import AuditLog from './components/AuditLog.vue'
import MultiSelect from './components/MultiSelect.vue'
import { createApi, saveDownload } from './lib/api'
import { formatDate, formatDateTime, displayName, identityLabel, sortPeople, userName } from './lib/format'
import { dictionary, formatCustomFieldValue, money, productKey, roleAllows, stageOptions } from './lib/product'

const initialParams = new URLSearchParams(window.location.search)
const splitUrlList = (...keys) => [...new Set(
  keys.flatMap(key => initialParams.getAll(key))
    .flatMap(value => value.split(','))
    .map(value => value.trim())
    .filter(Boolean),
)]
let pendingInitialUrlFilters = {
  view: initialParams.get('view')?.trim() || '',
  board: initialParams.get('board')?.trim() || '',
  stage: splitUrlList('stage'),
  delivery_status: splitUrlList('delivery_status', 'sub_status'),
  priority: splitUrlList('priority'),
  high_priority_tags: splitUrlList('high_priority_tags'),
  customer_type: splitUrlList('customer_type'),
  owner_id: splitUrlList('owner_id'),
  department_id: initialParams.get('department_id')?.trim() || '',
  keyword: initialParams.get('keyword')?.trim() || '',
  overdue: initialParams.get('overdue') === 'true',
  need_support: initialParams.get('need_support') === 'true',
}
const hasPendingUrlFilters = () => pendingInitialUrlFilters && (
  pendingInitialUrlFilters.view || pendingInitialUrlFilters.board || pendingInitialUrlFilters.stage.length
  || pendingInitialUrlFilters.delivery_status.length || pendingInitialUrlFilters.priority.length
  || pendingInitialUrlFilters.high_priority_tags.length || pendingInitialUrlFilters.customer_type.length
  || pendingInitialUrlFilters.owner_id.length || pendingInitialUrlFilters.department_id
  || pendingInitialUrlFilters.keyword || pendingInitialUrlFilters.overdue || pendingInitialUrlFilters.need_support
)

const DashboardCharts = defineAsyncComponent(() => import('./components/DashboardCharts.vue'))
const api = createApi(() => userId.value)
const users = ref([])
const departments = ref([])
const userId = ref(initialParams.get('user')?.trim() || initialParams.get('employee')?.trim() || 'sales_a')
const actor = ref(null)
const product = ref(null)
provide(productKey, product)
const branding = computed(() => product.value?.branding)
const entity = computed(() => branding.value?.entity_label || '客户')
const amountUnit = computed(() => branding.value?.amount_unit || '')
const features = computed(() => product.value?.features || {})
const pools = computed(() => product.value?.pools || [])
const stages = computed(() => stageOptions(product.value))
const visibleStages = computed(() => {
  const role = product.value?.role
  if (!role || role.row_scope !== 'stage_gated') return stages.value
  const allowed = new Set(role.visible_from_stages || [])
  if (role.include_paused_if_won) {
    stages.value.filter(item => item.is_paused).forEach(item => allowed.add(item.code))
  }
  return stages.value.filter(item => allowed.has(item.code))
})
const customColumns = computed(() => product.value?.custom_fields.filter(field => field.show_in_list) || [])
const highPriority = computed(() => dictionary(product.value, 'priority')
  .find(item => item.code === product.value?.rules.high_priority_linkage.priority_code)?.name)
function stageTone(customer) {
  const stage = stages.value.find(item => item.code === customer.stage_code || item.name === customer.stage)
  if (!stage) return ''
  if (stage.is_lost) return 'stage-lost'
  if (stage.is_paused) return 'stage-paused'
  if (stage.sub_statuses?.length) {
    const done = stage.sub_statuses.some(item => item.code === 'complete' && item.name === customer.delivery_status)
    return done ? 'stage-won' : 'stage-delivery'
  }
  if (stage.is_won) return 'stage-won'
  return stage.sort_order >= 30 ? 'stage-active' : 'stage-early'
}
function paymentInfo(customer) {
  const hasBreakdown = Object.hasOwn(customer, 'pending_amount')
  if (!hasBreakdown) {
    return { hasBreakdown: false, primary: displayMoney(customer.estimated_amount), tooltip: '' }
  }
  const contractRaw = customer.contract_amount ?? (product.value?.rules.payment.fallback_to_estimated_amount ? customer.estimated_amount : null)
  const receivedNum = Number(customer.received_amount ?? 0)
  const contractNum = Number(contractRaw ?? 0)
  const percent = contractNum > 0 ? Math.min(100, Math.max(0, Math.round((receivedNum / contractNum) * 100))) : 0
  const est = displayMoney(customer.estimated_amount)
  const con = displayMoney(contractRaw)
  const rec = displayMoney(customer.received_amount ?? 0)
  const pen = displayMoney(customer.pending_amount)
  const unit = amountUnit.value ? ` ${amountUnit.value}` : ''
  return {
    hasBreakdown: true,
    primary: con,
    percent,
    est, con, rec, pen,
    tooltip: `预计：${est}${unit}\n签约：${con}${unit}\n已回款：${rec}${unit}\n待回款：${pen}${unit}`,
  }
}
const displayMoney = value => money(value, product.value)
const items = ref([])
const total = ref(0)
const summary = ref(null)
const loading = ref(true)
const loadError = ref('')
const keyword = ref('')
const search = ref('')
const customerType = ref([])
const ownerId = ref([])
const departmentId = ref('')
const overdueOnly = ref(false)
const supportOnly = ref(false)
const stage = ref([])
const priority = ref([])
const priorityTags = ref([])
const board = ref('')
const boardCounts = ref({})
const deliveryStatus = ref([])
const filterOptions = ref(null)
const showDictManager = ref(false)
const currentPool = computed(() => pools.value.find(item => item.code === board.value) || null)
const stageOutsideCurrentPool = computed(() => {
  if (!currentPool.value || !stage.value.length) return false
  const poolStageNames = new Set(
    stages.value.filter(item => currentPool.value.stage_codes.includes(item.code)).map(item => item.name),
  )
  return stage.value.some(name => !poolStageNames.has(name))
})
const activeSubStatusStages = computed(() => {
  if (!features.value.enable_sub_statuses) return []
  if (stage.value.length) {
    return visibleStages.value.filter(item => stage.value.includes(item.name) && item.sub_statuses?.length)
  }
  if (!currentPool.value?.enable_sub_status) return []
  return visibleStages.value.filter(item => currentPool.value.stage_codes.includes(item.code) && item.sub_statuses?.length)
})
const subStatusGroups = computed(() => {
  const multipleStages = activeSubStatusStages.value.length > 1
  return activeSubStatusStages.value.map(stageItem => ({
    label: stageItem.name,
    stageCode: stageItem.code,
    options: stageItem.sub_statuses.map(status => ({
      value: multipleStages ? `${stageItem.code}:${status.code}` : status.name,
      label: status.name,
      code: status.code,
      name: status.name,
      stageCode: stageItem.code,
    })),
  }))
})
const deliveryOptions = computed(() => {
  if (subStatusGroups.value.length !== 1 || !currentPool.value?.enable_sub_status || stageOutsideCurrentPool.value) return []
  return subStatusGroups.value[0].options
})
const showHighPriorityTagsFilter = computed(() => Boolean(features.value.enable_high_priority_tags)
  && (!priority.value.length || !highPriority.value || priority.value.includes(highPriority.value)))
const trendSelection = ref({ granularity: 'month', period: '' })
const trend = ref(null)
const trendError = ref('')
let trendController
const offset = ref(0)
const pageSize = ref(20)
const activeView = ref('customers')
const showCreate = ref(false)
const selectedId = ref(null)
const detail = ref(null)
const detailLoading = ref(false)
const saving = ref(false)
const formError = ref('')
const exporting = ref(false)
const exportError = ref('')
const toast = ref('')
const mobileNav = ref(false)
const createDialog = ref(null)
let searchTimer, toastTimer, controller, detailController, exportController, refreshVersion = 0, detailVersion = 0, resettingFilters = false

const filters = computed(() => ({
  customer_type: customerType.value.length ? customerType.value : undefined,
  keyword: search.value.trim() || undefined,
  stage: stage.value.length ? stage.value : undefined,
  priority: priority.value.length ? priority.value : undefined,
  high_priority_tags: showHighPriorityTagsFilter.value && priorityTags.value.length ? priorityTags.value : undefined,
  owner_id: ownerId.value.length ? ownerId.value : undefined,
  department_id: departmentId.value || undefined,
  overdue: overdueOnly.value || undefined,
  need_support: supportOnly.value || undefined,
}))
const listFilters = computed(() => activeView.value === 'customers' ? {
  ...filters.value,
  board: stageOutsideCurrentPool.value ? undefined : (board.value || undefined),
  delivery_status: subStatusGroups.value.length && deliveryStatus.value.length ? deliveryStatus.value : undefined,
} : {})
const canCreate = computed(() => Boolean(actor.value?.permissions?.can_create_customer))
const forecastKpis = [
  { label: '预计成交金额', metric: 'estimated_amount_total' },
  { label: '已成交金额', metric: 'closed_amount_total' },
]
const kpis = computed(() => {
  const dashboard = activeView.value === 'pipeline'
  const cards = dashboard ? product.value?.dashboard.kpis || forecastKpis : forecastKpis
  const payments = ['received_amount_total', 'pending_amount_total']
  const amounts = cards.filter(card => features.value.enable_payment_tracking || !payments.includes(card.metric)).map(({ label, metric: field }) => ({
    label, value: displayMoney(summary.value?.[field]), amount: true,
    restricted: summary.value && !Object.hasOwn(summary.value, field),
    rate: field === 'received_amount_total' ? summary.value?.collection_rate : null,
  }))
  return dashboard ? amounts : [
    { label: '客户总数', value: summary.value?.total_customers },
    { label: '逾期未跟进', value: summary.value?.overdue_count, danger: summary.value?.overdue_count > 0 },
    { label: '需技术支持', value: summary.value?.need_support_count },
    ...amounts,
  ]
})
const hasFilters = computed(() => Boolean(
  keyword.value || deliveryStatus.value.length
  || Object.values(filters.value).some(value => value !== undefined),
) || offset.value !== 0 || pageSize.value !== 20)
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const canAudit = computed(() => Boolean(actor.value?.permissions?.can_view_audit_logs))
const canExport = computed(() => Boolean(actor.value?.permissions?.can_export))
const canManageDicts = computed(() => actor.value?.role === 'company_leader')
const filterDictItems = kind => filterOptions.value?.dicts?.[kind] || dictionary(product.value, kind).map(item => ({ ...item, enabled: true }))
const dictFilterGroups = kind => {
  const entries = filterDictItems(kind)
  const enabled = entries.filter(item => item.enabled !== false).map(item => ({ value: item.name, label: item.name }))
  const disabled = entries.filter(item => item.enabled === false).map(item => ({ value: item.name, label: item.name }))
  if (!disabled.length) return enabled.length ? [{ label: '', options: enabled }] : []
  return [
    ...(enabled.length ? [{ label: '启用中', options: enabled }] : []),
    { label: '已停用', options: disabled },
  ]
}
const departmentFilterOptions = computed(() => {
  const entries = filterOptions.value?.dicts?.department
  if (!entries) {
    return { enabled: departments.value.map(d => ({ code: d.department_id, name: d.name })), disabled: [] }
  }
  return {
    enabled: entries.filter(item => item.enabled !== false),
    disabled: entries.filter(item => item.enabled === false),
  }
})
const ownerOptions = computed(() => users.value.filter(user => roleAllows(user, 'create'))
  .map(user => ({ value: user.user_id, label: identityLabel(user) })))
const workspaceTabs = computed(() => [
  { key: 'customers', label: entity.value + '列表' }, { key: 'pipeline', label: '数据看板' },
  ...(canAudit.value ? [{ key: 'audit', label: '审计日志' }] : []),
])
const currentView = computed(() => workspaceTabs.value.find(tab => tab.key === activeView.value)?.label || '客户管理')
const currentPoolName = computed(() => pools.value.find(pool => pool.code === board.value)?.name || '')

function moveTab(event, index) {
  const tabs = workspaceTabs.value
  const nextIndex = {
    ArrowLeft: (index + tabs.length - 1) % tabs.length,
    ArrowRight: (index + 1) % tabs.length,
    Home: 0,
    End: tabs.length - 1,
  }[event.key]
  if (nextIndex === undefined) return
  event.preventDefault()
  const key = tabs[nextIndex].key
  navigate(key)
  document.getElementById('crm-tab-' + key)?.focus()
}

function notify(message) {
  toast.value = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = '' }, 3200)
}

function arraysEqual(a, b) {
  return a.length === b.length && a.every((item, index) => item === b[index])
}

function resolveDictList(rawList, dictType) {
  const entries = filterDictItems(dictType)
  const resolved = rawList
    .map(value => entries.find(item => item.code === value || item.name === value)?.name)
    .filter(Boolean)
  return [...new Set(resolved)]
}

function resolveStageList(rawList) {
  const resolved = rawList
    .map(value => visibleStages.value.find(item => item.code === value || item.name === value)?.name)
    .filter(Boolean)
  return [...new Set(resolved)]
}

function reconcileFilters() {
  if (!product.value) return
  const allowMulti = product.value.rules.allow_multi_select_filters !== false
  const limitList = list => (allowMulti ? list : list.slice(0, 1))

  const nextTypes = limitList(resolveDictList(customerType.value, 'customer_type'))
  if (!arraysEqual(customerType.value, nextTypes)) customerType.value = nextTypes

  const nextStages = limitList(resolveStageList(stage.value))
  if (!arraysEqual(stage.value, nextStages)) stage.value = nextStages

  const nextPriorities = limitList(resolveDictList(priority.value, 'priority'))
  if (!arraysEqual(priority.value, nextPriorities)) priority.value = nextPriorities

  const validOwnerIds = new Set(ownerOptions.value.map(item => item.value))
  const nextOwners = limitList([...new Set(ownerId.value.filter(id => validOwnerIds.has(id)))])
  if (!arraysEqual(ownerId.value, nextOwners)) ownerId.value = nextOwners

  const validDeptCodes = new Set([
    ...departmentFilterOptions.value.enabled.map(item => item.code),
    ...departmentFilterOptions.value.disabled.map(item => item.code),
  ])
  if (departmentId.value && !validDeptCodes.has(departmentId.value)) {
    departmentId.value = ''
  }

  const nextTags = showHighPriorityTagsFilter.value
    ? limitList(resolveDictList(priorityTags.value, 'high_priority_tag'))
    : []
  if (!arraysEqual(priorityTags.value, nextTags)) priorityTags.value = nextTags

  const allSubOptions = subStatusGroups.value.flatMap(group => group.options)
  const nextSubStatuses = limitList([...new Set(
    deliveryStatus.value
      .map(raw => allSubOptions.find(option => (
        option.value === raw
        || option.name === raw
        || option.code === raw
        || `${option.stageCode}:${option.code}` === raw
      ))?.value)
      .filter(Boolean),
  )])
  if (!arraysEqual(deliveryStatus.value, nextSubStatuses)) deliveryStatus.value = nextSubStatuses
}

function applyInitialUrlFilters(config) {
  if (!hasPendingUrlFilters()) {
    pendingInitialUrlFilters = null
    return
  }
  const init = pendingInitialUrlFilters
  pendingInitialUrlFilters = null
  if (init.view && workspaceTabs.value.some(tab => tab.key === init.view)) {
    activeView.value = init.view
  }
  const matchedPool = init.board
    ? config.pools.find(pool => pool.code === init.board || pool.name === init.board)
    : null
  if (matchedPool) board.value = matchedPool.code
  customerType.value = init.customer_type
  stage.value = init.stage
  priority.value = init.priority
  priorityTags.value = init.high_priority_tags
  ownerId.value = init.owner_id
  departmentId.value = init.department_id
  keyword.value = init.keyword
  search.value = init.keyword
  overdueOnly.value = init.overdue
  supportOnly.value = init.need_support

  // If URL specifies delivery_status without board or stage, jump to its owning pool when unambiguous
  if (init.delivery_status.length && config.features.enable_sub_statuses && !matchedPool && !init.stage.length) {
    const matchingStages = visibleStages.value.filter(stageItem => stageItem.sub_statuses?.some(
      status => init.delivery_status.includes(status.code)
        || init.delivery_status.includes(status.name)
        || init.delivery_status.includes(`${stageItem.code}:${status.code}`),
    ))
    const owningPools = [...new Set(
      matchingStages.map(stageItem => config.pools.find(pool => pool.stage_codes.includes(stageItem.code))?.code).filter(Boolean),
    )]
    if (owningPools.length === 1) {
      board.value = owningPools[0]
    }
  }
  deliveryStatus.value = init.delivery_status
  reconcileFilters()
}

async function refresh({ clear = false } = {}) {
  const version = ++refreshVersion
  controller?.abort()
  controller = new AbortController()
  const signal = controller.signal
  loading.value = true
  loadError.value = ''
  if (clear) { items.value = []; summary.value = null; total.value = 0; actor.value = null }
  try {
    const [identity, config, deptList, filterMeta, people] = await Promise.all([
      api.me(signal),
      api.config(signal),
      api.departments(signal),
      api.filterOptions(signal).catch(err => {
        if (err.name === 'AbortError') throw err
        return null
      }),
      users.value.length ? Promise.resolve(null) : api.users(signal),
    ])
    if (version !== refreshVersion) return
    departments.value = deptList
    filterOptions.value = filterMeta
    if (people) users.value = people
    product.value = config
    if (!config.dashboard.trend_granularities.includes(trendSelection.value.granularity)) {
      trendSelection.value = { granularity: config.dashboard.trend_granularities[0], period: '' }
    }
    users.value = sortPeople(users.value, config.role_labels)
    document.title = config.branding.app_title
    actor.value = identity
    if (!config.pools.some(pool => pool.code === board.value)) {
      board.value = config.pools.find(pool => pool.stage_codes.includes(config.stages.find(item => item.is_default)?.code))?.code || ''
      deliveryStatus.value = []
    }
    resettingFilters = true
    applyInitialUrlFilters(config)
    reconcileFilters()
    await nextTick()
    resettingFilters = false
    if (!identity.permissions.can_view_audit_logs && activeView.value === 'audit') {
      activeView.value = 'customers'
      return
    }
    if (activeView.value === 'audit') {
      items.value = []; total.value = 0; summary.value = null; boardCounts.value = {}
      return
    }
    const [list, kpis] = await Promise.all([
      activeView.value === 'customers'
        ? api.customers({ ...listFilters.value, offset: offset.value, limit: pageSize.value }, signal)
        : Promise.resolve({ items: [], total: 0, board_counts: boardCounts.value }),
      api.summary(listFilters.value, signal),
    ])
    if (version !== refreshVersion) return
    items.value = list.items
    total.value = list.total
    if (list.board_counts) boardCounts.value = list.board_counts
    summary.value = kpis
    if (offset.value > 0 && offset.value >= list.total) offset.value = 0
  } catch (error) {
    resettingFilters = false
    if (error.name === 'AbortError' || version !== refreshVersion) return
    items.value = []; total.value = 0; summary.value = null
    loadError.value = error.message || '加载失败，请重试'
    try {
      const identity = await api.me(signal)
      if (version === refreshVersion) actor.value = identity
    } catch { if (version === refreshVersion) { actor.value = null } }
  } finally { if (version === refreshVersion) loading.value = false }
}

function clearFilters() {
  clearTimeout(searchTimer)
  keyword.value = ''; search.value = ''; stage.value = []; priority.value = []; priorityTags.value = []
  deliveryStatus.value = []
  customerType.value = []; ownerId.value = []; departmentId.value = ''
  overdueOnly.value = false; supportOnly.value = false
  offset.value = 0; pageSize.value = 20; exportError.value = ''
}

async function resetFilters() {
  resettingFilters = true
  clearFilters()
  await nextTick(); resettingFilters = false
  if (activeView.value !== 'audit') await refresh()
}
async function exportCustomers() {
  if (exporting.value || !canExport.value) return
  const identity = userId.value
  exporting.value = true; exportError.value = ''; exportController?.abort(); exportController = new AbortController()
  const signal = exportController.signal
  try {
    const result = await api.exportCustomers({ ...listFilters.value, keyword: keyword.value.trim() || undefined }, signal)
    if (identity === userId.value && !signal.aborted) { saveDownload(result); notify('CSV 已下载') }
  } catch (error) { if (error.name !== 'AbortError' && identity === userId.value) exportError.value = error.message || '导出失败，请重试' }
  finally { if (identity === userId.value) exporting.value = false }
}
async function navigate(key) {
  if (!workspaceTabs.value.some(tab => tab.key === key)) return
  mobileNav.value = false
  if (activeView.value === key) return
  resettingFilters = true
  closeDetail()
  clearFilters()
  activeView.value = key
  await nextTick(); resettingFilters = false
  await refresh({ clear: true })
}
async function setBoard(key, status = null, visibleStage = null) {
  const nextStatus = status === null ? [] : (Array.isArray(status) ? status : (status ? [status] : []))
  if (key === board.value && arraysEqual(nextStatus, deliveryStatus.value) && !stageOutsideCurrentPool.value) return
  resettingFilters = true
  board.value = key
  const targetPool = pools.value.find(item => item.code === key)
  if (targetPool) {
    const allowedStageNames = new Set(
      stages.value.filter(item => targetPool.stage_codes.includes(item.code)).map(item => item.name),
    )
    stage.value = stage.value.filter(name => allowedStageNames.has(name))
  }
  if (visibleStage && stage.value.length && !stage.value.includes(visibleStage)) stage.value = []
  deliveryStatus.value = nextStatus
  reconcileFilters()
  offset.value = 0
  await nextTick()
  resettingFilters = false
  await refresh({ clear: true })
}
async function openStageFilter(stageName) {
  const targetStage = stages.value.find(item => item.name === stageName || item.code === stageName)
  if (!targetStage) return
  const targetPool = pools.value.find(pool => pool.stage_codes.includes(targetStage.code))
  resettingFilters = true
  closeDetail()
  clearFilters()
  activeView.value = 'customers'
  if (targetPool) board.value = targetPool.code
  deliveryStatus.value = []
  stage.value = [targetStage.name]
  reconcileFilters()
  offset.value = 0
  await nextTick()
  resettingFilters = false
  await refresh({ clear: true })
}

async function refreshTrend() {
  trendController?.abort()
  trend.value = null
  trendError.value = ''
  if (activeView.value !== 'pipeline') return
  trendController = new AbortController()
  const signal = trendController.signal
  try {
    const result = await api.growth(trendSelection.value, signal)
    if (!signal.aborted) trend.value = result
  } catch (error) {
    if (!signal.aborted) trendError.value = error.message
  }
}

async function refreshMovedCustomer(record, previousBoard) {
  detail.value = record
  const activeSubOptions = subStatusGroups.value.flatMap(group => group.options)
  const selectedStatusNames = new Set(
    deliveryStatus.value.map(value => activeSubOptions.find(option => option.value === value)?.name || value),
  )
  const statusMismatch = selectedStatusNames.size > 0 && !selectedStatusNames.has(record.delivery_status)
  if (activeView.value === 'customers' && (record.board !== previousBoard || statusMismatch)) {
    await setBoard(record.board, [], record.stage)
  } else await refresh()
  if (activeView.value === 'pipeline') await refreshTrend()
}
function closeDetail() { ++detailVersion; detailController?.abort(); selectedId.value = null; detail.value = null; formError.value = ''; detailLoading.value = false }
async function openDetail(id) {
  const version = ++detailVersion
  detailController?.abort()
  detailController = new AbortController()
  const signal = detailController.signal
  selectedId.value = id; detail.value = null; formError.value = ''; detailLoading.value = true
  try { const data = await api.detail(id, signal); if (version === detailVersion) detail.value = data }
  catch (error) { if (error.name !== 'AbortError' && version === detailVersion) formError.value = error.message }
  finally { if (version === detailVersion) detailLoading.value = false }
}

async function createCustomer(payload) {
  if (saving.value) return
  saving.value = true; formError.value = ''
  const identity = userId.value
  try {
    const created = await api.createCustomer(payload)
    if (identity !== userId.value) return
    showCreate.value = false; notify('客户已创建')
    resettingFilters = true
    clearFilters()
    if (activeView.value === 'customers' && created.board) board.value = created.board
    await nextTick()
    resettingFilters = false
    if (activeView.value !== 'audit') await refresh()
    if (activeView.value === 'pipeline') await refreshTrend()
    await openDetail(created.customer_id)
  } catch (error) { resettingFilters = false; if (identity === userId.value) formError.value = error.message }
  finally { saving.value = false }
}
async function saveDetail(payload) {
  if (!selectedId.value || saving.value) return
  saving.value = true; formError.value = ''
  const id = selectedId.value, identity = userId.value
  try {
    const updated = await api.updateCustomer(id, payload)
    if (identity !== userId.value || selectedId.value !== id) return
    const previousBoard = detail.value?.board
    notify('客户档案已更新')
    await refreshMovedCustomer(updated, previousBoard)
  } catch (error) { if (identity === userId.value) formError.value = error.message }
  finally { saving.value = false }
}
async function addFollowup(payload) {
  if (!selectedId.value || saving.value) return
  saving.value = true; formError.value = ''
  const id = selectedId.value, identity = userId.value
  try {
    await api.addFollowup(id, payload)
    if (identity !== userId.value || selectedId.value !== id) return
    const previousBoard = detail.value?.board
    const record = await api.detail(id)
    if (identity !== userId.value || selectedId.value !== id) return
    notify('跟进已记录')
    await refreshMovedCustomer(record, previousBoard)
  } catch (error) { if (identity === userId.value) formError.value = error.message }
  finally { saving.value = false }
}
async function saveAssignment(payload) {
  if (!selectedId.value || saving.value) return
  saving.value = true; formError.value = ''
  const id = selectedId.value, identity = userId.value
  try {
    const updated = await api.assignCustomer(id, payload)
    if (identity !== userId.value || selectedId.value !== id) return
    if (updated.customer_name) detail.value = updated
    else closeDetail()
    notify('负责人及协作人已更新')
    await refresh()
    if (activeView.value === 'pipeline') await refreshTrend()
  } catch (error) { if (identity === userId.value) formError.value = error.message }
  finally { saving.value = false }
}
function escapeKey(event) {
  if (event.key === 'Escape') mobileNav.value = false
  if (event.key === 'Escape' && !saving.value) { closeDetail(); showCreate.value = false }
  if (event.key === 'Tab' && showCreate.value && createDialog.value) {
    const controls = [...createDialog.value.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])')].filter(element => element.offsetParent !== null)
    const first = controls[0], last = controls[controls.length - 1]
    if (event.shiftKey && (document.activeElement === first || document.activeElement === createDialog.value)) { event.preventDefault(); last?.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
  }
}
watch([showCreate, selectedId], async () => {
  document.body.style.overflow = showCreate.value || selectedId.value ? 'hidden' : ''
  if (showCreate.value) { await nextTick(); createDialog.value?.focus() }
})
watch(keyword, value => { if (resettingFilters) return; clearTimeout(searchTimer); searchTimer = setTimeout(() => { search.value = value }, 300) })
watch([stage, priority], () => { if (!resettingFilters) reconcileFilters() }, { deep: true })
watch(listFilters, () => { if (resettingFilters || activeView.value === 'audit') return; if (offset.value) offset.value = 0; else refresh() }, { deep: true })
watch([activeView, userId, trendSelection], refreshTrend)
watch(offset, () => { if (!resettingFilters && activeView.value !== 'audit') refresh() })
watch(pageSize, () => { if (resettingFilters || activeView.value === 'audit') return; if (offset.value) offset.value = 0; else refresh() })
watch(activeView, () => { if (!resettingFilters) { closeDetail(); refresh({ clear: true }) } })
async function onDictsManaged(message) {
  await refresh()
  if (activeView.value === 'pipeline') await refreshTrend()
  if (message) notify(message)
}

watch(userId, async () => {
  resettingFilters = true
  closeDetail(); showCreate.value = false; showDictManager.value = false; formError.value = ''
  clearFilters()
  board.value = ''; boardCounts.value = {}; filterOptions.value = null
  exportController?.abort(); exporting.value = false; exportError.value = ''
  items.value = []; summary.value = null; total.value = 0; actor.value = null
  await nextTick()
  resettingFilters = false
  refresh({ clear: true })
})
onMounted(async () => {
  document.addEventListener('keydown', escapeKey)
  try {
    const [people, organization] = await Promise.all([api.users(), api.departments()])
    users.value = sortPeople(people)
    departments.value = organization
    if (!users.value.some(user => user.user_id === userId.value)) userId.value = users.value[0]?.user_id || 'sales_a'
    await refresh({ clear: true })
  } catch (error) { loading.value = false; loadError.value = error.message }
})
onBeforeUnmount(() => { controller?.abort(); detailController?.abort(); exportController?.abort(); trendController?.abort(); clearTimeout(searchTimer); clearTimeout(toastTimer); document.removeEventListener('keydown', escapeKey); document.body.style.overflow = '' })
</script>

<template>
  <div class="app-shell">
    <CrmSidebar :mobile-open="mobileNav" :branding="branding" @navigate="navigate"/>
    <div v-if="mobileNav" class="nav-backdrop" @click="mobileNav = false"/>
    <div class="workspace">
      <header class="topbar">
        <div class="topbar-title">
          <button type="button" class="icon-button mobile-menu" aria-label="打开导航" aria-controls="crm-sidebar" :aria-expanded="mobileNav" @click="mobileNav = !mobileNav"><Icon name="menu" :size="18"/></button>
          <img class="topbar-logo" :src="branding?.logo_path || logo" :alt="branding?.company_name || 'TsingWin'" />
          <nav class="breadcrumbs" aria-label="面包屑">
            <h1 class="crumb-root">{{ branding?.app_title || '客户管理' }}</h1>
            <span class="breadcrumb-separator" aria-hidden="true">/</span>
            <template v-if="activeView === 'customers' && currentPoolName">
              <span>{{ currentView }}</span>
              <span class="breadcrumb-separator" aria-hidden="true">/</span>
              <span class="current-crumb" aria-current="page">{{ currentPoolName }}</span>
            </template>
            <span v-else class="current-crumb" aria-current="page">{{ currentView }}</span>
          </nav>
        </div>
        <label class="topbar-actions">
          <span class="identity-avatar" aria-hidden="true">{{ displayName(actor?.name, actor?.role).slice(0, 1) || '人' }}</span>
          <span class="identity-picker">
            <select v-model="userId" aria-label="账号" :disabled="saving || !users.length">
              <option v-for="user in users" :key="user.user_id" :value="user.user_id">{{ identityLabel(user) }}</option>
            </select>
            <Icon name="chevron-down" :size="14"/>
          </span>
        </label>
      </header>
      <main class="main-content">
        <div class="workspace-bar">
          <div class="workspace-tabs" role="tablist" aria-label="客户管理视图">
            <button v-for="(tab, index) in workspaceTabs" :id="'crm-tab-' + tab.key" :key="tab.key"
              type="button" role="tab" :aria-selected="activeView === tab.key" aria-controls="crm-view"
              :tabindex="activeView === tab.key ? 0 : -1" @click="navigate(tab.key)" @keydown="moveTab($event, index)">{{ tab.label }}</button>
          </div>
          <div v-if="activeView !== 'audit'" class="toolbar-actions">
            <button v-if="canManageDicts" class="btn btn-secondary" :disabled="loading" @click="showDictManager = true"><Icon name="settings" :size="14"/>字典管理</button>
            <button v-if="canExport" class="btn btn-secondary" :disabled="loading || exporting" @click="exportCustomers"><Icon :name="exporting ? 'refresh' : 'file'" :size="14" :class="{ spinning: exporting }"/>{{ exporting ? '导出中…' : '导出 CSV' }}</button>
            <button class="btn btn-primary" :disabled="!canCreate || loading" :title="canCreate ? '新建' + entity + '档案' : '无新建权限'" @click="showCreate = true; formError = ''"><Icon name="plus" :size="16"/>新建{{ entity }}</button>
          </div>
        </div>
        <div id="crm-view" role="tabpanel" :aria-labelledby="'crm-tab-' + activeView" :aria-label="currentView">
        <template v-if="activeView !== 'audit'">
          <div v-if="activeView === 'customers'" class="customer-boards">
            <div class="workspace-tabs" role="group" :aria-label="entity + '板块'">
              <button v-for="pool in pools" :key="pool.code" type="button" :aria-pressed="board === pool.code && !stageOutsideCurrentPool" @click="setBoard(pool.code)">{{ pool.name }}<span v-if="boardCounts[pool.code] != null" class="board-count">{{ boardCounts[pool.code] }}</span></button>
            </div>
            <div v-if="deliveryOptions.length" class="workspace-tabs" role="group" aria-label="子状态目录">
              <button type="button" :aria-pressed="!deliveryStatus.length" @click="setBoard(board, [])">全部</button>
              <button v-for="status in deliveryOptions" :key="status.code" type="button" :aria-pressed="deliveryStatus.length === 1 && deliveryStatus[0] === status.value" @click="setBoard(board, [status.value])">{{ status.label }}</button>
            </div>
          </div>
          <section class="kpi-grid" :class="{ 'financial-kpis': activeView === 'pipeline' }"
            :style="activeView === 'pipeline' ? { '--financial-columns': kpis.length } : null"
            :aria-label="activeView === 'pipeline' ? '金额概览' : '客户概览'" :aria-busy="loading">
            <article v-for="kpi in kpis" :key="kpi.label" class="kpi-card" :class="{ 'amount-card': kpi.amount }">
              <div class="kpi-label">{{ kpi.label }}</div>
              <div v-if="!loading && kpi.restricted" class="kpi-restricted">权限受限</div>
              <div v-else class="kpi-number" :class="{ danger: kpi.danger }"
                :style="kpi.amount ? { '--amount-characters': kpi.value.length + 1 } : null"><span class="kpi-value">{{ loading ? '—' : kpi.amount && kpi.value !== '--' ? branding?.currency_symbol + kpi.value : kpi.value ?? '—' }}</span><span class="kpi-unit">{{ kpi.amount ? amountUnit : '位' }}</span></div>
              <small v-if="!loading && kpi.rate != null" class="collection-rate">回款率 {{ Number(kpi.rate).toFixed(2) }}%</small>
            </article>
          </section>

          <p v-if="exportError" class="export-error" role="alert">{{ exportError }}</p>
          <section v-if="activeView === 'customers'" class="customer-workspace">
            <section class="filter-panel" :aria-label="entity + '筛选'">
              <div class="toolbar-filters">
                <label class="search-field"><Icon name="search" :size="16"/><input v-model="keyword" :aria-label="'搜索' + entity" :placeholder="'搜索' + entity + '、联系人'"/><button v-if="keyword" type="button" class="clear-search" aria-label="清空搜索" @click="keyword = ''"><Icon name="x" :size="14"/></button></label>
                <MultiSelect v-model="customerType" :placeholder="entity + '类型'" :groups="dictFilterGroups('customer_type')" :single="product?.rules.allow_multi_select_filters === false"/>
                <MultiSelect v-model="stage" placeholder="销售阶段" :options="visibleStages.map(item => item.name)" :single="product?.rules.allow_multi_select_filters === false"/>
                <MultiSelect v-if="subStatusGroups.length" v-model="deliveryStatus" placeholder="子状态" :groups="subStatusGroups" :single="product?.rules.allow_multi_select_filters === false"/>
                <MultiSelect v-model="priority" placeholder="优先级" :groups="dictFilterGroups('priority')" :single="product?.rules.allow_multi_select_filters === false"/>
                <MultiSelect v-if="showHighPriorityTagsFilter" v-model="priorityTags" placeholder="高优标签" :groups="dictFilterGroups('high_priority_tag')" :single="product?.rules.allow_multi_select_filters === false"/>
                <MultiSelect v-model="ownerId" placeholder="负责人" :options="ownerOptions" :single="product?.rules.allow_multi_select_filters === false"/>
                <div class="select-wrap"><select v-model="departmentId" aria-label="筛选部门"><option value="">全部部门</option><option v-for="department in departmentFilterOptions.enabled" :key="department.code" :value="department.code">{{ department.name }}</option><optgroup v-if="departmentFilterOptions.disabled.length" label="已停用"><option v-for="department in departmentFilterOptions.disabled" :key="department.code" :value="department.code">{{ department.name }}</option></optgroup></select><Icon name="chevron-down" :size="14"/></div>
                <label class="filter-toggle"><input v-model="overdueOnly" type="checkbox"/>逾期未跟进</label>
                <label class="filter-toggle"><input v-model="supportOnly" type="checkbox"/>需技术支持</label>
                <button type="button" :class="['btn', 'reset-button', { active: hasFilters }]" :disabled="!hasFilters" @click="resetFilters">重置</button>
              </div>
            </section>
            <section class="data-panel" :aria-label="entity + '档案'">
              <div v-if="loadError" class="error-state" role="alert"><Icon name="shield" :size="24"/><h3>{{ actor?.role === 'system_admin' ? '无业务数据访问权限' : '数据加载失败' }}</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
              <template v-else>
                <div class="table-scroll" :class="{ 'table-loading': loading }"><table class="customer-table" :class="{ 'with-custom-columns': customColumns.length }" :style="customColumns.length ? { minWidth: `${920 + 120 * customColumns.length}px` } : null"><colgroup><col class="col-customer"/><col class="col-type"/><col class="col-stage"/><col class="col-priority"/><col class="col-owner"/><col class="col-last"/><col class="col-next"/><col class="col-amount"/><col class="col-support"/><col v-for="field in customColumns" :key="field.code" class="col-custom"/><col class="col-arrow"/></colgroup><thead><tr><th class="name-column">{{ entity }}名称</th><th>类型</th><th>阶段</th><th>优先级</th><th>负责人</th><th class="date-column">最近跟进</th><th class="date-column">下次跟进</th><th class="amount-column">金额 <small>{{ amountUnit }}</small></th><th>支持</th><th v-for="field in customColumns" :key="field.code">{{ field.name }}</th><th class="arrow-column"></th></tr></thead><tbody>
                  <tr v-for="customer in items" :key="customer.customer_id" tabindex="0" :aria-label="'查看 ' + customer.customer_name" @click="openDetail(customer.customer_id)" @keydown.enter="openDetail(customer.customer_id)">
                    <td><div class="customer-name-cell"><span class="customer-name" :title="customer.customer_name">{{ customer.customer_name }}</span><span v-if="customer.contact_name" class="customer-contact" :title="customer.contact_name">{{ customer.contact_name }}</span></div></td>
                    <td><span class="badge type-label">{{ customer.customer_type }}</span></td>
                    <td><span :class="['stage-label', stageTone(customer)]"><i class="status-dot"/>{{ customer.delivery_status || customer.stage }}</span></td>
                    <td><div class="priority-cell"><span :class="['priority-tag', { high: customer.priority === highPriority }]"><i/>{{ customer.priority }}</span><small v-if="customer.high_priority_tags?.length" :title="customer.high_priority_tags.join('、')">{{ customer.high_priority_tags.join('、') }}</small></div></td>
                    <td class="owner-cell" :title="userName(users, customer.owner_id)">{{ userName(users, customer.owner_id) }}</td>
                    <td class="date-cell" :title="formatDateTime(customer.last_followup_at)">{{ formatDateTime(customer.last_followup_at) }}</td>
                    <td class="date-cell"><div :class="['next-date', { danger: customer.overdue_days > 0 }]">{{ formatDate(customer.next_followup_at) }}<span v-if="customer.overdue_days > 0" class="overdue-label">逾期 {{ customer.overdue_days }} 天</span></div></td>
                    <td class="amount-cell">
                      <div v-if="paymentInfo(customer).hasBreakdown" class="payment-compact" :title="paymentInfo(customer).tooltip">
                        <span class="payment-main">{{ paymentInfo(customer).primary }}</span>
                        <div class="payment-sub">
                          <span class="payment-meter" aria-hidden="true"><i :style="{ width: paymentInfo(customer).percent + '%' }"></i></span>
                          <small>回 {{ paymentInfo(customer).percent }}%</small>
                        </div>
                        <dl class="payment-popover" aria-hidden="true">
                          <dt>预计</dt><dd>{{ paymentInfo(customer).est }}</dd>
                          <dt>签约</dt><dd>{{ paymentInfo(customer).con }}</dd>
                          <dt>已回款</dt><dd>{{ paymentInfo(customer).rec }}</dd>
                          <dt>待回款</dt><dd>{{ paymentInfo(customer).pen }}</dd>
                        </dl>
                      </div>
                      <template v-else>{{ displayMoney(customer.estimated_amount) }}</template>
                    </td>
                    <td><span v-if="customer.need_support" class="support-tag">需支持</span><span v-else class="neutral-dash">—</span></td>
                    <td v-for="field in customColumns" :key="field.code">{{ formatCustomFieldValue(customer.extra_fields?.[field.code]) }}</td>
                    <td class="arrow-column"><Icon name="chevron-right" :size="14"/></td>
                  </tr>
                </tbody></table><div v-if="loading && !items.length" class="panel-loading"><span class="loading-spinner"></span>正在加载{{ entity }}…</div><div v-else-if="!items.length" class="empty-state"><Icon name="search" :size="24"/><h3>暂无符合条件的{{ entity }}</h3><button v-if="hasFilters" class="btn btn-secondary" @click="resetFilters">清空筛选</button></div></div>
                <footer class="table-footer"><span>共 <strong>{{ total }}</strong> 位{{ entity }}</span><div class="pagination"><label>每页 <select v-model.number="pageSize" aria-label="每页数量"><option :value="20">20 条</option><option :value="50">50 条</option><option :value="100">100 条</option></select></label><button class="page-arrow" aria-label="上一页" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - pageSize)"><Icon name="chevron-left" :size="16"/></button><span class="page-current">{{ page }}</span><span class="page-total">/ {{ pages }}</span><button class="page-arrow" aria-label="下一页" :disabled="offset + pageSize >= total || loading" @click="offset += pageSize"><Icon name="chevron-right" :size="16"/></button></div></footer>
              </template>
            </section>
          </section>
          <div v-if="activeView === 'pipeline' && loadError" class="data-panel error-state" role="alert"><Icon name="shield" :size="24"/><h3>数据加载失败</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
          <DashboardCharts v-else-if="activeView === 'pipeline'" :key="userId" v-model:selection="trendSelection" :summary="summary" :loading="loading" :trend="trend" :trend-error="trendError" @navigate-stage="openStageFilter"/>
        </template>
        <AuditLog v-if="activeView === 'audit' && canAudit && actor?.user_id === userId" :key="userId" :api="api" :identity="userId" :can-export="canExport"/>
        <div v-else-if="activeView === 'audit' && loading" class="data-panel panel-loading"><span class="loading-spinner"></span>正在加载…</div>
        <div v-else-if="activeView === 'audit' && loadError" class="data-panel error-state" role="alert"><h3>加载失败</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
        </div>
      </main>
    </div>
    <CustomerDrawer v-if="selectedId" :key="userId + selectedId" :customer="detail" :users="users" :departments="departments" :api="api" :actor="actor" :loading="detailLoading" :saving="saving" :error="formError" @close="closeDetail" @save-followup="addFollowup" @save-customer="saveDetail" @save-assignment="saveAssignment"/>
    <div v-if="showCreate" class="modal-mask" @click.self="!saving && (showCreate = false)"><section ref="createDialog" class="modal" role="dialog" aria-modal="true" aria-labelledby="create-title" tabindex="-1"><header class="modal-header"><h2 id="create-title">新建{{ entity }}</h2><button class="icon-button" :aria-label="'关闭新建' + entity" :disabled="saving" @click="showCreate = false"><Icon name="x" :size="18"/></button></header><CustomerForm mode="create" :initial="null" :actor="actor" :users="users" :departments="departments" :api="api" :saving="saving" :error="formError" @submit="createCustomer" @cancel="showCreate = false"/></section></div>
    <DictManager v-if="showDictManager && canManageDicts" :key="userId" :api="api" @close="showDictManager = false" @updated="onDictsManaged"/>
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="16"/>{{ toast }}</div></Transition>
  </div>
</template>
