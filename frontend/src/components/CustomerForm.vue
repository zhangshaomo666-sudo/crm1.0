<script setup>
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { displayName, formatAmount, formatDateTime, identityLabel } from '../lib/format.js'
import { dictionary, formatDecimalWithCommas, roleAllows, scaleDecimal, stageOptions, stageStatuses, useProduct } from '../lib/product'
import Icon from './Icon.vue'
import MultiSelect from './MultiSelect.vue'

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
const product = useProduct()
const features = computed(() => product.value.features)
const entity = computed(() => product.value.branding.entity_label)
const stages = computed(() => stageOptions(product.value))
const types = computed(() => dictionary(product.value, 'customer_type'))
const priorities = computed(() => dictionary(product.value, 'priority'))
const channels = computed(() => dictionary(product.value, 'source_channel'))
const tags = computed(() => dictionary(product.value, 'high_priority_tag'))
const disabledCustomerType = computed(() => form.customer_type && !types.value.some(item => item.name === form.customer_type) ? form.customer_type : '')
const disabledPriority = computed(() => form.priority && !priorities.value.some(item => item.name === form.priority) ? form.priority : '')
const disabledChannel = computed(() => form.source_channel && !channels.value.some(item => item.name === form.source_channel) ? form.source_channel : '')
const tagSelectOptions = computed(() => {
  const enabledNames = new Set(tags.value.map(tag => tag.name))
  const list = tags.value.map(tag => ({ value: tag.name, label: tag.name }))
  for (const selected of form.high_priority_tags || []) {
    if (!enabledNames.has(selected)) {
      list.push({ value: selected, label: `${selected}（已停用）` })
    }
  }
  return list
})
const linkage = computed(() => product.value.rules.high_priority_linkage)
const highPriority = computed(() => priorities.value.find(item => item.code === linkage.value.priority_code)?.name)
const customTag = computed(() => linkage.value.allow_custom_note ? (tags.value.find(item => item.code === linkage.value.custom_tag_code)?.name || '') : '')
const customTagSelected = computed(() => Boolean(customTag.value) && form.high_priority_tags.includes(customTag.value))
const subStatuses = computed(() => stageStatuses(product.value, form.stage))
const fieldPolicy = computed(() => form.owner_id === props.actor?.user_id
  ? product.value.role?.own_field_policy : product.value.role?.other_field_policy)
const allowAmount = computed(() => fieldPolicy.value?.finance === 'plain')
const allowNotes = computed(() => fieldPolicy.value?.notes === 'plain')
const allowContact = computed(() => fieldPolicy.value?.contact === 'plain')
const extraFields = computed(() => product.value.custom_fields.filter(field => field.field_group === 'public' || fieldPolicy.value?.[field.field_group] === 'plain'))
const amountUnit = computed(() => product.value.branding.amount_unit)
const multiplier = computed(() => product.value.branding.display_amount_multiplier ?? 1)
const displayValue = value => {
  if (value == null || value === '' || value === '••••') return ''
  const scaled = scaleDecimal(value, multiplier.value, { decimals: 2 })
  return scaled === null ? '' : scaled.replace(/\.00$/, '')
}
const storedValue = value => scaleDecimal(value === '' || value == null ? '0' : value, multiplier.value, { divide: true, decimals: 2 }) ?? '0.00'
const chooseOwner = computed(() => isCreate.value && props.actor?.permissions?.can_assign_customer)
const owners = computed(() => props.users.filter(user => roleAllows(user, 'create')))
const supportUsers = computed(() => props.users.filter(user => roleAllows(user, 'support_assignee')))
const ownerName = computed(() => {
  const user = props.users.find(user => user.user_id === form.owner_id) || props.actor
  return user ? identityLabel(user) : '--'
})
const clearedPriority = ref(false)
const hasContractStage = computed(() => {
  const stage = stages.value.find(item => item.name === form.stage)
  return stage?.is_won || (stage?.is_paused && props.initial?.signed_at && product.value.rules.payment.count_paused_in_won_amount)
})
const pendingAmount = computed(() => {
  const contract = form.contract_amount === '' && product.value.rules.payment.fallback_to_estimated_amount
    ? form.estimated_amount : form.contract_amount
  const contractStored = storedValue(contract)
  const receivedStored = storedValue(form.received_amount)
  const toCents = text => BigInt(text.replace('.', ''))
  const diffCents = toCents(contractStored) - toCents(receivedStored)
  const clamped = diffCents > 0n ? diffCents : 0n
  const storedDiff = `${(clamped / 100n).toString()}.${(clamped % 100n).toString().padStart(2, '0')}`
  const displayed = scaleDecimal(storedDiff, multiplier.value, { decimals: 2 })
  return displayed ? formatDecimalWithCommas(displayed) : '0.00'
})

