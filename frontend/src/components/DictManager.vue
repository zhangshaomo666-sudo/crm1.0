<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Icon from './Icon.vue'

const props = defineProps({
  api: { type: Object, required: true },
})
const emit = defineEmits(['close', 'updated'])

const dialog = ref(null)
const dictGroups = ref([])
const activeType = ref('')
const loading = ref(false)
const error = ref('')
const notice = ref('')
const busyKey = ref('')
const migratingKey = ref('')
const targetCode = ref('')
let requestVersion = 0
let disposed = false

onBeforeUnmount(() => {
  disposed = true
  requestVersion += 1
  document.removeEventListener('keydown', onKeydown)
})

const currentGroup = computed(() => dictGroups.value.find(group => group.dict_type === activeType.value) || dictGroups.value[0] || null)
const currentItems = computed(() => currentGroup.value?.items || [])

function rowKey(row) {
  return `${row.dict_type}:${row.code}`
}

function migrationTargets(row) {
  return currentItems.value.filter(item => item.enabled && item.code !== row.code)
}

async function load() {
  const version = ++requestVersion
  loading.value = true
  error.value = ''
  try {
    const data = await props.api.adminDicts()
    if (disposed || version !== requestVersion) return
    dictGroups.value = Array.isArray(data?.dicts) ? data.dicts : []
    if (!dictGroups.value.some(group => group.dict_type === activeType.value)) {
      activeType.value = dictGroups.value[0]?.dict_type || ''
    }
  } catch (cause) {
    if (disposed || version !== requestVersion) return
    error.value = cause?.message || '字典列表加载失败，请重试'
  } finally {
    if (!disposed && version === requestVersion) loading.value = false
  }
}

async function toggleItem(row) {
  if (busyKey.value) return
  if (row.enabled && row.protected_reason) return
  const key = rowKey(row)
  busyKey.value = key
  error.value = ''
  notice.value = ''
  try {
    const nextEnabled = !row.enabled
    await props.api.toggleDictStatus(row.dict_type, row.code, nextEnabled)
    if (disposed) return
    const msg = `已${nextEnabled ? '启用' : '停用'}字典项「${row.name}」`
    notice.value = msg
    await load()
    emit('updated', msg)
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '状态切换失败，请重试'
  } finally {
    if (!disposed) busyKey.value = ''
  }
}

function startMigrate(row) {
  const targets = migrationTargets(row)
  if (!targets.length) return
  migratingKey.value = rowKey(row)
  targetCode.value = targets[0].code
  error.value = ''
}

function cancelMigrate() {
  migratingKey.value = ''
  targetCode.value = ''
}

async function confirmMigrate(row) {
  if (busyKey.value || !targetCode.value) return
  const key = rowKey(row)
  busyKey.value = key
  error.value = ''
  notice.value = ''
  try {
    const result = await props.api.migrateDictItem({
      dict_type: row.dict_type,
      source_code: row.code,
      target_code: targetCode.value,
    })
    if (disposed) return
    const msg = `已将 ${result.affected_count} 位客户的「${result.source_name}」迁移至「${result.target_name}」`
    migratingKey.value = ''
    targetCode.value = ''
    notice.value = msg
    await load()
    emit('updated', msg)
  } catch (cause) {
    if (!disposed) error.value = cause?.message || '批量迁移失败，请重试'
  } finally {
    if (!disposed) busyKey.value = ''
  }
}

function onKeydown(event) {
  if (event.key === 'Escape' && !busyKey.value) {
    event.preventDefault()
    emit('close')
  }
}

watch(activeType, () => { cancelMigrate(); error.value = '' })
onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  dialog.value?.focus()
  load()
})
</script>

