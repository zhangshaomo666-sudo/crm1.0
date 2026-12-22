<script setup>
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from './components/Icon.vue'
import CustomerDrawer from './components/CustomerDrawer.vue'
import CustomerForm from './components/CustomerForm.vue'
import AuditLog from './components/AuditLog.vue'
import { createApi, saveDownload } from './lib/api'
import { STAGES, PRIORITIES, formatDate, formatDateTime, formatAmount, roleLabel, userName } from './lib/format'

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
const category = ref('')
const stage = ref('')
const priority = ref('')
const overdue = ref(false)
const support = ref(false)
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
  customer_type: category.value || undefined,
  keyword: search.value.trim() || undefined,
  stage: stage.value || undefined,
  priority: priority.value || undefined,
  overdue: overdue.value ? true : undefined,
  need_support: support.value ? true : undefined,
}))
const canCreate = computed(() => actor.value?.permissions?.can_create_customer ?? ['company_leader', 'department_manager', 'salesperson', 'marketing'].includes(actor.value?.role))
const amountVisible = computed(() => summary.value && Object.hasOwn(summary.value, 'estimated_amount_total'))
const hasCriteria = computed(() => Object.values(filters.value).some(value => value !== undefined))
const hasFilters = computed(() => hasCriteria.value || Boolean(keyword.value) || offset.value !== 0 || pageSize.value !== 20)
const page = computed(() => Math.floor(offset.value / pageSize.value) + 1)
const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const today = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' }).format(new Date())
const activeTitle = computed(() => ({ customers: '客户列表', pipeline: '数据看板', audit: '审计日志' })[activeView.value])
const auditRoles = ['decision_maker', 'company_leader', 'system_admin']
const selectedRole = computed(() => users.value.find(user => user.user_id === userId.value)?.role)
const canAudit = computed(() => auditRoles.includes(selectedRole.value) && (actor.value?.permissions?.can_view_audit_logs ?? true))
const scopeText = computed(() => ({ decision_maker: '全公司', company_leader: '全公司', department_manager: '本部门及子部门', salesperson: '本人及协作', presales_support: '指派的支持客户', marketing: '本人录入线索', system_admin: '无业务权限' })[actor.value?.role] || '当前权限范围')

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
    if (!users.value.length) users.value = await api.users(signal)
    if (!departments.value.length) departments.value = await api.departments(signal)
    const identity = await api.me(signal)
    if (version !== refreshVersion) return
    actor.value = identity
    if (identity.role === 'system_admin' && activeView.value !== 'audit') {
      activeView.value = 'audit'
      return
    }
    if (!auditRoles.includes(identity.role) && activeView.value === 'audit') {
      activeView.value = 'customers'
      return
    }
    if (activeView.value === 'audit') {
      items.value = []; total.value = 0; summary.value = null
      return
    }
    const [list, kpis] = await Promise.all([
      api.customers({ ...filters.value, offset: offset.value, limit: pageSize.value }, signal),
      api.summary(filters.value, signal),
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
    } catch { if (version === refreshVersion) actor.value = null }
  } finally { if (version === refreshVersion) loading.value = false }
}

