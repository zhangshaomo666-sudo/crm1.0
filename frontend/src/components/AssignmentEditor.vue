<script setup>
import { computed, ref, watch } from 'vue'
import Icon from './Icon.vue'
import { userName } from '../lib/format'

const props = defineProps({ customer: Object, actor: Object, users: Array, departments: Array, saving: Boolean })
const emit = defineEmits(['submit'])
const editing = ref(false)
const owner = ref('')
const collaborators = ref([])
const allowed = computed(() => Boolean(props.customer?.permissions?.can_assign ?? ['decision_maker', 'company_leader', 'department_manager', 'system_admin'].includes(props.actor?.role)))
const scope = computed(() => {
  const ids = new Set([props.actor?.department_id])
  let changed = true
  while (changed) {
    changed = false
    for (const item of props.departments || []) if (ids.has(item.parent_id) && !ids.has(item.department_id)) { ids.add(item.department_id); changed = true }
  }
  return ids
})
const candidates = computed(() => (props.users || []).filter(user => ['salesperson', 'department_manager', 'company_leader'].includes(user.role)
  && (props.actor?.role !== 'department_manager' || scope.value.has(user.department_id))))
const collaboratorOptions = computed(() => candidates.value.filter(user => user.user_id !== owner.value))
const name = id => userName(props.users, id)
const dirty = computed(() => owner.value !== props.customer?.owner_id || [...collaborators.value].sort().join(',') !== [...(props.customer?.collaborator_ids || [])].sort().join(','))
watch(() => props.customer, customer => {
  owner.value = customer?.owner_id || ''
  collaborators.value = [...(customer?.collaborator_ids || [])]
  editing.value = false
}, { immediate: true })
watch(owner, value => { collaborators.value = collaborators.value.filter(id => id !== value) })
function submit() {
  if (!allowed.value || props.saving || !owner.value) return
  emit('submit', { owner_id: owner.value, collaborator_ids: collaborators.value.filter(id => id !== owner.value) })
}
</script>

<template>
  <section class="assignment-section">
    <div class="assignment-heading"><h3>负责人 / 协作人</h3><button class="btn assignment-toggle" :disabled="!allowed || saving" :title="allowed ? '配置负责人及协作人' : '只读'" @click="editing = !editing"><Icon :name="allowed ? 'users' : 'lock'" :size="15"/>{{ editing ? '收起配置' : allowed ? '配置人员' : '只读' }}</button></div>
    <form v-if="editing && allowed" class="assignment-form" @submit.prevent="submit">
      <fieldset :disabled="saving"><div class="field"><label for="assignment-owner">客户负责人</label><select id="assignment-owner" v-model="owner" required><option v-if="owner && !candidates.some(user => user.user_id === owner)" :value="owner" disabled>{{ name(owner) }}（请选择业务负责人）</option><option v-for="user in candidates" :key="user.user_id" :value="user.user_id">{{ name(user.user_id) }}</option></select></div>
      <div class="field"><span class="assignment-label">协作人</span><div class="collaborator-options"><label v-for="user in collaboratorOptions" :key="user.user_id"><input v-model="collaborators" type="checkbox" :value="user.user_id"/>{{ name(user.user_id) }}</label><span v-if="!collaboratorOptions.length" class="muted">暂无可选协作人</span></div></div></fieldset>
      <div class="assignment-actions"><button class="btn btn-secondary" type="button" :disabled="saving" @click="editing = false">取消</button><button class="btn btn-primary" :disabled="saving || !dirty">{{ saving ? '保存中…' : '保存分配' }}</button></div>
    </form>
    <dl v-else class="assignment-read"><div><dt>负责人</dt><dd>{{ name(customer?.owner_id) }}</dd></div><div><dt>协作人</dt><dd>{{ customer?.collaborator_ids?.map(name).join('、') || '未配置' }}</dd></div></dl>
  </section>
</template>

<style scoped>
.assignment-section { padding: 16px 0; border-bottom: 1px solid var(--border); }
.assignment-heading { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; gap: 12px; }
.assignment-heading h3 { font-size: 14px; font-weight: 600; color: var(--text); }
.assignment-toggle { font-size: 14px; min-height: 32px; padding: 5px 9px; background: var(--surface); color: var(--text-body); border: 1px solid var(--border-strong); }
.assignment-toggle:hover:not(:disabled) { background: var(--surface-hover); border-color: var(--border-strong); }
.assignment-read { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 20px; margin: 0; }
.assignment-read > div { display: grid; grid-template-columns: 76px minmax(0, 1fr); min-width: 0; }
.assignment-read dt { font-size: 12px; line-height: 22px; color: var(--text-muted); }
.assignment-read dd { font-size: 14px; line-height: 22px; margin: 0; color: var(--text-body); overflow-wrap: anywhere; }
.assignment-form fieldset { padding: 0; border: 0; display: grid; gap: 12px; margin: 0; min-width: 0; }
.assignment-form .field { gap: 5px; }
.assignment-label { font-size: 14px; color: var(--text-body); font-weight: 500; }
.collaborator-options { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; border: 1px solid var(--border); border-radius: var(--radius); padding: 10px 12px; }
.collaborator-options label { display: flex; align-items: center; gap: 8px; font-size: 14px; color: var(--text-body); }
.collaborator-options input { width: 15px; height: 15px; accent-color: var(--brand); flex-shrink: 0; margin: 0; }
.assignment-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
@media (max-width: 540px) { .assignment-read { gap: 12px; } .assignment-read > div { grid-template-columns: 1fr; gap: 2px; } }
</style>
