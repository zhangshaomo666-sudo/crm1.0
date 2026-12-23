<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { STAGES, PRIORITIES, TYPES, CHANNELS, displayName } from '../lib/format.js'
import Icon from './Icon.vue'

const props = defineProps({
  initial: { type: Object, default: null },
  mode: { type: String, default: 'create' },
  actor: { type: Object, default: null },
  users: { type: Array, default: () => [] },
  departments: { type: Array, default: () => [] },
  api: { type: Object, required: true },
  saving: Boolean,
  error: { type: String, default: '' },
})
const emit = defineEmits(['submit', 'cancel'])
const form = reactive({})
const validation = reactive({ message: '' })
const duplicate = ref(null)
const duplicateError = ref('')
const checking = ref(false)
const validatingSubmit = ref(false)
const pendingPayload = ref(null)
let duplicateTimer, duplicateController, duplicateVersion = 0, mounted = true
const prefix = computed(() => `customer-${props.mode}`)
const isCreate = computed(() => props.mode === 'create')
const allowAmount = computed(() => ['company_leader', 'department_manager', 'salesperson'].includes(props.actor?.role))
const chooseOwner = computed(() => isCreate.value && ['company_leader', 'department_manager'].includes(props.actor?.role))
const departmentIds = computed(() => {
  const ids = new Set([props.actor?.department_id])
  let changed = true
  while (changed) {
    changed = false
    for (const item of props.departments) if (ids.has(item.parent_id) && !ids.has(item.department_id)) { ids.add(item.department_id); changed = true }
  }
  return ids
})
const owners = computed(() => props.users.filter(user => user.is_active !== false
  && (user.user_id === props.actor?.user_id || ['salesperson', 'department_manager'].includes(user.role))
  && (props.actor?.role !== 'department_manager' || departmentIds.value.has(user.department_id))))
const supportUsers = computed(() => props.users.filter(user => user.is_active !== false && user.role === 'presales_support'))
const ownerName = computed(() => displayName(props.users.find(user => user.user_id === form.owner_id)?.name || props.actor?.name) || '--')

function resetForm() {
  const record = props.initial || {}
  Object.assign(form, {
    customer_name: record.customer_name || '',
    customer_type: record.customer_type || '项目',
    contact_name: record.contact_name || '',
    contact_info: record.contact_info || '',
    source_channel: record.source_channel || '推荐',
    stage: record.stage || '初次接触',
    priority: record.priority || '中',
    estimated_amount: record.estimated_amount ?? '',
    start_date: record.start_date || new Date().toISOString().slice(0, 10),
    owner_id: record.owner_id || props.actor?.user_id || '',
    next_followup_at: record.next_followup_at || '',
    need_support: Boolean(record.need_support),
    support_detail: record.support_detail || '',
    support_assignee_id: record.support_assignee_id || '',
    remark: record.remark || '',
  })
  validation.message = ''
  duplicate.value = null; duplicateError.value = ''; pendingPayload.value = null
}

watch(() => [props.initial, props.mode, props.actor?.user_id], resetForm, { immediate: true })

const duplicateFieldsChanged = computed(() => isCreate.value || form.customer_name?.trim() !== props.initial?.customer_name?.trim() || form.contact_info?.trim() !== props.initial?.contact_info?.trim())
const hasDuplicate = computed(() => Boolean(duplicate.value?.items?.length || duplicate.value?.has_hidden_match))

async function checkDuplicate() {
  clearTimeout(duplicateTimer)
  duplicateController?.abort()
  const version = ++duplicateVersion
  duplicateController = new AbortController()
  duplicateError.value = ''
  if (!duplicateFieldsChanged.value || (!form.customer_name?.trim() && !form.contact_info?.trim())) {
    duplicate.value = null; checking.value = false
    return null
  }
  checking.value = true
  try {
    const result = await props.api.checkDuplicate({
      name: form.customer_name?.trim() || undefined,
      phone: form.contact_info?.trim() || undefined,
      exclude_id: isCreate.value ? undefined : props.initial?.customer_id,
    }, duplicateController.signal)
    if (version !== duplicateVersion || !mounted) throw new DOMException('Check cancelled', 'AbortError')
    duplicate.value = result
    return result
  } catch (error) {
    if (error.name !== 'AbortError' && version === duplicateVersion) {
      duplicate.value = null
      duplicateError.value = error.message || '查重失败，请重试'
    }
    throw error
  } finally { if (version === duplicateVersion) checking.value = false }
}

