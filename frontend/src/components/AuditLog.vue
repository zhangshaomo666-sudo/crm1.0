<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from './Icon.vue'
import { displayName, formatDateTime } from '../lib/format'
import { saveDownload } from '../lib/api'

const props = defineProps({ api: { type: Object, required: true }, identity: { type: String, required: true }, canExport: Boolean })
const source = ref(''), action = ref(''), keyword = ref(''), search = ref('')
const offset = ref(0), limit = ref(20), rows = ref([]), total = ref(0)
const loading = ref(false), downloading = ref(false), error = ref(''), exportError = ref('')
let controller, downloadController, version = 0, searchTimer, resetting = false
const page = computed(() => Math.floor(offset.value / limit.value) + 1)
const pages = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))
const filters = computed(() => ({ source: source.value, action: action.value, keyword: search.value }))
const hasFilters = computed(() => Boolean(source.value || action.value || keyword.value || offset.value || limit.value !== 20))
const actionLabels = {
  create_customer: '新建客户', update_customer: '编辑客户', add_followup: '新增跟进',
  change_assignment: '变更分配', update_assignment: '变更分配',
  toggle_dict_item: '字典启停', migrate_dict_item: '字典迁移',
}

function changes(row) {
  if (Array.isArray(row.changes)) return row.changes
  try { const value = JSON.parse(row.changes_json || '[]'); return Array.isArray(value) ? value : [] } catch { return [] }
}
function displayValue(value) {
  if (value === undefined || value === null || value === '') return '未设置'
  if (Array.isArray(value)) return value.length ? value.join('、') : '无'
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}
async function refresh() {
  const current = ++version
  controller?.abort(); controller = new AbortController()
  loading.value = true; error.value = ''; rows.value = []; total.value = 0
  try {
    const data = await props.api.auditLogs({ ...filters.value, offset: offset.value, limit: limit.value }, controller.signal)
    if (current !== version) return
    rows.value = data.items; total.value = data.total
    if (offset.value >= data.total && offset.value > 0) offset.value = 0
  } catch (reason) {
    if (reason.name !== 'AbortError' && current === version) error.value = reason.message || '审计日志加载失败'
  } finally { if (current === version) loading.value = false }
}
async function resetFilters() {
  resetting = true; clearTimeout(searchTimer)
  source.value = ''; action.value = ''; keyword.value = ''; search.value = ''; offset.value = 0; limit.value = 20; exportError.value = ''
  await nextTick(); resetting = false; refresh()
}
async function exportCsv() {
  if (downloading.value) return
  const identity = props.identity
  downloading.value = true; exportError.value = ''; downloadController?.abort(); downloadController = new AbortController()
  try {
    const result = await props.api.exportAuditLogs({ ...filters.value, keyword: keyword.value.trim() }, downloadController.signal)
    if (identity === props.identity && !downloadController.signal.aborted) saveDownload(result)
  } catch (reason) { if (reason.name !== 'AbortError') exportError.value = reason.message || '导出失败' }
  finally { downloading.value = false }
}
watch(keyword, value => { if (resetting) return; clearTimeout(searchTimer); searchTimer = setTimeout(() => { search.value = value.trim() }, 300) })
watch(filters, () => { if (resetting) return; if (offset.value) offset.value = 0; else refresh() })
watch(offset, () => { if (!resetting) refresh() })
watch(limit, () => { if (resetting) return; if (offset.value) offset.value = 0; else refresh() })
watch(() => props.identity, resetFilters)
onMounted(refresh)
onBeforeUnmount(() => { ++version; controller?.abort(); downloadController?.abort(); clearTimeout(searchTimer) })
</script>