<template>
  <Teleport to="body">
    <div class="modal-mask" @click.self="!busyKey && emit('close')">
      <section ref="dialog" class="modal dict-modal" role="dialog" aria-modal="true" aria-labelledby="dict-manager-title" tabindex="-1">
        <header class="modal-header">
          <div class="dict-heading">
            <h2 id="dict-manager-title">字典治理</h2>
            <p class="dict-subtitle">仅支持软启停（禁止物理删除）；核心联动项与唯一启用项受保护；有引用项可批量迁移至同字典启用项。</p>
          </div>
          <button type="button" class="icon-button" aria-label="关闭字典治理" :disabled="Boolean(busyKey)" @click="emit('close')">
            <Icon name="x" :size="18" />
          </button>
        </header>

        <div class="dict-body">
          <div class="dict-toolbar">
            <div class="workspace-tabs" role="tablist" aria-label="字典分类">
              <button
                v-for="group in dictGroups"
                :key="group.dict_type"
                type="button"
                role="tab"
                :aria-selected="currentGroup?.dict_type === group.dict_type"
                :disabled="Boolean(busyKey)"
                @click="activeType = group.dict_type"
              >
                {{ group.label }}
              </button>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" :disabled="loading || Boolean(busyKey)" @click="load">
              <Icon name="refresh" :size="14" :class="{ spinning: loading }" />刷新
            </button>
          </div>

          <p v-if="error" class="dict-alert is-error" role="alert">{{ error }}</p>
          <p v-if="notice" class="dict-alert is-success" role="status">{{ notice }}</p>

          <div v-if="loading && !dictGroups.length" class="panel-loading"><span class="loading-spinner"></span>正在加载字典配置…</div>
          <div v-else class="dict-table-wrap">
            <table class="dict-table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>代码</th>
                  <th>状态</th>
                  <th class="align-right">全库引用</th>
                  <th class="align-right">操作</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="row in currentItems" :key="rowKey(row)">
                  <tr :class="{ 'is-disabled-row': !row.enabled }">
                    <td>
                      <strong>{{ row.name }}</strong>
                      <small v-if="row.protected_reason" class="protected-note">{{ row.protected_reason }}</small>
                    </td>
                    <td class="mono">{{ row.code }}</td>
                    <td>
                      <span class="dict-status" :class="row.enabled ? 'is-enabled' : 'is-disabled'">
                        {{ row.enabled ? '启用中' : '已停用' }}
                      </span>
                    </td>
                    <td class="align-right numeric">{{ row.reference_count }} 位</td>
                    <td class="align-right nowrap">
                      <div class="dict-actions">
                        <button
                          type="button"
                          class="link-action"
                          :disabled="Boolean(busyKey) || Boolean(row.enabled && row.protected_reason)"
                          :title="row.enabled && row.protected_reason ? row.protected_reason : (row.enabled ? '软停用该选项' : '重新启用该选项')"
                          @click="toggleItem(row)"
                        >
                          {{ busyKey === rowKey(row) ? '处理中…' : row.enabled ? '停用' : '启用' }}
                        </button>
                        <button
                          v-if="row.reference_count > 0"
                          type="button"
                          class="link-action"
                          :disabled="Boolean(busyKey) || !migrationTargets(row).length"
                          :title="migrationTargets(row).length ? '将该选项引用的客户批量迁移到其他启用项' : '同字典下暂无其他启用项可迁移'"
                          @click="migratingKey === rowKey(row) ? cancelMigrate() : startMigrate(row)"
                        >
                          {{ migratingKey === rowKey(row) ? '收起迁移' : '批量迁移' }}
                        </button>
                      </div>
                    </td>
                  </tr>
                  <tr v-if="migratingKey === rowKey(row)" class="migrate-row">
                    <td colspan="5">
                      <div class="migrate-bar">
                        <span>将 {{ row.reference_count }} 位引用「{{ row.name }}」的客户批量迁移至：</span>
                        <select v-model="targetCode" aria-label="迁移目标选项" :disabled="Boolean(busyKey)">
                          <option v-for="target in migrationTargets(row)" :key="target.code" :value="target.code">
                            {{ target.name }}（{{ target.code }}）
                          </option>
                        </select>
                        <button type="button" class="btn btn-primary btn-sm" :disabled="!targetCode || Boolean(busyKey)" @click="confirmMigrate(row)">
                          {{ busyKey === rowKey(row) ? '迁移中…' : '确认迁移' }}
                        </button>
                        <button type="button" class="btn btn-secondary btn-sm" :disabled="Boolean(busyKey)" @click="cancelMigrate">取消</button>
                      </div>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
        </div>

        <footer class="dict-footer">
          <span class="dict-footnote">统计范围覆盖全库所有板块与阶段；变更自动写入审计日志。</span>
          <button type="button" class="btn btn-secondary" :disabled="Boolean(busyKey)" @click="emit('close')">关闭</button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.dict-modal { width: min(780px, 94vw); display: flex; flex-direction: column; overflow: hidden; }
.dict-heading { min-width: 0; }
.dict-subtitle { margin-top: 3px; font-size: 12px; color: var(--text-muted); line-height: 1.5; }
.dict-body { padding: 16px 20px; display: flex; flex-direction: column; gap: 12px; min-height: 0; overflow: auto; }
.dict-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.dict-alert { padding: 8px 12px; border-radius: var(--control-radius); font-size: 12px; line-height: 1.5; }
.dict-alert.is-error { background: #FEF2F2; color: var(--danger); border: 1px solid #FECACA; }
.dict-alert.is-success { background: #ECFDF5; color: #065F46; border: 1px solid #A7F3D0; }
.dict-table-wrap { border: 1px solid var(--border); border-radius: var(--control-radius); max-height: 52vh; overflow: auto; }
.dict-table { width: 100%; border-collapse: collapse; font-size: 13px; text-align: left; }
.dict-table th { background: var(--surface-subtle); color: var(--text-muted); font-size: 12px; font-weight: 500; padding: 8px 12px; border-bottom: 1px solid var(--border); white-space: nowrap; }
.dict-table td { padding: 9px 12px; border-bottom: 1px solid var(--border); vertical-align: middle; color: var(--text-body); }
.dict-table tbody tr:last-child td { border-bottom: 0; }
.is-disabled-row td { color: var(--text-faint); }
.protected-note { display: block; font-size: 11px; color: var(--text-muted); font-weight: 400; margin-top: 2px; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: var(--text-muted); }
.align-right { text-align: right; }
.nowrap { white-space: nowrap; }
.numeric { font-variant-numeric: tabular-nums; }
.dict-status { font-size: 12px; font-weight: 500; }
.dict-status.is-enabled { color: var(--success); }
.dict-status.is-disabled { color: var(--text-faint); }
.dict-actions { display: inline-flex; align-items: center; gap: 10px; }
.link-action { border: 0; background: transparent; color: var(--brand); font-size: 12px; font-weight: 500; padding: 2px 4px; border-radius: 4px; }
.link-action:hover:not(:disabled) { background: var(--brand-subtle); }
.migrate-row > td { background: var(--surface-hover); padding: 10px 12px; }
.migrate-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; }
.migrate-bar select { height: 30px; padding: 0 8px; border: 1px solid var(--border-strong); border-radius: var(--control-radius); background: var(--surface); font-size: 12px; }
.btn-sm { height: 30px; min-height: 30px; padding: 0 10px; font-size: 12px; }
.dict-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 12px 20px; border-top: 1px solid var(--border); background: var(--surface-subtle); }
.dict-footnote { font-size: 12px; color: var(--text-muted); }
</style>