watch(() => [form.customer_name, form.contact_info, props.actor?.user_id], () => {
  pendingPayload.value = null
  duplicateController?.abort(); ++duplicateVersion; clearTimeout(duplicateTimer)
  duplicate.value = null; duplicateError.value = ''; checking.value = false
  duplicateTimer = setTimeout(() => { checkDuplicate().catch(() => {}) }, 300)
})
onBeforeUnmount(() => { mounted = false; clearTimeout(duplicateTimer); duplicateController?.abort(); ++duplicateVersion })

async function submit() {
  if (props.saving || validatingSubmit.value || pendingPayload.value) return
  validation.message = ''
  if (!form.customer_name.trim() || !form.contact_name.trim() || !form.contact_info.trim()) {
    validation.message = '请填写客户名称、联系人及联系方式。'
    return
  }
  if (form.need_support && (!form.support_assignee_id || !form.support_detail.trim())) {
    validation.message = '请选择支持人员，并填写支持事项。'
    return
  }
  const payload = {
    customer_name: form.customer_name.trim(),
    customer_type: form.customer_type,
    contact_name: form.contact_name.trim(),
    contact_info: form.contact_info.trim(),
    source_channel: form.source_channel,
    stage: form.stage,
    priority: form.priority,
    start_date: form.start_date,
    next_followup_at: form.next_followup_at || null,
    need_support: form.need_support,
    support_detail: form.need_support ? form.support_detail.trim() : null,
    support_assignee_id: form.need_support ? form.support_assignee_id : null,
    remark: form.remark.trim() || null,
  }
  if (isCreate.value) payload.owner_id = form.owner_id || props.actor?.user_id
  if (allowAmount.value) {
    if (form.estimated_amount !== '' && (!Number.isFinite(Number(form.estimated_amount)) || Number(form.estimated_amount) <= 0)) {
      validation.message = '预计金额需大于 0，未确定时请留空。'
      return
    }
    payload.estimated_amount = form.estimated_amount === '' ? null : String(form.estimated_amount)
  }
  validatingSubmit.value = true
  try {
    const result = await checkDuplicate()
    if (!mounted) return
    if (result?.items?.length || result?.has_hidden_match) pendingPayload.value = payload
    else emit('submit', payload)
  } catch { /* Keep the form open; never save without the requested check. */ }
  finally { validatingSubmit.value = false }
}

function confirmDuplicate() {
  if (!pendingPayload.value || props.saving) return
  const payload = pendingPayload.value
  pendingPayload.value = null
  emit('submit', payload)
}
</script>