async function resetFilters({ reload = true } = {}) {
  resettingFilters = true; clearTimeout(searchTimer)
  keyword.value = ''; search.value = ''; category.value = ''; stage.value = ''; priority.value = ''; overdue.value = false; support.value = false; offset.value = 0; pageSize.value = 20; exportError.value = ''
  await nextTick(); resettingFilters = false
  if (reload && activeView.value !== 'audit') await refresh()
}
async function exportCustomers() {
  if (exporting.value) return
  const identity = userId.value
  exporting.value = true; exportError.value = ''; exportController?.abort(); exportController = new AbortController()
  const signal = exportController.signal
  try {
    const result = await api.exportCustomers({ ...filters.value, keyword: keyword.value.trim() || undefined }, signal)
    if (identity === userId.value && !signal.aborted) { saveDownload(result); notify('CSV 已下载') }
  } catch (error) { if (error.name !== 'AbortError' && identity === userId.value) exportError.value = error.message || '导出失败，请重试' }
  finally { if (identity === userId.value) exporting.value = false }
}
function switchView(view) {
  if (view === 'audit' && !canAudit.value) return
  activeView.value = view; mobileNav.value = false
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
    showCreate.value = false; notify('客户已创建'); await resetFilters(); await openDetail(created.customer_id)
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
    detail.value = updated; notify('客户档案已更新'); await refresh()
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
    detail.value = await api.detail(id); notify('跟进已记录'); await refresh()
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
watch(filters, () => { if (resettingFilters || activeView.value === 'audit') return; if (offset.value) offset.value = 0; else refresh() })
watch(offset, () => { if (!resettingFilters && activeView.value !== 'audit') refresh() })
watch(pageSize, () => { if (resettingFilters || activeView.value === 'audit') return; if (offset.value) offset.value = 0; else refresh() })
watch(activeView, () => { closeDetail(); refresh({ clear: true }) })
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
    ;[users.value, departments.value] = await Promise.all([api.users(), api.departments()])
    if (!users.value.some(user => user.user_id === userId.value)) userId.value = users.value[0]?.user_id || 'sales_a'
    await refresh({ clear: true })
  } catch (error) { loading.value = false; loadError.value = error.message }
})
onBeforeUnmount(() => { controller?.abort(); detailController?.abort(); exportController?.abort(); clearTimeout(searchTimer); clearTimeout(toastTimer); document.removeEventListener('keydown', escapeKey); document.body.style.overflow = '' })
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar" :class="{ 'mobile-open': mobileNav }">
      <div class="brand"><span class="brand-mark"><i></i><i></i><i></i></span><span>TsingWin</span></div>
      <div class="nav-label">企业管理</div>
      <nav aria-label="主导航">
        <button :class="['nav-item', { active: activeView === 'customers' }]" @click="switchView('customers')"><Icon name="contact"/><span>客户列表</span><span class="nav-dot"/></button>
        <button :class="['nav-item', { active: activeView === 'pipeline' }]" @click="switchView('pipeline')"><Icon name="chart"/><span>数据看板</span></button>
        <button v-if="canAudit" :class="['nav-item', { active: activeView === 'audit' }]" @click="switchView('audit')"><Icon name="file"/><span>审计日志</span></button>
      </nav>
      <div class="sidebar-bottom"><span class="connection-dot"></span><span>客户工作台</span><span class="version">CRM</span></div>
    </aside>
    <div v-if="mobileNav" class="nav-backdrop" @click="mobileNav = false"/>
    <div class="workspace">
      <header class="topbar">
        <div class="topbar-title"><button class="icon-button mobile-menu" aria-label="打开导航" @click="mobileNav = !mobileNav"><Icon name="menu"/></button><span class="breadcrumb">企业管理</span><span class="breadcrumb-divider">/</span><strong>{{ activeTitle }}</strong></div>
        <div class="topbar-actions"><span class="header-date">{{ today }}</span><span class="header-divider"></span><div class="identity-avatar">{{ actor?.name?.slice(0, 1) || '人' }}</div><label class="identity-picker"><span>演示身份</span><div><select v-model="userId" aria-label="演示身份" :disabled="saving || !users.length"><option v-for="user in users" :key="user.user_id" :value="user.user_id">{{ user.name.replace('（演示）', '') }} · {{ user.job_title }}</option></select><Icon name="chevron-down" :size="15"/></div></label></div>
      </header>
      <main class="main-content">
        <section class="page-heading"><div><h1>{{ activeTitle }}<span class="heading-count" v-if="summary && activeView !== 'audit'">{{ summary.total_customers }}</span></h1></div><button v-if="activeView !== 'audit'" class="btn btn-primary" :disabled="!canCreate || loading" :title="canCreate ? '新建客户档案' : '当前身份无新建权限'" @click="showCreate = true; formError = ''"><Icon name="plus" :size="18"/>新建客户</button></section>

        <template v-if="activeView !== 'audit'">
        <section class="filter-panel" aria-label="客户筛选">
          <div class="filter-top"><div class="category-tabs" role="tablist" aria-label="客户分类"><button v-for="tab in [{ value: '', label: '全部客户' }, { value: '代理', label: '代理' }, { value: '项目', label: '项目' }, { value: 'C端', label: 'C端' }]" :key="tab.value" role="tab" :aria-selected="category === tab.value" :class="{ selected: category === tab.value }" @click="category = tab.value">{{ tab.label }}</button></div><div class="scope-pill"><Icon name="shield" :size="14"/>{{ scopeText }}</div></div>
          <div class="filter-row"><label class="search-field"><Icon name="search" :size="18"/><input v-model="keyword" aria-label="搜索客户" placeholder="搜索客户名称、联系人"/><button v-if="keyword" class="clear-search" aria-label="清空搜索" @click="keyword = ''"><Icon name="x" :size="14"/></button><span v-else class="search-hint">搜索</span></label><div class="select-wrap"><select v-model="stage" aria-label="筛选阶段"><option value="">所有阶段</option><option v-for="value in STAGES" :key="value">{{ value }}</option></select><Icon name="chevron-down" :size="14"/></div><div class="select-wrap priority-select"><select v-model="priority" aria-label="筛选优先级"><option value="">所有优先级</option><option v-for="value in PRIORITIES" :key="value" :value="value">{{ value }}优先级</option></select><Icon name="chevron-down" :size="14"/></div><div class="filter-divider"/><button :class="['toggle-filter', { selected: overdue }]" :aria-pressed="overdue" @click="overdue = !overdue"><Icon name="clock" :size="16"/>仅看逾期</button><button :class="['toggle-filter', { selected: support }]" :aria-pressed="support" @click="support = !support"><Icon name="support" :size="16"/>仅看需支持</button><button :class="['btn', 'reset-button', { active: hasFilters }]" :disabled="!hasFilters" @click="resetFilters">重置筛选</button></div>
        </section>

        <section class="kpi-grid" aria-label="客户概览" :aria-busy="loading">
          <article class="kpi-card"><div class="kpi-label">客户总数<span class="kpi-icon purple"><Icon name="users" :size="19"/></span></div><div class="kpi-number">{{ loading ? '—' : summary?.total_customers ?? '—' }}<span>位</span></div><div class="kpi-caption">{{ hasCriteria ? '当前筛选结果' : scopeText }}</div></article>
          <article class="kpi-card"><div class="kpi-label">逾期未跟进<span class="kpi-icon red"><Icon name="clock" :size="19"/></span></div><div class="kpi-number danger">{{ loading ? '—' : summary?.overdue_count ?? '—' }}<span>位</span></div><div class="kpi-caption"><span class="tiny-dot red-dot"></span>待安排回访</div></article>
          <article class="kpi-card"><div class="kpi-label">需技术支持<span class="kpi-icon amber"><Icon name="support" :size="19"/></span></div><div class="kpi-number">{{ loading ? '—' : summary?.need_support_count ?? '—' }}<span>位</span></div><div class="kpi-caption">待处理支持需求</div></article>
          <article class="kpi-card amount-card"><div class="kpi-label">预计成交总额<span class="kpi-icon purple"><Icon name="wallet" :size="19"/></span></div><div v-if="!loading && summary && !amountVisible" class="kpi-restricted"><Icon name="lock" :size="21"/>权限受限</div><div v-else class="kpi-number">{{ loading ? '—' : formatAmount(summary?.estimated_amount_total) }}<span>万元</span></div><div class="kpi-caption">{{ amountVisible ? '当前可见客户预计金额' : '按当前角色权限展示' }}</div></article>
        </section>

        <section class="data-panel" v-if="activeView === 'customers'">
          <div class="panel-heading"><div class="panel-title"><span class="title-marker"></span><h2>客户档案</h2><span class="record-count">{{ total }} 位客户</span></div><div class="panel-actions"><button class="btn btn-secondary" :disabled="loading || exporting || !actor || actor.role === 'system_admin'" @click="exportCustomers"><Icon :name="exporting ? 'refresh' : 'file'" :size="16"/>{{ exporting ? '导出中…' : '导出 CSV' }}</button><button class="icon-button refresh-button" aria-label="刷新数据" title="刷新数据" :disabled="loading" @click="refresh()"><Icon name="refresh" :size="17" :class="{ spinning: loading }"/></button></div></div>
          <p v-if="exportError" class="export-error" role="alert">{{ exportError }}</p>
          <div v-if="loadError" class="error-state" role="alert"><span class="empty-icon"><Icon name="shield" :size="32"/></span><h3>{{ actor?.role === 'system_admin' ? '当前身份无业务数据权限' : '数据加载失败' }}</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
          <template v-else>
            <div class="table-scroll" :class="{ 'table-loading': loading }"><table class="customer-table"><thead><tr><th class="name-column">客户名称</th><th>类型</th><th>阶段</th><th>优先级</th><th>负责人</th><th>最近跟进时间</th><th>下次跟进</th><th class="amount-column">预计金额 <small>万元</small></th><th>支持</th><th class="arrow-column"></th></tr></thead><tbody><tr v-for="customer in items" :key="customer.customer_id" tabindex="0" :aria-label="'查看 ' + customer.customer_name" @click="openDetail(customer.customer_id)" @keydown.enter="openDetail(customer.customer_id)"><td><div class="customer-name-cell"><span :class="['customer-avatar', 'avatar-' + (customer.customer_type === '代理' ? 'agent' : customer.customer_type === '项目' ? 'project' : 'consumer')]"><Icon :name="customer.customer_type === '代理' ? 'building' : customer.customer_type === '项目' ? 'briefcase' : 'user'" :size="19"/></span><div><span class="customer-name">{{ customer.customer_name }}</span><span class="customer-contact">{{ customer.contact_name }}</span></div></div></td><td><span :class="['badge', 'type-' + (customer.customer_type === '代理' ? 'agent' : customer.customer_type === '项目' ? 'project' : 'consumer')]">{{ customer.customer_type }}</span></td><td><span :class="['stage-label', { 'stage-won': customer.stage === '成交' }]">{{ customer.stage }}</span></td><td><span :class="['priority-tag', { high: customer.priority === '高', medium: customer.priority === '中' }]"><i/>{{ customer.priority }}</span></td><td class="owner-cell">{{ userName(users, customer.owner_id) }}</td><td class="date-cell">{{ formatDateTime(customer.last_followup_at) }}</td><td><div :class="['next-date', { danger: customer.overdue_days > 0 }]">{{ formatDate(customer.next_followup_at) }}<span v-if="customer.overdue_days > 0" class="overdue-label">逾期 {{ customer.overdue_days }} 天</span></div></td><td class="amount-cell">{{ formatAmount(customer.estimated_amount) }}</td><td><span v-if="customer.need_support" class="support-tag"><Icon name="support" :size="13"/>需支持</span><span v-else class="neutral-dash">—</span></td><td class="arrow-column"><Icon name="chevron-right" :size="16"/></td></tr></tbody></table><div v-if="loading && !items.length" class="panel-loading"><span class="loading-spinner"></span>正在加载客户…</div><div v-else-if="!items.length" class="empty-state"><div class="empty-icon"><Icon name="search" :size="32"/></div><h3>暂无符合条件的客户</h3><button v-if="hasFilters" class="btn btn-secondary" @click="resetFilters">清空筛选</button><button v-else-if="canCreate" class="btn btn-secondary" @click="showCreate = true">新建客户</button></div></div>
            <footer class="table-footer"><span>共 <strong>{{ total }}</strong> 位客户<span class="footer-timezone">时间显示为北京时间</span></span><div class="pagination"><label>每页 <select v-model.number="pageSize" aria-label="每页数量"><option :value="20">20 条</option><option :value="50">50 条</option><option :value="100">100 条</option></select></label><button class="page-arrow" aria-label="上一页" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - pageSize)"><Icon name="chevron-left" :size="16"/></button><span class="page-current">{{ page }}</span><span class="page-total">/ {{ pages }}</span><button class="page-arrow" aria-label="下一页" :disabled="offset + pageSize >= total || loading" @click="offset += pageSize"><Icon name="chevron-right" :size="16"/></button></div></footer>
          </template>
        </section>
        <div v-if="activeView === 'pipeline' && loadError" class="data-panel error-state" role="alert"><Icon name="shield" :size="32"/><h3>数据加载失败</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
        <DashboardCharts v-else-if="activeView === 'pipeline'" :key="userId" :summary="summary" :loading="loading" :identity="userId"/>
        </template>
        <AuditLog v-if="activeView === 'audit' && canAudit && actor?.user_id === userId" :key="userId" :api="api" :identity="userId"/>
        <div v-else-if="activeView === 'audit' && loading" class="data-panel panel-loading"><span class="loading-spinner"></span>正在验证身份…</div>
        <div v-else-if="activeView === 'audit' && loadError" class="data-panel error-state" role="alert"><h3>身份验证失败</h3><p>{{ loadError }}</p><button class="btn btn-secondary" @click="refresh()">重新加载</button></div>
        <div class="workspace-footer"><span><Icon name="shield" :size="13"/>数据按当前身份权限展示</span><span>{{ roleLabel(actor?.role) }}<span class="footer-dot">·</span>TsingWin CRM</span></div>
      </main>
    </div>
    <CustomerDrawer v-if="selectedId" :key="userId + selectedId" :customer="detail" :users="users" :departments="departments" :api="api" :actor="actor" :loading="detailLoading" :saving="saving" :error="formError" @close="closeDetail" @save-followup="addFollowup" @save-customer="saveDetail" @save-assignment="saveAssignment"/>
    <div v-if="showCreate" class="modal-mask" @click.self="!saving && (showCreate = false)"><section ref="createDialog" class="modal" role="dialog" aria-modal="true" aria-labelledby="create-title" tabindex="-1"><header class="modal-header"><div><h2 id="create-title">新建客户</h2></div><button class="icon-button" aria-label="关闭新建客户" :disabled="saving" @click="showCreate = false"><Icon name="x"/></button></header><CustomerForm mode="create" :initial="null" :actor="actor" :users="users" :departments="departments" :api="api" :saving="saving" :error="formError" @submit="createCustomer" @cancel="showCreate = false"/></section></div>
    <Transition name="toast"><div v-if="toast" class="toast-message" role="status"><span><Icon name="check" :size="16"/></span>{{ toast }}</div></Transition>
  </div>
</template>