<template>
  <section class="data-panel audit-panel" :aria-busy="loading">
    <header class="audit-toolbar">
      <div class="panel-title"><h2>操作记录</h2><span class="record-count">{{ total }} 条</span></div>
      <div class="audit-filters">
        <label class="search-field audit-search"><Icon name="search" :size="16"/><input v-model="keyword" aria-label="审计关键词" placeholder="操作人、客户或摘要"/></label>
        <div class="select-wrap"><select v-model="source" aria-label="审计来源"><option value="">全部来源</option><option value="ai_skill">AI 助理</option><option value="web">Web 端</option></select><Icon name="chevron-down" :size="14"/></div>
        <div class="select-wrap"><select v-model="action" aria-label="审计操作"><option value="">全部操作</option><option v-for="(name, value) in actionLabels" :key="value" :value="value">{{ name }}</option></select><Icon name="chevron-down" :size="14"/></div>
        <button :class="['btn', 'reset-button', { active: hasFilters }]" :disabled="!hasFilters" @click="resetFilters">重置筛选</button>
        <button v-if="canExport" class="btn btn-secondary" :disabled="loading || downloading" @click="exportCsv"><Icon :name="downloading ? 'refresh' : 'file'" :size="16"/>{{ downloading ? '导出中…' : '导出 CSV' }}</button>
        <button class="icon-button refresh-button" aria-label="刷新审计日志" :disabled="loading" @click="refresh"><Icon name="refresh" :size="17" :class="{ spinning: loading }"/></button>
      </div>
    </header>
    <p v-if="exportError" class="export-error" role="alert">{{ exportError }}</p>
    <div v-if="error" class="error-state" role="alert"><Icon name="shield" :size="32"/><h3>审计日志加载失败</h3><p>{{ error }}</p><button class="btn btn-secondary" @click="refresh">重新加载</button></div>
    <template v-else>
      <div class="table-scroll"><table class="audit-table"><thead><tr><th>操作时间</th><th>操作人</th><th>来源</th><th>操作</th><th>操作对象</th><th>摘要 / 变更明细</th></tr></thead><tbody><tr v-for="row in rows" :key="row.id"><td class="audit-time">{{ formatDateTime(row.created_at) }}</td><td>{{ displayName(row.actor_name) || row.actor_id }}</td><td><span :class="['audit-source', row.source === 'ai_skill' ? 'source-ai' : 'source-web']"><Icon :name="row.source === 'ai_skill' ? 'sparkles' : 'layout'" :size="14"/>{{ row.source === 'ai_skill' ? 'AI 助理' : 'Web 端' }}</span></td><td>{{ actionLabels[row.action] || row.action }}</td><td class="audit-target">{{ row.target_name || row.target_id || '--' }}</td><td class="audit-summary"><span>{{ row.summary || '--' }}</span><ul v-if="changes(row).length" class="audit-diffs"><li v-for="(change, index) in changes(row)" :key="index"><b>{{ change.label || change.field }}：</b><span class="diff-old">{{ displayValue(change.old) }}</span><span class="diff-arrow">→</span><span class="diff-new">{{ displayValue(change.new) }}</span></li></ul></td></tr></tbody></table></div>
      <div v-if="loading" class="panel-loading"><span class="loading-spinner"></span>正在加载记录…</div>
      <div v-else-if="!rows.length" class="empty-state"><span class="empty-icon"><Icon name="file" :size="30"/></span><h3>暂无符合条件的操作记录</h3></div>
      <footer class="table-footer"><span>共 <strong>{{ total }}</strong> 条记录</span><div class="pagination"><label>每页 <select v-model.number="limit" aria-label="审计每页数量"><option :value="20">20 条</option><option :value="50">50 条</option><option :value="100">100 条</option></select></label><button class="page-arrow" aria-label="审计上一页" :disabled="offset === 0 || loading" @click="offset = Math.max(0, offset - limit)"><Icon name="chevron-left" :size="16"/></button><span class="page-current">{{ page }}</span><span class="page-total">/ {{ pages }}</span><button class="page-arrow" aria-label="审计下一页" :disabled="offset + limit >= total || loading" @click="offset += limit"><Icon name="chevron-right" :size="16"/></button></div></footer>
    </template>
  </section>
</template>

<style scoped>
.audit-toolbar { min-height: 64px; padding: 14px 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; border-bottom: 1px solid var(--border); }
.audit-filters { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.audit-search { min-width: 210px; max-width: 270px; flex: 1; }
.audit-table { border-collapse: collapse; width: 100%; min-width: 880px; text-align: left; font-size: 14px; }
.audit-table th { font-size: 12px; color: var(--text-muted); font-weight: 500; background: var(--surface-subtle); padding: 10px 12px; border-bottom: 1px solid var(--border); white-space: nowrap; }
.audit-table td { padding: 12px; border-bottom: 1px solid var(--border); line-height: 1.5; color: var(--text-body); vertical-align: top; overflow-wrap: anywhere; }
.audit-table th:first-child, .audit-table td:first-child { padding-left: 16px; }
.audit-table th:last-child, .audit-table td:last-child { padding-right: 16px; }
.audit-table tbody tr:last-child td { border-bottom: 0; }
.audit-table tbody tr:hover { background: var(--surface-hover); }
.audit-table .audit-time { white-space: nowrap; font-variant-numeric: tabular-nums; color: var(--text-muted); }
.audit-target { max-width: 220px; }
.audit-summary { min-width: 290px; max-width: 440px; white-space: pre-wrap; }
.audit-source { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; line-height: 1.4; padding: 2px 6px; border-radius: 4px; white-space: nowrap; border: 1px solid var(--border-strong); background: var(--surface); }
.source-ai { color: var(--brand); background: var(--surface-hover); }
.audit-diffs { list-style: none; margin: 7px 0 0; padding: 7px 9px; background: var(--surface-subtle); border: 1px solid var(--border); border-radius: var(--control-radius); }
.audit-diffs li { margin: 3px 0; font-size: 14px; }
.audit-diffs b { font-weight: 600; color: var(--text); }
.diff-old { color: var(--text-muted); }
.diff-new { color: var(--text); }
.diff-arrow { padding: 0 7px; color: var(--text-faint); }
.export-error { padding: 0 16px 12px; font-size: 14px; color: var(--danger); }
@media (max-width: 600px) {
  .audit-toolbar { padding: 12px; }
  .audit-filters { width: 100%; }
  .audit-filters .select-wrap { flex: 1; }
  .audit-filters select { min-width: 0; width: 100%; }
  .audit-table td { padding-block: 10px; }
  .audit-search { max-width: none; min-width: 100%; width: 100%; }
}
</style>