function shanghaiToday() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date()).map(({ type, value }) => [type, value]))
  return `${parts.year}-${parts.month}-${parts.day}`
}

function resetForm() {
  const record = props.initial || {}
  Object.assign(form, {
    customer_name: record.customer_name || '',
    customer_type: record.customer_type || (types.value.find(item => item.code === 'business') || types.value[0]).name,
    contact_name: record.contact_name || '',
    contact_info: record.contact_info || '',
    source_channel: record.source_channel || (channels.value.find(item => item.code === 'referral') || channels.value[0]).name,
    stage: record.stage || stages.value.find(item => item.is_default).name,
    priority: record.priority || (priorities.value.find(item => item.code === 'medium') || priorities.value[0]).name,
    estimated_amount: displayValue(record.estimated_amount),
    contract_amount: displayValue(record.contract_amount),
    received_amount: displayValue(record.received_amount ?? 0),
    extra_fields: { ...record.extra_fields },
    delivery_status: record.delivery_status || '',
    high_priority_tags: (record.priority || '') === highPriority.value ? [...(record.high_priority_tags || [])] : [],
    high_priority_note: (record.priority || '') === highPriority.value ? (record.high_priority_note || '') : '',
    start_date: record.start_date || shanghaiToday(),
    last_followup_at: '',
    owner_id: record.owner_id || props.actor?.user_id || '',
    next_followup_at: record.next_followup_at || '',
    need_support: Boolean(record.need_support),
    support_detail: record.support_detail || '',
    support_assignee_id: record.support_assignee_id || '',
    remark: record.remark || '',
  })
  validation.message = ''
  clearedPriority.value = false
  duplicate.value = null; duplicateError.value = ''; pendingPayload.value = null
}

