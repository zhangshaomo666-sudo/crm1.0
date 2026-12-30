<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { FOLLOWUP_METHODS, FOLLOWUP_RESULTS, formatDateTime, formatDate, userName as formatUserName } from '../lib/format.js'
import { dictionary, formatCustomFieldValue, money, stageOptions, stageStatuses, useProduct } from '../lib/product'
import Icon from './Icon.vue'
import CustomerForm from './CustomerForm.vue'
import AssignmentEditor from './AssignmentEditor.vue'

const props = defineProps({
  customer: { type: Object, default: null },
  users: { type: Array, default: () => [] },
  actor: { type: Object, default: null },
  departments: { type: Array, default: () => [] },
  api: { type: Object, required: true },
  loading: Boolean,
  saving: Boolean,
  error: { type: String, default: '' },
})
const emit = defineEmits(['close', 'save-followup', 'save-customer', 'save-assignment'])
const dialog = ref(null)
const editing = ref(false)
const followupOpen = ref(true)
const localError = ref('')
const followup = reactive({ followup_method: '电话', content: '', result: '需再跟进', next_plan: '', followup_at: '', next_followup_at: '', stage_after: '' })
// The parent mounts the drawer while a customer ID is selected. Keep the
// overlay visible through failed loads so the error can be read and dismissed.
const open = computed(() => true)
const canEdit = computed(() => Boolean(props.customer?.permissions?.can_edit))
const canFollowup = computed(() => Boolean(props.customer?.permissions?.can_followup))
const product = useProduct()
const stages = computed(() => stageOptions(product.value))
const statuses = computed(() => stageStatuses(product.value, props.customer?.stage))
const highPriorityName = computed(() => dictionary(product.value, 'priority')
  .find(item => item.code === product.value?.rules.high_priority_linkage.priority_code)?.name)
const canTrackPayments = computed(() => product.value.features.enable_payment_tracking)
const amountUnit = computed(() => product.value.branding.amount_unit)
const displayMoney = value => money(value, product.value)
const annotationOnly = computed(() => !canEdit.value)
const followupTitle = computed(() => annotationOnly.value ? '签约 / 交付跟进' : '新增跟进')
const delivery = ref('')
watch(() => props.customer?.delivery_status, value => { delivery.value = value || '' }, { immediate: true })
const logs = computed(() => props.customer?.followup_logs || [])
const userName = id => formatUserName(props.users, id)
const missingAmount = computed(() => !Object.prototype.hasOwnProperty.call(props.customer || {}, 'estimated_amount'))

function resetFollowup() {
  Object.assign(followup, { followup_method: '电话', content: '', result: '需再跟进', next_plan: '', followup_at: '', next_followup_at: '', stage_after: '' })
  localError.value = ''
}

watch(() => props.customer?.customer_id, () => { editing.value = false; followupOpen.value = true; resetFollowup() })
watch(() => props.customer, (customer, previous) => {
  if (previous && customer && customer !== previous) editing.value = false
})
watch(() => props.customer?.followup_logs?.[0]?.log_id, (latest, previous) => {
  if (latest !== previous) resetFollowup()
})
watch(canEdit, value => { if (!value) editing.value = false })
watch(open, async value => {
  if (value) { await nextTick(); dialog.value?.focus() }
}, { immediate: true })

function close() { if (!props.saving) emit('close') }
function onKeydown(event) {
  if (!open.value) return
  if (event.key === 'Escape') { event.preventDefault(); close() }
  if (event.key === 'Tab' && dialog.value) {
    const controls = [...dialog.value.querySelectorAll('button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]')].filter(element => element.offsetParent !== null)
    if (!controls.length) return
    const first = controls[0], last = controls[controls.length - 1]
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.value)) { event.preventDefault(); last.focus() }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
  }
}
onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))

function submitFollowup() {
  localError.value = ''
  if (!followup.content.trim()) { localError.value = '请填写本次沟通内容。'; return }
  const payload = {
    followup_method: followup.followup_method,
    content: followup.content.trim(),
    result: followup.result,
    next_plan: followup.next_plan.trim() || null,
  }
  if (followup.next_followup_at) payload.next_followup_at = followup.next_followup_at
  if (followup.followup_at) payload.followup_at = followup.followup_at + '+08:00'
  if (!annotationOnly.value && followup.stage_after) payload.stage_after = followup.stage_after
  emit('save-followup', payload)
}
</script>

