<script setup>
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import logo from './assets/tsingwin-logo.png'
import CrmSidebar from './components/CrmSidebar.vue'
import CustomerDrawer from './components/CustomerDrawer.vue'
import CustomerForm from './components/CustomerForm.vue'
import AuditLog from './components/AuditLog.vue'
import MultiSelect from './components/MultiSelect.vue'
import { createApi, saveDownload } from './lib/api'
import { STAGES, PRIORITIES, TYPES, BOARDS, DELIVERY_STATUSES, HIGH_PRIORITY_TAGS, formatDate, formatDateTime, formatAmount, displayName, identityLabel, sortPeople, userName } from './lib/format'

const DashboardCharts = defineAsyncComponent(() => import('./components/DashboardCharts.vue'))
const api = createApi(() => userId.value)
const users = ref([])
const departments = ref([])
const userId = ref('sales_a')
const actor = ref(null)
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
const board = ref('opportunity')
const deliveryStatus = ref('')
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
  high_priority_tags: priorityTags.value.length ? priorityTags.value : undefined,
  owner_id: ownerId.value.length ? ownerId.value : undefined,
  department_id: departmentId.value || undefined,
  overdue: overdueOnly.value || undefined,
  need_support: supportOnly.value || undefined,
}))
const listFilters = computed(() => activeView.value === 'customers' ? {
  ...filters.value, board: board.value, delivery_status: deliveryStatus.value || undefined,
} : {})
const canCreate = computed(() => Boolean(actor.value?.permissions?.can_create_customer))
const forecastKpis = [
  ['预计成交金额', 'estimated_amount_total'],
  ['已成交金额', 'closed_amount_total'],
]
const paymentKpis = [
  ['已回款金额', 'received_amount_total'],
  ['待回款金额', 'pending_amount_total'],
]
const kpis = computed(() => {
  const dashboard = activeView.value === 'pipeline'
  const amounts = (dashboard ? [...forecastKpis, ...paymentKpis] : forecastKpis).map(([label, field]) => ({
    label, value: formatAmount(summary.value?.[field]), amount: true,
    restricted: summary.value && !Object.hasOwn(summary.value, field),
  }))
  return dashboard ? amounts : [
    { label: '客户总数', value: summary.value?.total_customers },
    { label: '逾期未跟进', value: summary.value?.overdue_count, danger: summary.value?.overdue_count > 0 },
    { label: '需技术支持', value: summary.value?.need_support_count },
    ...amounts,
  ]
})
const hasFilters = computed(() => Boolean(keyword.value || Object.values(filters.value).some(value => value !== undefined)) || offset.value !== 0 || pageSize.value !== 20)
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const auditRoles = ['company_leader']
const selectedRole = computed(() => users.value.find(user => user.user_id === userId.value)?.role)
const canAudit = computed(() => auditRoles.includes(selectedRole.value) && (actor.value?.permissions?.can_view_audit_logs ?? true))
const ownerOptions = computed(() => users.value.filter(user =>
  ['company_leader', 'ai_expert'].includes(user.role)).map(user => ({ value: user.user_id, label: identityLabel(user) })))
const workspaceTabs = computed(() => [
  { key: 'customers', label: '客户列表' }, { key: 'pipeline', label: '数据看板' },
  ...(canAudit.value ? [{ key: 'audit', label: '审计日志' }] : []),
])
const currentView = computed(() => workspaceTabs.value.find(tab => tab.key === activeView.value)?.label || '客户管理')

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

