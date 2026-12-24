<script setup>
import { computed, ref, watch } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({
  activeKey: { type: String, default: 'all' },
  counts: { type: Object, default: null },
  canAudit: Boolean,
  canBusiness: { type: Boolean, default: true },
  collapsed: Boolean,
  mobileOpen: Boolean,
})
const emit = defineEmits(['navigate', 'toggle-collapse'])
const directoryOpen = ref(true)
const tooltip = ref(null)
const compact = computed(() => props.collapsed && !props.mobileOpen)

const workItems = [
  { key: 'pipeline', label: '数据看板', icon: 'chart' },
  { key: 'overdue', label: '逾期未跟进', icon: 'clock', count: 'overdue_count', testId: 'sidebar-count-overdue' },
  { key: 'support', label: '技术支持协同', icon: 'support', count: 'need_support_count', testId: 'sidebar-count-support' },
]
const directoryItems = [
  { key: 'all', label: '全部客户', icon: 'users', count: 'total_customers', testId: 'sidebar-count-total' },
  { key: 'agents', label: '代理客户', icon: 'building' },
  { key: 'projects', label: '项目客户', icon: 'briefcase' },
  { key: 'consumers', label: 'C端客户', icon: 'user' },
]

function countValue(field) {
  const value = props.counts?.[field]
  return typeof value === 'number' && Number.isFinite(value) ? value.toLocaleString('zh-CN') : '—'
}

function navigate(key) {
  tooltip.value = null
  emit('navigate', key)
}

function toggleTree() {
  tooltip.value = null
  if (compact.value) {
    directoryOpen.value = true
    emit('toggle-collapse')
  } else directoryOpen.value = !directoryOpen.value
}

function showTooltip(event, text) {
  if (!compact.value) return
  const bounds = event.currentTarget.getBoundingClientRect()
  tooltip.value = { text, top: bounds.top + bounds.height / 2, left: bounds.right + 10 }
}

function hideTooltip() { tooltip.value = null }
watch(() => [props.collapsed, props.mobileOpen, props.activeKey], hideTooltip)
</script>