<template>
  <Teleport to="body">
    <Transition name="detail-slide">
      <div v-if="open" class="crm-drawer-mask" @click.self="close">
        <aside ref="dialog" class="crm-drawer" role="dialog" aria-modal="true" aria-labelledby="customer-drawer-title" tabindex="-1" :aria-busy="loading || saving">
          <header class="drawer-top">
            <div class="drawer-eyebrow"><Icon name="contact" :size="17" /><span>客户档案</span></div>
            <button class="icon-button close-drawer" type="button" aria-label="关闭客户详情" :disabled="saving" @click="close"><Icon name="x" :size="22" /></button>
          </header>
          <div v-if="loading" class="drawer-loading"><span class="loading-ring"></span><span>正在加载客户档案</span></div>
          <div v-else-if="!customer" class="drawer-error-state" role="alert">
            <span class="error-state-icon"><Icon name="alert" :size="26" /></span>
            <h2 id="customer-drawer-title">无法加载客户档案</h2>
            <p>{{ error || '未找到客户，请重新选择。' }}</p>
            <button type="button" class="btn btn-secondary" @click="close">关闭详情</button>
          </div>
          <div v-else-if="customer" class="drawer-scroll">
            <section class="identity-section">
              <div class="customer-monogram">{{ customer.customer_name?.slice(0, 1) }}</div>
              <div class="identity-copy">
                <h2 id="customer-drawer-title">{{ customer.customer_name }}</h2>
                <div class="identity-tags"><span class="type-pill">{{ customer.customer_type }}</span><span class="stage-pill">{{ customer.stage }}</span><span class="priority-pill" :class="{ high: customer.priority === highPriorityName }"><i></i>{{ customer.priority }}优先级</span></div>
              </div>
            </section>

            <section class="profile-section">
              <div class="section-heading">
                <h3>基本信息</h3>
                <span :title="canEdit ? '编辑客户档案' : '只读'">
                  <button type="button" class="btn edit-toggle" :class="{ selected: editing }" :disabled="!canEdit || saving" @click="editing = !editing"><Icon :name="canEdit ? 'edit' : 'lock'" :size="15" />{{ editing ? '收起编辑' : canEdit ? '编辑资料' : '只读' }}</button>
                </span>
              </div>
              <CustomerForm v-if="editing" mode="edit" :initial="customer" :actor="actor" :users="users" :departments="departments" :api="api" :saving="saving" :error="error" @submit="emit('save-customer', $event)" @cancel="editing = false" />
              <template v-else>
                <dl class="profile-grid">
                  <div><dt>联系人</dt><dd>{{ customer.contact_name || '--' }}</dd></div>
                  <div><dt>联系方式</dt><dd>{{ customer.contact_info || '--' }}</dd></div>
                  <div><dt>负责人</dt><dd class="owner-value"><span class="tiny-avatar">{{ userName(customer.owner_id).slice(0, 1) }}</span>{{ userName(customer.owner_id) }}</dd></div>
                  <div><dt>获得渠道</dt><dd>{{ customer.source_channel || '--' }}</dd></div>
                  <div><dt>建档时间</dt><dd>{{ formatDateTime(customer.created_at) }}</dd></div>
                  <div><dt>预计金额 <small>{{ amountUnit }}</small></dt><dd class="amount-value" :class="{ restricted: missingAmount }">{{ displayMoney(customer.estimated_amount) }}</dd></div>
                  <template v-if="!missingAmount">
                    <div><dt>签约金额 <small>{{ amountUnit }}</small></dt><dd>{{ displayMoney(customer.contract_amount) }}</dd></div>
                    <div v-if="canTrackPayments"><dt>已回款金额 <small>{{ amountUnit }}</small></dt><dd>{{ displayMoney(customer.received_amount ?? 0) }}</dd></div>
                    <div v-if="Object.hasOwn(customer, 'pending_amount')">
                      <dt>待回款金额 <small>{{ amountUnit }}</small></dt><dd>{{ displayMoney(customer.pending_amount) }}</dd>
                    </div>
                    <div v-if="customer.signed_at"><dt>签约时间</dt><dd>{{ customer.signed_at === '••••' ? customer.signed_at : formatDateTime(customer.signed_at) }}</dd></div>
                  </template>
                  <div v-if="customer.delivery_status"><dt>交付状态</dt><dd>{{ customer.delivery_status }}</dd></div>
                  <div v-if="customer.high_priority_tags?.length"><dt>高优标签</dt><dd>{{ customer.high_priority_tags.join('、') }}</dd></div>
                  <div v-if="customer.high_priority_note"><dt>自定义标签内容</dt><dd>{{ customer.high_priority_note }}</dd></div>
                  <template v-for="field in product.custom_fields" :key="field.code">
                    <div v-if="Object.hasOwn(customer.extra_fields || {}, field.code)"><dt>{{ field.name }}</dt><dd>{{ formatCustomFieldValue(customer.extra_fields[field.code]) }}</dd></div>
                  </template>
                  <div><dt>最近跟进</dt><dd>{{ formatDateTime(customer.last_followup_at) }}</dd></div>
                  <div><dt>下次跟进</dt><dd :class="{ overdue: customer.overdue_days > 0 }">{{ formatDate(customer.next_followup_at) }}<small v-if="customer.overdue_days > 0" class="overdue-note">逾期 {{ customer.overdue_days }} 天</small></dd></div>
                </dl>
                <form v-if="product.features.enable_sub_statuses && statuses.length && customer.permissions?.can_edit_delivery" class="quick-delivery field" @submit.prevent="emit('save-customer', { delivery_status: delivery })">
                  <label for="delivery-only-status">更新交付状态</label>
                  <select id="delivery-only-status" v-model="delivery" :disabled="saving"><option v-for="status in statuses" :key="status.code">{{ status.name }}</option></select>
                  <button class="btn btn-primary" :disabled="saving || delivery === customer.delivery_status">保存交付进度</button>
                </form>
                <div v-if="customer.remark" class="remark-block"><span>备注</span><p>{{ customer.remark }}</p></div>
                <div v-if="customer.need_support" class="support-callout"><Icon name="support" :size="19" /><div><strong>待技术支持</strong><span v-if="customer.support_assignee_id">{{ userName(customer.support_assignee_id) }}</span><p>{{ customer.support_detail }}</p></div></div>
              </template>
            </section>

            <AssignmentEditor :customer="customer" :actor="actor" :users="users" :departments="departments" :saving="saving" @submit="emit('save-assignment', $event)"/>
            <p v-if="error && !editing" class="followup-alert" role="alert">{{ error }}</p>
            <section class="timeline-section">
              <div class="section-heading"><h3>跟进记录 <span class="count-pill">{{ logs.length }}</span></h3></div>
              <div class="quick-followup" :class="{ disabled: !canFollowup }">
                <button type="button" class="quick-followup-toggle" :aria-expanded="canFollowup && followupOpen" :disabled="!canFollowup" :title="!canFollowup ? '只读' : ''" @click="followupOpen = !followupOpen">
                  <span><Icon :name="canFollowup ? 'plus' : 'lock'" :size="17" />{{ canFollowup ? followupTitle : '跟进记录只读' }}</span><Icon v-if="canFollowup" name="chevron-down" :size="17" :class="{ rotated: followupOpen }" />
                </button>
                <form v-if="canFollowup && followupOpen" class="followup-form" @submit.prevent="submitFollowup">
                  <fieldset :disabled="saving">
                    <div class="two-columns">
                      <div class="field"><label for="followup-method">跟进方式</label><select id="followup-method" v-model="followup.followup_method"><option v-for="method in FOLLOWUP_METHODS" :key="method">{{ method }}</option></select></div>
                      <div class="field"><label for="followup-result">跟进结果</label><select id="followup-result" v-model="followup.result"><option v-for="result in FOLLOWUP_RESULTS" :key="result">{{ result }}</option></select></div>
                    </div>
                    <div class="field"><label for="followup-content">{{ annotationOnly ? '交付进度 / 沟通记录' : '本次沟通' }} <span class="required">*</span></label><textarea id="followup-content" v-model="followup.content" rows="3" maxlength="10000" required placeholder="记录沟通要点、客户反馈或待办事项"></textarea></div>
                    <div class="field"><label for="followup-plan">下一步计划</label><input id="followup-plan" v-model="followup.next_plan" maxlength="500" placeholder="具体行动安排（选填）" /></div>
                    <div class="two-columns">
                      <div class="field"><label for="followup-occurred">本次跟进时间（北京时间）</label><input id="followup-occurred" v-model="followup.followup_at" type="datetime-local"/></div>
                      <div class="field"><label for="followup-next-date">{{ annotationOnly ? '建议跟进日期' : '下次跟进' }}</label><input id="followup-next-date" v-model="followup.next_followup_at" type="date" /></div>
                      <div v-if="!annotationOnly" class="field"><label for="followup-stage">更新阶段</label><select id="followup-stage" v-model="followup.stage_after"><option value="">保持当前阶段</option><option v-for="stage in stages" :key="stage.code">{{ stage.name }}</option></select></div>
                    </div>
                  </fieldset>
                  <p v-if="localError || (error && !editing)" class="followup-alert" role="alert">{{ localError || error }}</p>
                  <div class="followup-submit"><button class="btn btn-primary" type="submit" :disabled="saving"><Icon :name="saving ? 'refresh' : 'check'" :size="16" />{{ saving ? '提交中…' : '保存记录' }}</button></div>
                </form>
              </div>

              <ol v-if="logs.length" class="timeline">
                <li v-for="(log, index) in logs" :key="log.log_id" class="timeline-entry">
                  <span class="timeline-dot" :class="{ latest: index === 0 }"><Icon name="message" :size="12" /></span>
                  <div class="timeline-header"><strong>{{ userName(log.operator_id) }}</strong><span class="method-pill">{{ log.followup_method }}</span><time>{{ formatDateTime(log.followup_at || log.followup_date) }}</time></div>
                  <p class="timeline-content">{{ log.content }}</p>
                  <div class="timeline-result"><span>{{ log.result }}</span><span v-if="log.stage_after && log.stage_after !== log.result" class="stage-result"><Icon name="arrow-right" :size="13" />{{ log.stage_after }}</span></div>
                  <div v-if="log.next_plan || log.next_followup_at" class="next-plan"><Icon name="arrow-right" :size="14" /><div><span v-if="log.next_plan">{{ log.next_plan }}</span><time v-if="log.next_followup_at">{{ formatDate(log.next_followup_at) }}</time></div></div>
                </li>
              </ol>
              <div v-else class="timeline-empty"><Icon name="message" :size="28" /><span>暂无跟进记录</span></div>
            </section>
          </div>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.crm-drawer-mask { position: fixed; inset: 0; z-index: 90; background: rgb(17 24 39 / 22%); display: flex; justify-content: flex-end; }