<template>
  <form class="customer-form" @submit.prevent="submit">
    <fieldset :disabled="saving || validatingSubmit || Boolean(pendingPayload)">
      <div class="form-section-label"><span></span>基本资料</div>
      <div class="form-grid">
        <div class="field span-2">
          <label :for="`${prefix}-name`">客户名称 <span class="required">*</span></label>
          <input :id="`${prefix}-name`" v-model="form.customer_name" maxlength="200" required placeholder="公司、机构或个人名称" autocomplete="organization" />
        </div>
        <div class="field">
          <label :for="`${prefix}-type`">客户类型</label>
          <select :id="`${prefix}-type`" v-model="form.customer_type"><option v-for="type in TYPES" :key="type">{{ type }}</option></select>
        </div>
        <div class="field">
          <label :for="`${prefix}-source`">获得渠道</label>
          <select :id="`${prefix}-source`" v-model="form.source_channel"><option v-for="source in CHANNELS" :key="source">{{ source }}</option></select>
        </div>
        <div class="field">
          <label :for="`${prefix}-contact`">联系人 <span class="required">*</span></label>
          <input :id="`${prefix}-contact`" v-model="form.contact_name" maxlength="100" required placeholder="姓名 / 职务" autocomplete="name" />
        </div>
        <div class="field">
          <label :for="`${prefix}-phone`">联系方式 <span class="required">*</span></label>
          <input :id="`${prefix}-phone`" v-model="form.contact_info" maxlength="200" required placeholder="电话、微信或邮箱" autocomplete="off" />
        </div>
        <div class="field">
          <label :for="`${prefix}-owner`">负责人</label>
          <select v-if="chooseOwner" :id="`${prefix}-owner`" v-model="form.owner_id" required>
            <option v-for="user in owners" :key="user.user_id" :value="user.user_id">{{ displayName(user.name) }}</option>
          </select>
          <input v-else :id="`${prefix}-owner`" :value="ownerName" readonly aria-readonly="true" class="readonly-input" />
        </div>
        <div class="field">
          <label :for="`${prefix}-start`">建档日期</label>
          <input :id="`${prefix}-start`" v-model="form.start_date" type="date" required />
        </div>
      </div>

      <div class="form-section-label second-section"><span></span>商机进展</div>
      <div class="form-grid">
        <div class="field">
          <label :for="`${prefix}-stage`">客户阶段</label>
          <select :id="`${prefix}-stage`" v-model="form.stage"><option v-for="stage in STAGES" :key="stage">{{ stage }}</option></select>
        </div>
        <div class="field">
          <label :for="`${prefix}-priority`">优先级</label>
          <select :id="`${prefix}-priority`" v-model="form.priority"><option v-for="priority in PRIORITIES" :key="priority" :value="priority">{{ priority }}优先级</option></select>
        </div>
        <div v-if="allowAmount" class="field">
          <label :for="`${prefix}-amount`">预计金额 <span class="unit">万元</span></label>
          <input :id="`${prefix}-amount`" v-model="form.estimated_amount" type="number" min="0.01" step="0.01" max="999999999999.99" placeholder="未确定可留空" />
        </div>
        <div class="field" :class="{ 'span-2': !allowAmount }">
          <label :for="`${prefix}-next`">下次跟进</label>
          <input :id="`${prefix}-next`" v-model="form.next_followup_at" type="date" />
        </div>
        <div class="field span-2">
          <label :for="`${prefix}-remark`">备注</label>
          <textarea :id="`${prefix}-remark`" v-model="form.remark" rows="2" maxlength="5000" placeholder="长期注意事项（选填）"></textarea>
        </div>
      </div>

      <section class="support-fields" :class="{ active: form.need_support }">
        <label class="support-toggle" :for="`${prefix}-support`">
          <input :id="`${prefix}-support`" v-model="form.need_support" type="checkbox" />
          <Icon name="support" :size="18" />
          <span>需要技术支持</span>
        </label>
        <div v-if="form.need_support" class="form-grid support-details">
          <div class="field span-2">
            <label :for="`${prefix}-assignee`">支持人员 <span class="required">*</span></label>
            <select :id="`${prefix}-assignee`" v-model="form.support_assignee_id" required>
              <option value="" disabled>选择支持人员</option>
              <option v-for="user in supportUsers" :key="user.user_id" :value="user.user_id">{{ displayName(user.name) }}</option>
            </select>
          </div>
          <div class="field span-2">
            <label :for="`${prefix}-support-detail`">支持事项 <span class="required">*</span></label>
            <textarea :id="`${prefix}-support-detail`" v-model="form.support_detail" rows="2" maxlength="5000" required placeholder="具体需求、待解决问题"></textarea>
          </div>
        </div>
      </section>
    </fieldset>
    <p v-if="checking && !hasDuplicate" class="duplicate-progress" role="status">正在检查重复客户…</p>
    <section v-if="hasDuplicate" class="duplicate-warning" role="alert" aria-label="重复客户提醒">
      <div class="duplicate-title"><Icon name="alert" :size="18"/><strong>检测到疑似重复客户</strong></div>
      <ul v-if="duplicate.items?.length" class="duplicate-list"><li v-for="item in duplicate.items" :key="item.id"><strong>{{ item.name }}</strong><span>{{ item.phone || '--' }} · {{ displayName(item.owner_name) || '--' }} · {{ item.stage }}</span><small>{{ item.match_fields?.map(field => ({name: '名称重复', phone: '电话重复', customer_name: '名称重复', contact_info: '电话重复'}[field] || field)).join(' / ') }}</small></li></ul>
      <p v-if="duplicate.has_hidden_match">检测到疑似同名/同号客户，位于其他权限范围，建议联系主管确认。</p>
      <div v-if="pendingPayload" class="duplicate-actions"><button type="button" class="btn btn-secondary" :disabled="saving" @click="pendingPayload = null">取消</button><button type="button" class="btn btn-warning" :disabled="saving" @click="confirmDuplicate">{{ isCreate ? '仍要继续创建' : '仍要保存' }}</button></div>
    </section>
    <p v-if="validation.message || duplicateError || error" class="form-alert" role="alert"><Icon name="alert" :size="17" />{{ validation.message || duplicateError || error }}</p>
    <div class="form-actions">
      <button type="button" class="btn btn-secondary" :disabled="saving || validatingSubmit" @click="emit('cancel')">取消</button>
      <button type="submit" class="btn btn-primary" :disabled="saving || validatingSubmit || Boolean(pendingPayload)"><Icon :name="saving || validatingSubmit ? 'refresh' : 'check'" :size="17" />{{ saving ? '保存中…' : validatingSubmit ? '校验中…' : (isCreate ? '创建客户' : '保存修改') }}</button>
    </div>
  </form>