<template>
  <aside class="sidebar crm-sidebar" :class="{ 'is-compact': compact, 'mobile-open': mobileOpen }" aria-label="侧边栏">
    <div class="sidebar-brand" :title="compact ? 'TsingWin · 客户管理' : undefined">
      <Icon name="layout" :size="20"/>
      <span class="brand-wordmark">TsingWin</span>
      <span class="brand-module">客户管理</span>
    </div>
    <nav class="sidebar-navigation" aria-label="主导航" @scroll="hideTooltip">
      <template v-if="canBusiness">
        <section class="nav-group" aria-labelledby="sidebar-work-title">
          <h2 id="sidebar-work-title" class="nav-group-title">工作台</h2>
          <button v-for="item in workItems" :key="item.key" class="sidebar-link" :class="{ active: activeKey === item.key }" :aria-current="activeKey === item.key ? 'page' : undefined" :aria-label="item.label" :title="compact ? item.label : undefined" @click="navigate(item.key)" @mouseenter="showTooltip($event, item.label)" @mouseleave="hideTooltip" @focus="showTooltip($event, item.label)" @blur="hideTooltip">
            <Icon :name="item.icon" :size="17"/><span class="sidebar-link-label">{{ item.label }}</span>
            <span v-if="item.count" class="sidebar-count" :class="{ 'count-alert': item.key === 'overdue' && counts?.overdue_count > 0 }" :data-testid="item.testId" aria-hidden="true">{{ countValue(item.count) }}</span>
          </button>
        </section>

        <section class="nav-group" aria-labelledby="sidebar-customers-title">
          <h2 id="sidebar-customers-title" class="nav-group-title">客户档案</h2>
          <button class="sidebar-link tree-toggle" :class="{ 'has-active-child': directoryItems.some(item => item.key === activeKey) }" aria-label="客户目录" :aria-expanded="compact || directoryOpen" aria-controls="sidebar-directory" :title="compact ? '客户目录' : undefined" @click="toggleTree()" @mouseenter="showTooltip($event, '客户目录')" @mouseleave="hideTooltip" @focus="showTooltip($event, '客户目录')" @blur="hideTooltip">
            <Icon name="contact" :size="17"/><span class="sidebar-link-label">客户目录</span><Icon class="tree-chevron" :name="directoryOpen ? 'chevron-down' : 'chevron-right'" :size="14"/>
          </button>
          <div v-show="compact || directoryOpen" id="sidebar-directory" class="sidebar-tree">
            <button v-for="item in directoryItems" :key="item.key" class="sidebar-link tree-child" :class="{ active: activeKey === item.key }" :aria-current="activeKey === item.key ? 'page' : undefined" :aria-label="item.label" :title="compact ? item.label : undefined" @click="navigate(item.key)" @mouseenter="showTooltip($event, item.label)" @mouseleave="hideTooltip" @focus="showTooltip($event, item.label)" @blur="hideTooltip">
              <Icon :name="item.icon" :size="16"/><span class="sidebar-link-label">{{ item.label }}</span><span v-if="item.count" class="sidebar-count" :data-testid="item.testId" aria-hidden="true">{{ countValue(item.count) }}</span>
            </button>
          </div>
        </section>

      </template>

      <section v-if="canAudit" class="nav-group" aria-labelledby="sidebar-compliance-title">
        <h2 id="sidebar-compliance-title" class="nav-group-title">系统与合规</h2>
        <button class="sidebar-link" :class="{ active: activeKey === 'audit' }" :aria-current="activeKey === 'audit' ? 'page' : undefined" aria-label="审计日志" :title="compact ? '审计日志' : undefined" @click="navigate('audit')" @mouseenter="showTooltip($event, '审计日志')" @mouseleave="hideTooltip" @focus="showTooltip($event, '审计日志')" @blur="hideTooltip"><Icon name="shield" :size="17"/><span class="sidebar-link-label">审计日志</span></button>
      </section>
    </nav>
    <footer class="sidebar-footer">
      <button class="sidebar-link sidebar-collapse" :aria-label="compact ? '展开侧边栏' : '收起侧边栏'" :title="compact ? '展开侧边栏' : '收起侧边栏'" :aria-expanded="!compact" @click="hideTooltip(); emit('toggle-collapse')" @mouseenter="showTooltip($event, '展开侧边栏')" @mouseleave="hideTooltip" @focus="showTooltip($event, '展开侧边栏')" @blur="hideTooltip"><Icon :name="compact ? 'chevron-right' : 'chevron-left'" :size="17"/><span class="sidebar-link-label">收起侧边栏</span></button>
    </footer>
  </aside>
  <Teleport to="body"><div v-if="tooltip" class="sidebar-tooltip" role="tooltip" :style="{ top: `${tooltip.top}px`, left: `${tooltip.left}px` }">{{ tooltip.text }}</div></Teleport>
</template>