.crm-drawer { width: min(660px, 100vw); height: 100%; background: var(--surface); border-left: 1px solid var(--border-strong); box-shadow: -4px 0 16px rgb(17 24 39 / 8%); outline: none; display: flex; flex-direction: column; color: var(--text); font-variant-numeric: tabular-nums; }
.drawer-top { height: 52px; padding: 0 20px; display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--border); flex-shrink: 0; }
.drawer-eyebrow { display: flex; align-items: center; gap: 8px; font-size: 14px; font-weight: 600; color: var(--text-body); }
.close-drawer { color: var(--text-muted); }
.drawer-scroll { flex: 1; min-width: 0; min-height: 0; overflow: auto; padding: 20px; overscroll-behavior: contain; }
.identity-section { display: flex; gap: 12px; align-items: flex-start; margin-bottom: 20px; }
.customer-monogram { width: 34px; height: 34px; flex-shrink: 0; border-radius: 6px; border: 1px solid var(--border); background: var(--surface-subtle); color: var(--text-body); display: grid; place-items: center; font-size: 16px; font-weight: 600; }
.identity-copy { min-width: 0; }
.identity-copy h2 { font-size: 18px; font-weight: 600; line-height: 1.45; margin: 0 0 8px; overflow-wrap: anywhere; }
.identity-tags { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.type-pill, .stage-pill, .priority-pill { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border); border-radius: 4px; padding: 1px 6px; font-size: 12px; line-height: 1.5; white-space: nowrap; color: var(--text-body); background: var(--surface); }
.priority-pill { border-color: transparent; padding-inline: 0; }
.priority-pill i { width: 6px; height: 6px; border-radius: 50%; background: var(--text-faint); }
.priority-pill.high i { background: var(--warning); }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.section-heading h3 { margin: 0; font-size: 14px; font-weight: 600; display: flex; align-items: center; gap: 8px; }
.edit-toggle { font-size: 14px; min-height: 32px; padding: 5px 9px; color: var(--text-body); background: var(--surface); border: 1px solid var(--border-strong); }
.edit-toggle:hover:not(:disabled), .edit-toggle.selected { background: var(--surface-hover); border-color: var(--border-strong); }
.edit-toggle:disabled { color: var(--text-muted); cursor: not-allowed; }
.profile-section { padding-bottom: 16px; border-bottom: 1px solid var(--border); }
.profile-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 0 20px; margin: 0; }
.profile-grid > div { display: grid; grid-template-columns: 76px minmax(0, 1fr); align-items: start; min-width: 0; padding: 9px 0; border-bottom: 1px solid var(--border); }
.profile-grid > div:nth-last-child(-n+2) { border-bottom: 0; }
.profile-grid dt { font-size: 12px; line-height: 22px; color: var(--text-muted); }
.profile-grid dt small { font-size: 12px; display: block; line-height: 16px; }
.profile-grid dd { margin: 0; font-size: 14px; line-height: 22px; overflow-wrap: anywhere; color: var(--text-body); }
.profile-grid dd.amount-value { font-weight: 600; color: var(--text); }
.profile-grid dd.amount-value.restricted { color: var(--text-muted); font-weight: 400; }
.owner-value { display: flex; align-items: center; gap: 6px; }
.tiny-avatar { display: inline-grid; place-items: center; width: 20px; height: 20px; flex-shrink: 0; border-radius: 50%; background: var(--surface-subtle); color: var(--text-muted); border: 1px solid var(--border); font-size: 12px; }
.profile-grid dd.overdue { color: var(--danger); }
.overdue-note { display: block; font-size: 12px; line-height: 18px; }
.remark-block { margin-top: 12px; font-size: 14px; border: 1px solid var(--border); background: var(--surface-subtle); padding: 10px 12px; border-radius: var(--radius); }
.remark-block > span { color: var(--text-muted); font-size: 12px; }
.remark-block p { line-height: 1.6; margin: 4px 0 0; color: var(--text-body); white-space: pre-wrap; overflow-wrap: anywhere; }
.support-callout { display: flex; align-items: flex-start; gap: 8px; padding: 10px 12px; margin-top: 12px; background: var(--surface-subtle); border: 1px solid var(--border); border-radius: var(--radius); color: var(--text-body); }
.support-callout > svg { margin-top: 1px; flex-shrink: 0; color: var(--warning); }
.support-callout strong { font-size: 14px; font-weight: 600; }
.support-callout span { font-size: 12px; margin-left: 10px; color: var(--text-muted); }
.support-callout > div { min-width: 0; overflow-wrap: anywhere; }
.support-callout p { margin: 4px 0 0; font-size: 14px; line-height: 1.6; color: var(--text-body); white-space: pre-wrap; }
.timeline-section { padding-top: 16px; }
.count-pill { font-size: 12px; font-weight: 400; color: var(--text-muted); padding: 0; }
.quick-followup { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; margin-bottom: 20px; }
.quick-followup.disabled { background: var(--surface-subtle); }
.quick-followup-toggle { display: flex; align-items: center; justify-content: space-between; width: 100%; background: var(--surface-subtle); border: 0; padding: 9px 12px; font-family: inherit; font-size: 14px; font-weight: 500; color: var(--text-body); cursor: pointer; }
.quick-followup-toggle > span { display: flex; align-items: center; gap: 7px; }
.quick-followup-toggle:disabled { cursor: not-allowed; color: var(--text-muted); }
.quick-followup-toggle > svg { transition: transform .15s; }
.quick-followup-toggle > svg.rotated { transform: rotate(180deg); }
.followup-form { padding: 12px; border-top: 1px solid var(--border); }
.quick-delivery { margin-top: 12px; }
.quick-delivery button { align-self: flex-start; }
.followup-form fieldset { border: 0; padding: 0; margin: 0; min-width: 0; display: flex; flex-direction: column; gap: 12px; }
.two-columns { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.field label { font-size: 14px; line-height: 20px; color: var(--text-body); font-weight: 500; }
.field :is(input:not([type="checkbox"]), textarea, select) { width: 100%; min-width: 0; box-sizing: border-box; font: inherit; font-size: 14px; border: 1px solid var(--border-strong); border-radius: var(--control-radius); padding: 5px 9px; background: var(--surface); outline: none; line-height: 22px; color: var(--text-body); min-height: 34px; font-variant-numeric: tabular-nums; }
.field textarea { resize: vertical; min-height: 76px; }
.field :is(input:not([type="checkbox"]), textarea, select):focus { border-color: var(--brand); outline: 2px solid var(--brand-subtle); outline-offset: 0; }
.field :is(input:not([type="checkbox"]), textarea)::placeholder { color: var(--text-faint); }
.required { color: var(--danger); }
.followup-submit { display: flex; justify-content: flex-end; margin-top: 12px; }
.followup-submit button { min-height: 34px; font-size: 14px; }
.followup-alert { color: var(--danger); font-size: 14px; margin: 12px 0 0; }
.timeline { list-style: none; padding: 0 0 0 3px; margin: 0; }
.timeline-entry { position: relative; padding: 0 0 20px 18px; border-left: 1px solid var(--border); }
.timeline-entry:last-child { border-left-color: transparent; padding-bottom: 0; }
.timeline-dot { position: absolute; width: 6px; height: 6px; left: -3.5px; top: 7px; border-radius: 50%; background: var(--border-strong); }
.timeline-dot svg { display: none; }
.timeline-dot.latest { background: var(--text-muted); }
.timeline-header { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-height: 20px; }
.timeline-header strong { font-size: 14px; line-height: 20px; font-weight: 600; color: var(--text-body); }
.timeline-header > time { margin-left: auto; font-size: 12px; color: var(--text-muted); font-variant-numeric: tabular-nums; }
.method-pill { font-size: 12px; color: var(--text-muted); border: 1px solid var(--border); border-radius: 4px; padding: 0 5px; }
.timeline-content { font-size: 14px; line-height: 1.65; color: var(--text-body); margin: 6px 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.timeline-result { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; font-size: 12px; color: var(--text-muted); }
.timeline-result > span:first-child { padding: 0; }
.stage-result { display: inline-flex; align-items: center; gap: 4px; }
.next-plan { margin-top: 8px; display: flex; gap: 6px; align-items: flex-start; background: var(--surface-subtle); padding: 7px 9px; border-radius: 4px; color: var(--text-muted); }
.next-plan > svg { margin-top: 3px; flex-shrink: 0; }
.next-plan > div { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; min-width: 0; overflow-wrap: anywhere; }
.next-plan span { font-size: 14px; line-height: 1.6; color: var(--text-body); }
.next-plan time { font-size: 12px; color: var(--text-muted); }
.timeline-empty { color: var(--text-muted); min-height: 100px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; font-size: 14px; }
.drawer-loading { flex: 1; display: flex; align-items: center; justify-content: center; gap: 10px; font-size: 14px; color: var(--text-muted); }
.drawer-error-state { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 24px; text-align: center; }
.error-state-icon { width: 32px; height: 32px; display: grid; place-items: center; color: var(--danger); }
.drawer-error-state h2 { margin: 12px 0 8px; font-size: 16px; line-height: 1.5; font-weight: 600; }
.drawer-error-state p { margin: 0 0 16px; font-size: 14px; line-height: 1.6; color: var(--text-muted); max-width: 360px; }
.loading-ring { height: 18px; width: 18px; border: 2px solid var(--border); border-top-color: var(--brand); border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.detail-slide-enter-active, .detail-slide-leave-active { transition: opacity .15s ease; }
.detail-slide-enter-active .crm-drawer, .detail-slide-leave-active .crm-drawer { transition: transform .2s ease; }
.detail-slide-enter-from, .detail-slide-leave-to { opacity: 0; }
.detail-slide-enter-from .crm-drawer, .detail-slide-leave-to .crm-drawer { transform: translateX(100%); }
@media (max-width: 540px) {
  .drawer-top { padding: 0 16px; }
  .drawer-scroll { padding: 16px; }
  .identity-copy h2 { font-size: 18px; }
  .profile-grid { column-gap: 12px; }
  .profile-grid > div { grid-template-columns: 1fr; gap: 2px; }
  .profile-grid dt { line-height: 18px; }
  .profile-grid dt small { display: inline; margin-left: 4px; }
  .timeline-header > time { width: 100%; margin-left: 0; }
  .two-columns { gap: 10px; }
}
@media (prefers-reduced-motion: reduce) { *, .crm-drawer { transition: none !important; } .loading-ring { animation: none; } }
</style>
