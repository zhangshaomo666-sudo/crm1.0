<script setup>
import { computed, ref, watch } from 'vue'
import Icon from './Icon.vue'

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
const name = id => props.users?.find(user => user.user_id === id)?.name.replace('（演示）', '') || id || '--'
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
    <div class="assignment-heading"><h3>负责人 / 协作人</h3><button class="btn assignment-toggle" :disabled="!allowed || saving" :title="allowed ? '配置负责人及协作人' : '当前身份仅可查看分配'" @click="editing = !editing"><Icon :name="allowed ? 'users' : 'lock'" :size="15"/>{{ editing ? '收起配置' : allowed ? '配置人员' : '只读' }}</button></div>
    <form v-if="editing && allowed" class="assignment-form" @submit.prevent="submit">
      <fieldset :disabled="saving"><div class="field"><label for="assignment-owner">客户负责人</label><select id="assignment-owner" v-model="owner" required><option v-if="owner && !candidates.some(user => user.user_id === owner)" :value="owner" disabled>{{ name(owner) }}（请选择业务负责人）</option><option v-for="user in candidates" :key="user.user_id" :value="user.user_id">{{ name(user.user_id) }}</option></select></div>
      <div class="field"><span class="assignment-label">协作人</span><div class="collaborator-options"><label v-for="user in collaboratorOptions" :key="user.user_id"><input v-model="collaborators" type="checkbox" :value="user.user_id"/>{{ name(user.user_id) }}</label><span v-if="!collaboratorOptions.length" class="muted">暂无可选协作人</span></div></div></fieldset>
      <div class="assignment-actions"><button class="btn btn-secondary" type="button" :disabled="saving" @click="editing = false">取消</button><button class="btn btn-primary" :disabled="saving || !dirty">{{ saving ? '保存中…' : '保存分配' }}</button></div>
    </form>
    <dl v-else class="assignment-read"><div><dt>负责人</dt><dd>{{ name(customer?.owner_id) }}</dd></div><div><dt>协作人</dt><dd>{{ customer?.collaborator_ids?.map(name).join('、') || '未配置' }}</dd></div></dl>
  </section>
</template>

<style scoped>
.assignment-section{padding:24px 0;border-bottom:1px solid #eee8f4}.assignment-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;gap:12px}.assignment-heading h3{font-size:16px;font-weight:650}.assignment-toggle{font-size:14px;min-height:32px;padding:6px 9px;background:transparent;color:#7e22ce}.assignment-read{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin:0}.assignment-read dt{font-size:12px;color:#9c90a5;margin-bottom:7px}.assignment-read dd{font-size:14px;line-height:1.7;margin:0;color:#4e4359}.assignment-form fieldset{padding:0;border:0;display:grid;gap:16px;margin:0}.assignment-label{font-size:14px;color:#897994}.collaborator-options{display:grid;grid-template-columns:1fr 1fr;gap:10px;border:1px solid #e7ddec;border-radius:8px;padding:13px}.collaborator-options label{display:flex;align-items:center;gap:8px;font-size:14px;color:#655272}.collaborator-options input{width:16px;height:16px;accent-color:#7e22ce}.assignment-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:18px}
</style>