watch(() => [props.initial, props.mode, props.actor?.user_id], resetForm, { immediate: true })
watch(() => form.priority, value => {
  if (value === highPriority.value) {
    clearedPriority.value = false
    return
  }
  if (form.high_priority_tags.length || form.high_priority_note) {
    form.high_priority_tags = []
    form.high_priority_note = ''
    clearedPriority.value = true
  }
})
watch(customTagSelected, selected => {
  if (!selected && form.high_priority_note) form.high_priority_note = ''
})
watch(() => form.stage, () => {
  if (!subStatuses.value.some(item => item.name === form.delivery_status)) {
    form.delivery_status = subStatuses.value.find(item => item.is_default)?.name || ''
  }
})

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
  if (!form.customer_name.trim() || ((isCreate.value || allowContact.value) && (!form.contact_name.trim() || !form.contact_info.trim()))) {
    validation.message = '请填写客户名称、联系人及联系方式。'
    return
  }
  if (allowNotes.value && form.need_support && (!form.support_assignee_id || !form.support_detail.trim())) {
    validation.message = '请选择支持人员，并填写支持事项。'
    return
  }
  const payload = {
    customer_name: form.customer_name.trim(),
    customer_type: form.customer_type,
    source_channel: form.source_channel,
    stage: form.stage,
    priority: form.priority,
    start_date: form.start_date,
    next_followup_at: form.next_followup_at || null,
  }
  if (isCreate.value || allowContact.value) {
    payload.contact_name = form.contact_name.trim()
    payload.contact_info = form.contact_info.trim()
  }
  if (features.value.enable_high_priority_tags) {
    const isHigh = form.priority === highPriority.value
    payload.high_priority_tags = isHigh ? form.high_priority_tags : []
    if (allowNotes.value) payload.high_priority_note = isHigh && customTagSelected.value ? (form.high_priority_note.trim() || null) : null
  }
  if (features.value.enable_sub_statuses) payload.delivery_status = subStatuses.value.length ? form.delivery_status : null
  if (allowNotes.value) {
    payload.need_support = form.need_support
    payload.support_detail = form.need_support ? form.support_detail.trim() : null
    payload.support_assignee_id = form.need_support ? form.support_assignee_id : null
    payload.remark = form.remark.trim() || null
  }
  const extras = Object.fromEntries(extraFields.value.filter(field => Object.hasOwn(form.extra_fields, field.code)).map(
    field => [field.code, form.extra_fields[field.code] === '' ? null : form.extra_fields[field.code]],
  ))
  if (Object.keys(extras).length) payload.extra_fields = extras
  if (isCreate.value) payload.owner_id = form.owner_id || props.actor?.user_id
  if (isCreate.value && form.last_followup_at) payload.last_followup_at = form.last_followup_at + '+08:00'
  if (allowAmount.value) {
    if (form.estimated_amount !== '' && (!Number.isFinite(Number(form.estimated_amount)) || Number(form.estimated_amount) <= 0)) {
      validation.message = '预计金额需大于 0，未确定时请留空。'
      return
    }
    payload.estimated_amount = form.estimated_amount === '' ? null : storedValue(form.estimated_amount)
    payload.contract_amount = form.contract_amount === '' ? null : storedValue(form.contract_amount)
    if (features.value.enable_payment_tracking) payload.received_amount = storedValue(form.received_amount)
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
          <label :for="`${prefix}-name`">{{ entity }}名称 <span class="required">*</span></label>
          <input :id="`${prefix}-name`" v-model="form.customer_name" maxlength="200" required placeholder="公司、机构或个人名称" autocomplete="organization" />
        </div>
        <div class="field">
          <label :for="`${prefix}-type`">{{ entity }}类型</label>
          <select :id="`${prefix}-type`" v-model="form.customer_type">
            <option v-if="disabledCustomerType" :value="disabledCustomerType" disabled>{{ disabledCustomerType }}（已停用）</option>
            <option v-for="type in types" :key="type.code" :value="type.name">{{ type.name }}</option>
          </select>
        </div>
        <div class="field">
          <label :for="`${prefix}-source`">获得渠道</label>
          <select :id="`${prefix}-source`" v-model="form.source_channel">
            <option v-if="disabledChannel" :value="disabledChannel" disabled>{{ disabledChannel }}（已停用）</option>
            <option v-for="source in channels" :key="source.code" :value="source.name">{{ source.name }}</option>
          </select>
        </div>
        <div v-if="isCreate || allowContact" class="field">
          <label :for="`${prefix}-contact`">联系人 <span class="required">*</span></label>
          <input :id="`${prefix}-contact`" v-model="form.contact_name" maxlength="100" required placeholder="姓名 / 职务" autocomplete="name" />
        </div>
        <div v-if="isCreate || allowContact" class="field">
          <label :for="`${prefix}-phone`">联系方式 <span class="required">*</span></label>
          <input :id="`${prefix}-phone`" v-model="form.contact_info" maxlength="200" required placeholder="电话、微信或邮箱" autocomplete="off" />
        </div>
        <div class="field">
          <label :for="`${prefix}-owner`">负责人</label>
          <select v-if="chooseOwner" :id="`${prefix}-owner`" v-model="form.owner_id" required>
            <option v-for="user in owners" :key="user.user_id" :value="user.user_id">{{ identityLabel(user) }}</option>
          </select>
          <input v-else :id="`${prefix}-owner`" :value="ownerName" readonly aria-readonly="true" class="readonly-input" />
        </div>
        <div class="field">
          <label :for="`${prefix}-start`">业务开始日期</label>
          <input :id="`${prefix}-start`" v-model="form.start_date" type="date" required />
        </div>
        <div v-if="isCreate" class="field">
          <label :for="`${prefix}-last-followup`">最近跟进时间（北京时间）</label>
          <input :id="`${prefix}-last-followup`" v-model="form.last_followup_at" type="datetime-local"/>
          <small class="unit">留空时使用建档时间</small>
        </div>
        <template v-else>
          <div class="field"><label :for="`${prefix}-created`">建档时间</label><input :id="`${prefix}-created`" :value="formatDateTime(initial?.created_at)" readonly/></div>
          <div class="field"><label :for="`${prefix}-last-followup`">最近跟进时间</label><input :id="`${prefix}-last-followup`" :value="formatDateTime(initial?.last_followup_at)" readonly/></div>
        </template>
      </div>

      <div class="form-section-label second-section"><span></span>商机进展</div>
      <div class="form-grid">
        <div class="field">
          <label :for="`${prefix}-stage`">{{ entity }}阶段</label>
          <select :id="`${prefix}-stage`" v-model="form.stage"><option v-for="stage in stages" :key="stage.code">{{ stage.name }}</option></select>
        </div>
        <div class="field">
          <label :for="`${prefix}-priority`">优先级</label>
          <select :id="`${prefix}-priority`" v-model="form.priority">
            <option v-if="disabledPriority" :value="disabledPriority" disabled>{{ disabledPriority }}（已停用）</option>
            <option v-for="priority in priorities" :key="priority.code" :value="priority.name">{{ priority.name }}</option>
          </select>
        </div>
        <div v-if="features.enable_sub_statuses && subStatuses.length" class="field">
          <label :for="`${prefix}-delivery`">交付状态</label>
          <select :id="`${prefix}-delivery`" v-model="form.delivery_status"><option v-for="status in subStatuses" :key="status.code">{{ status.name }}</option></select>
        </div>
        <div v-if="features.enable_high_priority_tags && form.priority === highPriority" class="field span-2">
          <label>高优标签</label>
          <MultiSelect v-model="form.high_priority_tags" placeholder="高优标签" :options="tagSelectOptions" :close-on-option="customTag || undefined"/>
          <div v-if="allowNotes && customTagSelected" class="field custom-priority">
            <label :for="`${prefix}-priority-note`">自定义标签内容</label>
            <input :id="`${prefix}-priority-note`" v-model="form.high_priority_note" type="text" maxlength="2000"/>
          </div>
        </div>
        <p v-if="clearedPriority" class="span-2" role="status">已清空高优标签和备注</p>
        <div v-if="allowAmount" class="field">
          <label :for="`${prefix}-amount`">预计金额（{{ amountUnit }}）</label>
          <input :id="`${prefix}-amount`" v-model="form.estimated_amount" type="number" :min="multiplier / 100" :step="multiplier / 100" :max="999999999999.99 * multiplier" placeholder="未确定可留空" />
        </div>
        <template v-if="allowAmount">
          <div class="field"><label :for="`${prefix}-contract`">签约金额（{{ amountUnit }}）</label><input :id="`${prefix}-contract`" v-model="form.contract_amount" type="number" :min="multiplier / 100" :step="multiplier / 100" :max="999999999999.99 * multiplier"/></div>
          <div v-if="features.enable_payment_tracking" class="field"><label :for="`${prefix}-received`">已回款金额（{{ amountUnit }}）</label><input :id="`${prefix}-received`" v-model="form.received_amount" type="number" min="0" :step="multiplier / 100" :max="999999999999.99 * multiplier"/></div>
          <div v-if="features.enable_payment_tracking && hasContractStage" class="field">
            <label :for="`${prefix}-pending`">待回款金额（{{ amountUnit }}）</label>
            <input :id="`${prefix}-pending`" class="readonly-input" :value="pendingAmount" readonly/>
          </div>
          <div v-if="initial?.signed_at" class="field"><label :for="`${prefix}-signed`">签约时间</label><input :id="`${prefix}-signed`" :value="formatDateTime(initial.signed_at)" readonly/></div>
        </template>
        <div v-for="field in extraFields" :key="field.code" class="field">
          <label :for="`${prefix}-extra-${field.code}`">{{ field.name }}</label>
          <select v-if="field.type === 'select' || field.type === 'boolean'" :id="`${prefix}-extra-${field.code}`"
                  v-model="form.extra_fields[field.code]" :required="field.required && isCreate">
            <option value="">请选择</option>
            <template v-if="field.type === 'boolean'"><option :value="true">是</option><option :value="false">否</option></template>
            <option v-for="option in field.options" :key="option">{{ option }}</option>
          </select>
          <input v-else :id="`${prefix}-extra-${field.code}`" v-model="form.extra_fields[field.code]"
                 :type="field.type" :required="field.required && isCreate" :step="field.type === 'number' ? 'any' : undefined" maxlength="2000"/>
        </div>
        <div class="field" :class="{ 'span-2': !allowAmount }">
          <label :for="`${prefix}-next`">下次跟进</label>
          <input :id="`${prefix}-next`" v-model="form.next_followup_at" type="date" />
        </div>
        <div v-if="allowNotes" class="field span-2">
          <label :for="`${prefix}-remark`">备注</label>
          <textarea :id="`${prefix}-remark`" v-model="form.remark" rows="2" maxlength="5000" placeholder="长期注意事项（选填）"></textarea>
        </div>
      </div>

      <section v-if="allowNotes" class="support-fields" :class="{ active: form.need_support }">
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
              <option v-for="user in supportUsers" :key="user.user_id" :value="user.user_id">{{ identityLabel(user) }}</option>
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
      <button type="submit" class="btn btn-primary" :disabled="saving || validatingSubmit || Boolean(pendingPayload)"><Icon :name="saving || validatingSubmit ? 'refresh' : 'check'" :size="17" />{{ saving ? '保存中…' : validatingSubmit ? '校验中…' : (isCreate ? '创建' + entity : '保存修改') }}</button>
    </div>
  </form>
</template>

<style scoped>
.customer-form { color: var(--text); font-variant-numeric: tabular-nums; }
fieldset { border: 0; margin: 0; padding: 0; min-width: 0; }
.form-section-label { display: flex; align-items: center; font-size: 14px; font-weight: 600; margin: 0 0 12px; color: var(--text); }
.form-section-label > span { display: none; }
.second-section { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--border); }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; }
.span-2 { grid-column: 1 / -1; }
.custom-priority { margin-top: 4px; }
.field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.field > label { font-size: 14px; font-weight: 500; line-height: 20px; color: var(--text-body); }
.required { color: var(--danger); margin-left: 2px; }
.unit { color: var(--text-muted); font-size: 12px; font-weight: 400; margin-left: 4px; }
.field :is(input:not([type="checkbox"]), select, textarea) { box-sizing: border-box; width: 100%; min-width: 0; min-height: 34px; font: inherit; font-size: 14px; line-height: 22px; border: 1px solid var(--border-strong); background: var(--surface); border-radius: var(--control-radius); padding: 5px 9px; color: var(--text-body); outline: none; transition: border-color .15s; font-variant-numeric: tabular-nums; }
.field :is(input:not([type="checkbox"]), textarea)::placeholder { color: var(--text-faint); }
.field textarea { resize: vertical; min-height: 66px; }
.field :is(input:not([type="checkbox"]), select, textarea):focus { border-color: var(--brand); outline: 2px solid var(--brand-subtle); outline-offset: 0; }
.field .readonly-input { background: var(--surface-subtle); color: var(--text-muted); }
.support-fields { margin-top: 16px; padding: 12px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface-subtle); }
.support-fields.active { background: var(--surface-subtle); border-color: var(--border-strong); }
.support-toggle { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 500; color: var(--text-body); cursor: pointer; }
.support-toggle input { width: 15px; height: 15px; accent-color: var(--brand); margin: 0; }
.support-toggle > svg { color: var(--text-muted); }
.support-details { margin-top: 12px; }
.form-actions { display: flex; justify-content: flex-end; align-items: center; gap: 8px; margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--border); }
.form-actions .btn { min-height: 34px; }
.form-alert { display: flex; align-items: flex-start; gap: 7px; padding: 10px 12px; background: var(--surface-subtle); color: var(--danger); border: 1px solid var(--border); font-size: 14px; line-height: 1.6; border-radius: var(--radius); margin: 12px 0 0; }
.duplicate-progress { font-size: 12px; color: var(--text-muted); margin: 12px 0 0; }
.duplicate-warning { background: #FFFBEB; border: 1px solid #FDE68A; border-radius: var(--radius); padding: 12px; margin-top: 16px; font-size: 14px; color: var(--warning); line-height: 1.6; }
.duplicate-title { display: flex; align-items: center; gap: 8px; }
.duplicate-title strong { font-weight: 600; }
.duplicate-warning p { margin: 8px 0 0; }
.duplicate-list { margin: 8px 0 0; padding: 0; list-style: none; }
.duplicate-list li { padding: 8px 0; border-top: 1px solid #FDE68A; display: flex; flex-direction: column; gap: 2px; }
.duplicate-list small { font-size: 12px; }
.duplicate-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
.btn-warning { background: var(--surface); color: var(--warning); border: 1px solid var(--warning); }
.btn-warning:hover:not(:disabled) { background: #FEF3C7; }
@media (max-width: 540px) { .form-grid { grid-template-columns: 1fr; } .span-2 { grid-column: 1; } }
</style>