</template>

<style scoped>
.customer-form { color: #282334; }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
.form-section-label { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 650; margin: 0 0 17px; }
.form-section-label > span { height: 14px; width: 3px; border-radius: 3px; background: #7e22ce; }
.second-section { margin-top: 25px; }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 17px 18px; }
.span-2 { grid-column: 1 / -1; }
.field { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.field label { font-size: 14px; font-weight: 550; line-height: 1.5; color: #50475c; }
.required { color: #b42343; margin-left: 2px; }
.unit { color: #958b9f; font-size: 12px; font-weight: 400; margin-left: 4px; }
.field input, .field select, .field textarea { box-sizing: border-box; width: 100%; min-height: 42px; font: inherit; font-size: 14px; line-height: 1.55; border: 1px solid #e5dfeb; background: white; border-radius: 8px; padding: 10px 12px; color: #2b2635; outline: none; transition: border-color .15s, box-shadow .15s; }
.field input::placeholder, .field textarea::placeholder { color: #a19aa9; }
.field textarea { resize: vertical; min-height: 75px; }
.field input:focus, .field select:focus, .field textarea:focus { border-color: #a873d2; box-shadow: 0 0 0 3px #f3e9fc; }
.field .readonly-input { background: #f8f7fa; color: #817789; }
.support-fields { margin-top: 24px; padding: 15px; border: 1px solid #eae4f0; border-radius: 10px; background: #fbfafc; }
.support-fields.active { background: #fbf8ff; border-color: #ddc5ef; }
.support-toggle { display: flex; align-items: center; gap: 9px; font-size: 14px; font-weight: 550; color: #665276; cursor: pointer; }
.support-toggle input { width: 16px; height: 16px; accent-color: #7e22ce; margin: 0 1px 0 0; }
.support-details { margin-top: 16px; }
.form-actions { display: flex; justify-content: flex-end; align-items: center; gap: 10px; margin-top: 25px; padding-top: 20px; border-top: 1px solid #eee9f3; }
.form-actions .btn { min-height: 42px; }
.form-alert { display: flex; align-items: flex-start; gap: 7px; padding: 11px 13px; background: #fff4f4; color: #b42343; font-size: 14px; line-height: 1.6; border-radius: 8px; margin: 16px 0 0; }
.duplicate-progress{font-size:12px;color:#9d88aa;margin:14px 0 0}.duplicate-warning{background:#fff9eb;border:1px solid #edd5a4;border-radius:10px;padding:15px;margin-top:18px;font-size:14px;color:#8a621a;line-height:1.7}.duplicate-title{display:flex;align-items:center;gap:8px}.duplicate-title strong{font-weight:600}.duplicate-warning p{margin:10px 0 0}.duplicate-list{margin:10px 0 0;padding:0;list-style:none}.duplicate-list li{padding:8px 0;border-top:1px solid #f0e1c4;display:flex;flex-direction:column;gap:2px}.duplicate-list small{font-size:12px;color:#a27b36}.duplicate-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:13px}.btn-warning{background:#b07d20;color:white}.btn-warning:hover:not(:disabled){background:#936518}
@media (max-width: 540px) { .form-grid { grid-template-columns: 1fr; } .span-2 { grid-column: 1; } }
</style>