<style scoped>
.crm-sidebar { position: fixed; inset: 0 auto 0 0; width: var(--sidebar-width, 234px); display: flex; flex-direction: column; background: var(--surface); border-right: 1px solid var(--border); z-index: 30; }
.sidebar-brand { height: var(--topbar-height); flex: 0 0 var(--topbar-height); display: flex; align-items: center; gap: 8px; padding: 0 18px; border-bottom: 1px solid var(--border); background: var(--surface-hover); white-space: nowrap; }
.sidebar-brand > svg { color: var(--brand); }
.brand-wordmark { color: var(--brand); font-size: 17px; font-weight: 700; line-height: 1; }
.brand-module { color: var(--text-body); font-size: 13px; font-weight: 500; border-left: 1px solid var(--border-strong); padding-left: 8px; }
.sidebar-navigation { flex: 1; min-height: 0; overflow-y: auto; overflow-x: hidden; padding: 14px 12px 18px; scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }
.nav-group + .nav-group { margin-top: 17px; }
.nav-group-title { color: var(--brand-muted); font-size: 11px; line-height: 18px; font-weight: 500; margin: 0 8px 6px; white-space: nowrap; }
.sidebar-link { position: relative; display: flex; align-items: center; gap: 9px; width: 100%; height: 34px; margin: 0 0 2px; padding: 0 10px; border: 0; border-radius: var(--radius); background: transparent; color: var(--text-body); font-size: 14px; line-height: 20px; text-align: left; white-space: nowrap; }
.sidebar-link > svg { color: var(--text-muted); }
.sidebar-link-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sidebar-link:hover { background: var(--surface-hover); color: var(--text); }
.sidebar-link.active { background: var(--brand); color: var(--surface); font-weight: 600; }
.sidebar-link.active > svg { color: currentColor; }
.sidebar-link.active:not(.tree-child):hover { background: var(--brand-hover); }
.sidebar-link.active:not(.tree-child):active { background: var(--brand-pressed); }
.sidebar-link.tree-child.active { background: var(--brand-subtle); color: var(--brand); }
.sidebar-link.has-active-child { color: var(--text); font-weight: 500; }
.tree-chevron { margin-left: auto; }
.sidebar-count { display: inline-block; min-width: 22px; margin-left: auto; padding: 0 5px; border: 1px solid var(--border); border-radius: 4px; background: var(--surface-subtle); font-size: 11px; line-height: 18px; font-weight: 500; text-align: center; color: var(--text-muted); font-variant-numeric: tabular-nums; }
.sidebar-count.count-alert { color: var(--danger); background: #FEF2F2; }
.sidebar-link.active:not(.tree-child) .sidebar-count { border-color: transparent; background: var(--brand-subtle); color: var(--brand-pressed); }
.sidebar-link.active:not(.tree-child) .count-alert { background: var(--surface); color: var(--danger); }
.tree-child.active .sidebar-count { background: var(--surface); color: var(--brand); }
.sidebar-tree { position: relative; padding-left: 14px; }
.sidebar-tree::before { content: ''; position: absolute; left: 17px; top: 2px; bottom: 8px; width: 1px; background: var(--border); }
.tree-child { padding-left: 18px; gap: 8px; }
.tree-child > svg { display: none; }
.sidebar-footer { flex: 0 0 auto; border-top: 1px solid var(--border); padding: 10px 12px; }
.sidebar-footer .sidebar-link { margin: 0; color: var(--text-muted); }
.is-compact .sidebar-brand { padding: 0; justify-content: center; }
.is-compact .sidebar-brand span, .is-compact .sidebar-link-label, .is-compact .sidebar-count, .is-compact .tree-chevron, .is-compact .nav-group-title { display: none; }
.is-compact .sidebar-navigation { padding: 12px 9px; }
.is-compact .nav-group + .nav-group { margin-top: 13px; padding-top: 13px; border-top: 1px solid var(--border); }
.is-compact .sidebar-link { justify-content: center; padding: 0; gap: 0; }
.is-compact .sidebar-tree { padding-left: 0; }
.is-compact .sidebar-tree::before { display: none; }
.is-compact .tree-child > svg { display: block; }
.is-compact .sidebar-footer { padding: 10px 9px; }
.sidebar-tooltip { position: fixed; z-index: 160; transform: translateY(-50%); border: 1px solid var(--border-strong); border-radius: 4px; background: var(--surface); padding: 5px 9px; color: var(--text-body); font-size: 12px; line-height: 18px; white-space: nowrap; pointer-events: none; }
@media (max-width: 760px) {
  .crm-sidebar { width: 234px; transform: translateX(-100%); transition: transform .15s; }
  .crm-sidebar.mobile-open { transform: translateX(0); }
}
@media (prefers-reduced-motion: reduce) { .crm-sidebar { transition: none; } }
</style>