async function refresh({ clear = false } = {}) {
  const version = ++refreshVersion
  controller?.abort()
  controller = new AbortController()
  const signal = controller.signal
  loading.value = true
  loadError.value = ''
  if (clear) { items.value = []; summary.value = null; total.value = 0; actor.value = null }
  try {
    if (!users.value.length) users.value = sortPeople(await api.users(signal))
    if (!departments.value.length) departments.value = await api.departments(signal)
    const identity = await api.me(signal)
    if (version !== refreshVersion) return
    actor.value = identity
    if (!auditRoles.includes(identity.role) && activeView.value === 'audit') {
      activeView.value = 'customers'
      return
    }
    if (activeView.value === 'audit') {
      items.value = []; total.value = 0; summary.value = null
      return
    }
    const [list, kpis] = await Promise.all([
      activeView.value === 'customers'
        ? api.customers({ ...listFilters.value, offset: offset.value, limit: pageSize.value }, signal)
        : Promise.resolve({ items: [], total: 0 }),
      api.summary(listFilters.value, signal),
    ])
    if (version !== refreshVersion) return
    items.value = list.items
    total.value = list.total
    summary.value = kpis
    if (offset.value > 0 && offset.value >= list.total) offset.value = 0
  } catch (error) {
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
  if (exporting.value) return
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
async function setBoard(key, status = '', visibleStage = null) {
  if (key === board.value && status === deliveryStatus.value) return
  resettingFilters = true
  board.value = key
  deliveryStatus.value = status
  if (visibleStage && stage.value.length && !stage.value.includes(visibleStage)) stage.value = []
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
  if (activeView.value === 'customers' && (record.board !== previousBoard || (deliveryStatus.value && record.delivery_status !== deliveryStatus.value))) {
    await setBoard(record.board, '', record.stage)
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
    if (activeView.value === 'customers' && created.board !== board.value) {
      await resetFilters()
      await setBoard(created.board)
    } else await resetFilters()
    if (activeView.value === 'pipeline') await refreshTrend()
    await openDetail(created.customer_id)
  } catch (error) { if (identity === userId.value) formError.value = error.message }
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
    notify('负责人及协作人已更新'); await refresh()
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
watch(listFilters, () => { if (resettingFilters || activeView.value === 'audit') return; if (offset.value) offset.value = 0; else refresh() })
watch([activeView, userId, trendSelection], refreshTrend)
watch(offset, () => { if (!resettingFilters && activeView.value !== 'audit') refresh() })
watch(pageSize, () => { if (resettingFilters || activeView.value === 'audit') return; if (offset.value) offset.value = 0; else refresh() })
watch(activeView, () => { if (!resettingFilters) { closeDetail(); refresh({ clear: true }) } })
watch(userId, () => {
  closeDetail(); showCreate.value = false; formError.value = ''; offset.value = 0
  exportController?.abort(); exporting.value = false; exportError.value = ''
  items.value = []; summary.value = null; total.value = 0; actor.value = null
  if (!auditRoles.includes(selectedRole.value) && activeView.value === 'audit') activeView.value = 'customers'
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
    <CrmSidebar :mobile-open="mobileNav" @navigate="navigate"/>
    <div v-if="mobileNav" class="nav-backdrop" @click="mobileNav = false"/>
    <div class="workspace">
      <header class="topbar">
        <div class="topbar-title">
          <button type="button" class="icon-button mobile-menu" aria-label="打开导航" aria-controls="crm-sidebar" :aria-expanded="mobileNav" @click="mobileNav = !mobileNav"><Icon name="menu" :size="18"/></button>
          <img class="topbar-logo" :src="logo" alt="TsingWin" width="1121" height="222" />
          <h1>客户管理</h1>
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
            <button class="btn btn-secondary" :disabled="loading || exporting || !actor" @click="exportCustomers"><Icon :name="exporting ? 'refresh' : 'file'" :size="14" :class="{ spinning: exporting }"/>{{ exporting ? '导出中…' : '导出 CSV' }}</button>
            <button class="btn btn-primary" :disabled="!canCreate || loading" :title="canCreate ? '新建客户档案' : '无新建权限'" @click="showCreate = true; formError = ''"><Icon name="plus" :size="16"/>新建客户</button>
          </div>
        </div>
        <div id="crm-view" role="tabpanel" :aria-labelledby="'crm-tab-' + activeView" :aria-label="currentView">
        <template v-if="activeView !== 'audit'">
          <div v-if="activeView === 'customers'" class="customer-boards">
            <div class="workspace-tabs" role="group" aria-label="客户板块">
              <button v-for="(label, key) in BOARDS" :key="key" type="button" :aria-pressed="board === key" @click="setBoard(key)">{{ label }}</button>
            </div>
            <div v-if="board === 'delivery'" class="workspace-tabs" role="group" aria-label="交付目录">
              <button type="button" :aria-pressed="!deliveryStatus" @click="setBoard('delivery')">全部交付</button>
              <button v-for="status in DELIVERY_STATUSES" :key="status" type="button" :aria-pressed="deliveryStatus === status" @click="setBoard('delivery', status)">{{ status }}</button>
            </div>
          </div>
          <section class="kpi-grid" :class="{ 'financial-kpis': activeView === 'pipeline' }"
            :aria-label="activeView === 'pipeline' ? '金额概览' : '客户概览'" :aria-busy="loading">
            <article v-for="kpi in kpis" :key="kpi.label" class="kpi-card" :class="{ 'amount-card': kpi.amount }">
              <div class="kpi-label">{{ kpi.label }}</div>
              <div v-if="!loading && kpi.restricted" class="kpi-restricted">权限受限</div>
              <div v-else class="kpi-number" :class="{ danger: kpi.danger }"
                :style="kpi.amount ? { '--amount-characters': kpi.value.length } : null"><span class="kpi-value">{{ loading ? '—' : kpi.value ?? '—' }}</span><span class="kpi-unit">{{ kpi.amount ? '万元' : '位' }}</span></div>
            </article>
          </section>

          <p v-if="exportError" class="export-error" role="alert">{{ exportError }}</p>
          <section v-if="activeView === 'customers'" class="customer-workspace">
            <section class="filter-panel" aria-label="客户筛选">
              <div class="toolbar-filters">
                <label class="search-field"><Icon name="search" :size="16"/><input v-model="keyword" aria-label="搜索客户" placeholder="搜索客户、联系人"/><button v-if="keyword" type="button" class="clear-search" aria-label="清空搜索" @click="keyword = ''"><Icon name="x" :size="14"/></button></label>
                <MultiSelect v-model="customerType" placeholder="客户类型" :options="TYPES"/>
                <MultiSelect v-model="stage" placeholder="销售阶段" :options="STAGES"/>
                <MultiSelect v-model="priority" placeholder="优先级" :options="PRIORITIES"/>
                <MultiSelect v-model="priorityTags" placeholder="高优标签" :options="HIGH_PRIORITY_TAGS"/>
                <MultiSelect v-model="ownerId" placeholder="负责人" :options="ownerOptions"/>
                <div class="select-wrap"><select v-model="departmentId" aria-label="筛选部门"><option value="">全部部门</option><option v-for="department in departments" :key="department.department_id" :value="department.department_id">{{ department.name }}</option></select><Icon name="chevron-down" :size="14"/></div>
                <label class="filter-toggle"><input v-model="overdueOnly" type="checkbox"/>逾期未跟进</label>
                <label class="filter-toggle"><input v-model="supportOnly" type="checkbox"/>需技术支持</label>
                <button type="button" :class="['btn', 'reset-button', { active: hasFilters }]" :disabled="!hasFilters" @click="resetFilters">重置</button>
              </div>
            </section>
            <section class="data-panel" aria-label="客户档案">
              <div v-if="loadError" class="error-state" role="alert"><Icon name="shield" :size="24"/><h3>{{ actor?.role === 'system_admin' ? '无业务数据访问权限' : '数据加载失败' }}</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
              <template v-else>
                <div class="table-scroll" :class="{ 'table-loading': loading }"><table class="customer-table"><colgroup><col class="col-customer"/><col class="col-type"/><col class="col-stage"/><col class="col-priority"/><col class="col-owner"/><col class="col-created"/><col class="col-last"/><col class="col-next"/><col class="col-amount"/><col class="col-support"/><col class="col-arrow"/></colgroup><thead><tr><th class="name-column">客户名称</th><th>类型</th><th>阶段</th><th>优先级</th><th>负责人</th><th class="date-column">建档时间</th><th class="date-column">最近跟进时间</th><th class="date-column">下次跟进</th><th class="amount-column">金额 <small>万元</small></th><th>支持</th><th class="arrow-column"></th></tr></thead><tbody>
                  <tr v-for="customer in items" :key="customer.customer_id" tabindex="0" :aria-label="'查看 ' + customer.customer_name" @click="openDetail(customer.customer_id)" @keydown.enter="openDetail(customer.customer_id)">
                    <td><div class="customer-name-cell"><span class="customer-name" :title="customer.customer_name">{{ customer.customer_name }}</span><span class="customer-contact">{{ customer.contact_name }}</span></div></td>
                    <td><span class="badge type-label">{{ customer.customer_type }}</span></td>
                    <td><span :class="['stage-label', { 'stage-won': customer.delivery_status === '交付完成' }]"><i class="status-dot"/>{{ customer.delivery_status || customer.stage }}</span></td>
                    <td><div class="priority-cell"><span :class="['priority-tag', { high: customer.priority === '高' }]"><i/>{{ customer.priority }}</span><small v-if="customer.high_priority_tags?.length" :title="customer.high_priority_tags.join('、')">{{ customer.high_priority_tags.join('、') }}</small></div></td>
                    <td class="owner-cell" :title="userName(users, customer.owner_id)">{{ userName(users, customer.owner_id) }}</td>
                    <td class="date-cell" :title="formatDateTime(customer.created_at)">{{ formatDateTime(customer.created_at) }}</td>
                    <td class="date-cell" :title="formatDateTime(customer.last_followup_at)">{{ formatDateTime(customer.last_followup_at) }}</td>
                    <td class="date-cell"><div :class="['next-date', { danger: customer.overdue_days > 0 }]">{{ formatDate(customer.next_followup_at) }}<span v-if="customer.overdue_days > 0" class="overdue-label">逾期 {{ customer.overdue_days }} 天</span></div></td>
                    <td class="amount-cell">
                      <dl v-if="Object.hasOwn(customer, 'pending_amount')" class="payment-breakdown">
                        <dt>预计</dt><dd>{{ formatAmount(customer.estimated_amount) }}</dd>
                        <dt>签约</dt><dd :title="customer.contract_amount == null && customer.estimated_amount != null ? '按预计金额' : undefined">{{ formatAmount(customer.contract_amount ?? customer.estimated_amount) }}</dd>
                        <dt>已回款</dt><dd>{{ formatAmount(customer.received_amount ?? 0) }}</dd>
                        <dt>待回款</dt><dd>{{ formatAmount(customer.pending_amount) }}</dd>
                      </dl>
                      <template v-else>{{ formatAmount(customer.estimated_amount) }}</template>
                    </td>
                    <td><span v-if="customer.need_support" class="support-tag">需支持</span><span v-else class="neutral-dash">—</span></td>
                    <td class="arrow-column"><Icon name="chevron-right" :size="14"/></td>
                  </tr>
                </tbody></table><div v-if="loading && !items.length" class="panel-loading"><span class="loading-spinner"></span>正在加载客户…</div><div v-else-if="!items.length" class="empty-state"><Icon name="search" :size="24"/><h3>暂无符合条件的客户</h3><button v-if="hasFilters" class="btn btn-secondary" @click="resetFilters">清空筛选</button></div></div>
                <footer class="table-footer"><span>共 <strong>{{ total }}</strong> 位客户</span><div class="pagination"><label>每页 <select v-model.number="pageSize" aria-label="每页数量"><option :value="20">20 条</option><option :value="50">50 条</option><option :value="100">100 条</option></select></label><button class="page-arrow" aria-label="上一页" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - pageSize)"><Icon name="chevron-left" :size="16"/></button><span class="page-current">{{ page }}</span><span class="page-total">/ {{ pages }}</span><button class="page-arrow" aria-label="下一页" :disabled="offset + pageSize >= total || loading" @click="offset += pageSize"><Icon name="chevron-right" :size="16"/></button></div></footer>
              </template>
            </section>
          </section>
          <div v-if="activeView === 'pipeline' && loadError" class="data-panel error-state" role="alert"><Icon name="shield" :size="24"/><h3>数据加载失败</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
          <DashboardCharts v-else-if="activeView === 'pipeline'" :key="userId" v-model:selection="trendSelection" :role="actor?.role" :summary="summary" :loading="loading" :trend="trend" :trend-error="trendError"/>
        </template>
        <AuditLog v-if="activeView === 'audit' && canAudit && actor?.user_id === userId" :key="userId" :api="api" :identity="userId"/>
        <div v-else-if="activeView === 'audit' && loading" class="data-panel panel-loading"><span class="loading-spinner"></span>正在加载…</div>
        <div v-else-if="activeView === 'audit' && loadError" class="data-panel error-state" role="alert"><h3>加载失败</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
        </div>
      </main>
    </div>
    <CustomerDrawer v-if="selectedId" :key="userId + selectedId" :customer="detail" :users="users" :departments="departments" :api="api" :actor="actor" :loading="detailLoading" :saving="saving" :error="formError" @close="closeDetail" @save-followup="addFollowup" @save-customer="saveDetail" @save-assignment="saveAssignment"/>
    <div v-if="showCreate" class="modal-mask" @click.self="!saving && (showCreate = false)"><section ref="createDialog" class="modal" role="dialog" aria-modal="true" aria-labelledby="create-title" tabindex="-1"><header class="modal-header"><h2 id="create-title">新建客户</h2><button class="icon-button" aria-label="关闭新建客户" :disabled="saving" @click="showCreate = false"><Icon name="x" :size="18"/></button></header><CustomerForm mode="create" :initial="null" :actor="actor" :users="users" :departments="departments" :api="api" :saving="saving" :error="formError" @submit="createCustomer" @cancel="showCreate = false"/></section></div>
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="16"/>{{ toast }}</div></Transition>
  </div>
</template>
