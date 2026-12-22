<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { STAGES, FOLLOWUP_METHODS, FOLLOWUP_RESULTS, formatDateTime, formatDate, formatAmount } from '../lib/format.js'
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
const followup = reactive({ followup_method: '电话', content: '', result: '需再跟进', next_plan: '', next_followup_at: '', stage_after: '' })
// The parent mounts the drawer while a customer ID is selected. Keep the
// overlay visible through failed loads so the error can be read and dismissed.
const open = computed(() => true)
const ownCustomer = computed(() => props.customer?.owner_id === props.actor?.user_id)
const canEdit = computed(() => {
  if (!props.customer || !props.actor) return false
  if (typeof props.customer.permissions?.can_edit === 'boolean') return props.customer.permissions.can_edit
  if (['company_leader', 'department_manager'].includes(props.actor.role)) return true
  if (props.actor.role === 'salesperson') return ownCustomer.value
  return props.actor.role === 'marketing' && ownCustomer.value && props.customer.created_by_id === props.actor.user_id
})
const canFollowup = computed(() => {
  if (!props.customer || !props.actor) return false
  if (typeof props.customer.permissions?.can_followup === 'boolean') return props.customer.permissions.can_followup
  if (['marketing', 'system_admin'].includes(props.actor.role)) return false
  if (props.actor.role === 'salesperson') return ownCustomer.value
  if (props.actor.role === 'presales_support') return props.customer.need_support && props.customer.support_assignee_id === props.actor.user_id
  return true
})
const annotationOnly = computed(() => ['decision_maker', 'presales_support'].includes(props.actor?.role))
const followupTitle = computed(() => props.actor?.role === 'decision_maker' ? '新增批示' : props.actor?.role === 'presales_support' ? '技术反馈' : '新增跟进')
const logs = computed(() => props.customer?.followup_logs || [])
const userName = id => props.users.find(user => user.user_id === id)?.name || id || '--'
const missingAmount = computed(() => !Object.prototype.hasOwnProperty.call(props.customer || {}, 'estimated_amount'))

function resetFollowup() {
  Object.assign(followup, { followup_method: '电话', content: '', result: '需再跟进', next_plan: '', next_followup_at: '', stage_after: '' })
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
            <p>{{ error || '未找到可见客户，请关闭后重新选择。' }}</p>
            <button type="button" class="btn btn-secondary" @click="close">关闭详情</button>
          </div>
          <div v-else-if="customer" class="drawer-scroll">
            <section class="identity-section">
              <div class="customer-monogram">{{ customer.customer_name?.slice(0, 1) }}</div>
              <div class="identity-copy">
                <h2 id="customer-drawer-title">{{ customer.customer_name }}</h2>
                <div class="identity-tags"><span class="type-pill">{{ customer.customer_type }}</span><span class="stage-pill">{{ customer.stage }}</span><span class="priority-pill" :class="{ high: customer.priority === '高' }"><i></i>{{ customer.priority }}优先级</span></div>
              </div>
            </section>

            <section class="profile-section">
              <div class="section-heading">
                <h3>基本信息</h3>
                <span :title="canEdit ? '编辑客户档案' : '当前身份对该客户仅有只读权限'">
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
                  <div><dt>建档日期</dt><dd>{{ formatDate(customer.start_date) }}</dd></div>
                  <div><dt>预计金额 <small>万元</small></dt><dd class="amount-value" :class="{ restricted: missingAmount }">{{ missingAmount ? '--' : formatAmount(customer.estimated_amount) }}<small v-if="missingAmount">权限受限</small></dd></div>
                  <div><dt>最近跟进</dt><dd>{{ formatDateTime(customer.last_followup_at) }}</dd></div>
                  <div><dt>下次跟进</dt><dd :class="{ overdue: customer.overdue_days > 0 }">{{ formatDate(customer.next_followup_at) }}<small v-if="customer.overdue_days > 0" class="overdue-note">逾期 {{ customer.overdue_days }} 天</small></dd></div>
                </dl>
                <div v-if="customer.remark" class="remark-block"><span>备注</span><p>{{ customer.remark }}</p></div>
                <div v-if="customer.need_support" class="support-callout"><Icon name="support" :size="19" /><div><strong>待技术支持</strong><span v-if="customer.support_assignee_id">{{ userName(customer.support_assignee_id) }}</span><p>{{ customer.support_detail }}</p></div></div>
              </template>
            </section>

            <AssignmentEditor :customer="customer" :actor="actor" :users="users" :departments="departments" :saving="saving" @submit="emit('save-assignment', $event)"/>
            <p v-if="error && !editing" class="followup-alert" role="alert">{{ error }}</p>
            <section class="timeline-section">
              <div class="section-heading"><h3>跟进记录 <span class="count-pill">{{ logs.length }}</span></h3><span class="timezone-note">北京时间</span></div>
              <div class="quick-followup" :class="{ disabled: !canFollowup }">
                <button type="button" class="quick-followup-toggle" :aria-expanded="canFollowup && followupOpen" :disabled="!canFollowup" :title="!canFollowup ? '当前身份无新增跟进权限' : ''" @click="followupOpen = !followupOpen">
                  <span><Icon :name="canFollowup ? 'plus' : 'lock'" :size="17" />{{ canFollowup ? followupTitle : '当前身份仅可查看跟进' }}</span><Icon v-if="canFollowup" name="chevron-down" :size="17" :class="{ rotated: followupOpen }" />
                </button>
                <form v-if="canFollowup && followupOpen" class="followup-form" @submit.prevent="submitFollowup">
                  <fieldset :disabled="saving">
                    <div class="two-columns">
                      <div class="field"><label for="followup-method">跟进方式</label><select id="followup-method" v-model="followup.followup_method"><option v-for="method in FOLLOWUP_METHODS" :key="method">{{ method }}</option></select></div>
                      <div class="field"><label for="followup-result">跟进结果</label><select id="followup-result" v-model="followup.result"><option v-for="result in FOLLOWUP_RESULTS" :key="result">{{ result }}</option></select></div>
                    </div>
                    <div class="field"><label for="followup-content">{{ actor?.role === 'decision_maker' ? '批示内容' : actor?.role === 'presales_support' ? '技术反馈' : '本次沟通' }} <span class="required">*</span></label><textarea id="followup-content" v-model="followup.content" rows="3" maxlength="10000" required placeholder="记录沟通要点、客户反馈或待办事项"></textarea></div>
                    <div class="field"><label for="followup-plan">下一步计划</label><input id="followup-plan" v-model="followup.next_plan" maxlength="500" placeholder="具体行动安排（选填）" /></div>
                    <div class="two-columns">
                      <div class="field"><label for="followup-next-date">{{ annotationOnly ? '建议跟进日期' : '下次跟进' }}</label><input id="followup-next-date" v-model="followup.next_followup_at" type="date" /></div>
                      <div v-if="!annotationOnly" class="field"><label for="followup-stage">更新阶段</label><select id="followup-stage" v-model="followup.stage_after"><option value="">保持当前阶段</option><option v-for="stage in STAGES" :key="stage">{{ stage }}</option></select></div>
                    </div>
                  </fieldset>
                  <p v-if="localError || (error && !editing)" class="followup-alert" role="alert">{{ localError || error }}</p>
                  <div class="followup-submit"><button class="btn btn-primary" type="submit" :disabled="saving"><Icon :name="saving ? 'refresh' : 'check'" :size="16" />{{ saving ? '提交中…' : '保存记录' }}</button></div>
                </form>
              </div>

              <ol v-if="logs.length" class="timeline">
                <li v-for="(log, index) in logs" :key="log.log_id" class="timeline-entry">
                  <span class="timeline-dot" :class="{ latest: index === 0 }"><Icon name="message" :size="12" /></span>
                  <div class="timeline-header"><strong>{{ userName(log.operator_id) }}</strong><span class="method-pill">{{ log.followup_method }}</span><time>{{ formatDateTime(log.followup_date) }}</time></div>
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
.crm-drawer-mask { position: fixed; inset: 0; z-index: 90; background: rgb(30 18 45 / 30%); backdrop-filter: blur(2px); display: flex; justify-content: flex-end; }
.crm-drawer { width: min(660px, 100vw); height: 100%; background: #fff; box-shadow: -14px 0 70px #23132a1c; outline: none; display: flex; flex-direction: column; color: #2b2336; }
.drawer-top { min-height: 68px; padding: 0 30px; display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #ede8f2; flex-shrink: 0; }
.drawer-eyebrow { display: flex; align-items: center; gap: 9px; font-size: 14px; font-weight: 550; color: #8a7e96; }
.close-drawer { color: #8c8295; }
.drawer-scroll { flex: 1; overflow: auto; padding: 28px 30px 35px; overscroll-behavior: contain; }
.identity-section { display: flex; gap: 15px; align-items: flex-start; margin-bottom: 29px; }
.customer-monogram { width: 54px; height: 54px; flex-shrink: 0; border-radius: 14px; background: linear-gradient(135deg, #f4e6ff, #eaddf8); color: #7e22ce; display: grid; place-items: center; font-size: 25px; font-weight: 600; }
.identity-copy { min-width: 0; }
.identity-copy h2 { font-size: 22px; font-weight: 650; line-height: 1.4; letter-spacing: -.4px; margin: 0 0 11px; overflow-wrap: anywhere; }
.identity-tags { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.type-pill, .stage-pill, .priority-pill { display: inline-flex; align-items: center; gap: 5px; border-radius: 5px; padding: 4px 8px; font-size: 12px; line-height: 1.5; white-space: nowrap; }
.type-pill { background: #f1eafa; color: #7638a2; }
.stage-pill { color: #567d73; background: #edf6f2; }
.priority-pill { color: #958290; background: #f6f4f7; }
.priority-pill i { width: 5px; height: 5px; border-radius: 50%; background: currentColor; }
.priority-pill.high { background: #fff4ed; color: #c8763d; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 18px; }
.section-heading h3 { margin: 0; font-size: 16px; font-weight: 650; display: flex; align-items: center; gap: 8px; }
.edit-toggle { font-size: 14px; min-height: 32px; padding: 6px 9px; color: #7e22ce; background: transparent; border: 0; }
.edit-toggle:hover:not(:disabled), .edit-toggle.selected { background: #f5eefb; }
.edit-toggle:disabled { color: #a297aa; cursor: not-allowed; }
.profile-section { padding-bottom: 27px; border-bottom: 1px solid #eee8f4; }
.profile-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 21px 25px; margin: 0; }
.profile-grid > div { min-width: 0; }
.profile-grid dt { font-size: 12px; line-height: 1.5; color: #9c90a5; margin-bottom: 7px; }
.profile-grid dt small { font-size: 12px; margin-left: 4px; }
.profile-grid dd { margin: 0; font-size: 14px; line-height: 1.55; overflow-wrap: anywhere; color: #4e4359; }
.profile-grid dd.amount-value { font-weight: 600; font-variant-numeric: tabular-nums; color: #6b21a8; font-size: 17px; }
.profile-grid dd.amount-value.restricted { color: #8c8296; font-size: 14px; font-weight: 400; }
.amount-value small { color: #a295ae; font-size: 12px; margin-left: 8px; font-weight: 400; }
.owner-value { display: flex; align-items: center; gap: 7px; }
.tiny-avatar { display: inline-grid; place-items: center; width: 23px; height: 23px; border-radius: 50%; background: #eee8f4; color: #8b6ba1; font-size: 12px; }
.profile-grid dd.overdue { color: #cc4b5c; }
.overdue-note { display: inline-block; font-size: 12px; margin-left: 8px; background: #fff0f1; border-radius: 4px; padding: 1px 5px; }
.remark-block { margin-top: 21px; font-size: 14px; background: #faf9fc; padding: 13px 15px; border-radius: 9px; }
.remark-block > span { color: #9c90a5; font-size: 12px; }
.remark-block p { line-height: 1.7; margin: 5px 0 0; white-space: pre-wrap; }
.support-callout { display: flex; align-items: flex-start; gap: 10px; padding: 14px 15px; margin-top: 15px; background: #fbf5ff; border: 1px solid #ede0f6; border-radius: 9px; color: #8a44b5; }
.support-callout > svg { margin-top: 2px; flex-shrink: 0; }
.support-callout strong { font-size: 14px; font-weight: 600; }
.support-callout span { font-size: 12px; margin-left: 10px; color: #a17eb7; }
.support-callout p { margin: 6px 0 0; font-size: 14px; line-height: 1.65; color: #7c638d; white-space: pre-wrap; }
.timeline-section { padding-top: 27px; }
.count-pill { font-size: 12px; font-weight: 500; color: #9b8ba9; background: #f4f0f7; padding: 1px 7px; border-radius: 5px; }
.timezone-note { font-size: 12px; color: #a497ad; }
.quick-followup { background: #fcfaff; border: 1px solid #e7daef; border-radius: 11px; overflow: hidden; margin-bottom: 26px; }
.quick-followup.disabled { background: #faf9fb; border-color: #ede9f1; }
.quick-followup-toggle { display: flex; align-items: center; justify-content: space-between; width: 100%; background: transparent; border: 0; padding: 14px 16px; font-family: inherit; font-size: 14px; font-weight: 600; color: #7e22ce; cursor: pointer; }
.quick-followup-toggle > span { display: flex; align-items: center; gap: 7px; }
.quick-followup-toggle:disabled { cursor: not-allowed; color: #a297aa; }
.quick-followup-toggle > svg { transition: transform .2s; }
.quick-followup-toggle > svg.rotated { transform: rotate(180deg); }
.followup-form { padding: 0 16px 16px; }
.followup-form fieldset { border: 0; padding: 0; margin: 0; min-width: 0; display: flex; flex-direction: column; gap: 14px; }
.two-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.field { display: flex; flex-direction: column; gap: 7px; min-width: 0; }
.field label { font-size: 14px; line-height: 1.5; color: #897994; font-weight: 500; }
.field input, .field textarea, .field select { width: 100%; box-sizing: border-box; font: inherit; font-size: 14px; border: 1px solid #e7ddec; border-radius: 7px; padding: 9px 10px; background: #fff; outline: none; line-height: 1.55; color: #4b3d55; min-height: 40px; }
.field textarea { resize: vertical; min-height: 88px; }
.field input:focus, .field textarea:focus, .field select:focus { border-color: #aa76cd; box-shadow: 0 0 0 3px #f2e7fa; }
.field input::placeholder, .field textarea::placeholder { color: #b0a2b9; }
.required { color: #c5556c; }
.followup-submit { display: flex; justify-content: flex-end; margin-top: 15px; }
.followup-submit button { min-height: 38px; font-size: 14px; }
.followup-alert { color: #bb3551; font-size: 14px; margin: 12px 0 0; }
.timeline { list-style: none; padding: 0 0 0 12px; margin: 0; }
.timeline-entry { position: relative; padding: 0 0 27px 26px; border-left: 1px solid #e8deef; }
.timeline-entry:last-child { border-left-color: transparent; padding-bottom: 0; }
.timeline-dot { position: absolute; width: 23px; height: 23px; left: -12px; top: -1px; border-radius: 50%; background: #f7f2fa; color: #bc9fd0; display: grid; place-items: center; border: 3px solid white; box-sizing: border-box; }
.timeline-dot.latest { background: #7e22ce; color: #fff; }
.timeline-header { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; min-height: 22px; }
.timeline-header strong { font-size: 14px; line-height: 1.5; font-weight: 550; }
.timeline-header > time { margin-left: auto; font-size: 12px; color: #a395ad; font-variant-numeric: tabular-nums; }
.method-pill { font-size: 12px; background: #f5f2f8; color: #a18dae; border-radius: 4px; padding: 2px 6px; }
.timeline-content { font-size: 14px; line-height: 1.8; color: #6b5b76; margin: 10px 0 10px; white-space: pre-wrap; overflow-wrap: anywhere; }
.timeline-result { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; font-size: 12px; color: #8d769c; }
.timeline-result > span:first-child { border: 1px solid #ece3f2; border-radius: 4px; padding: 2px 7px; }
.stage-result { display: inline-flex; align-items: center; gap: 4px; }
.next-plan { margin-top: 11px; display: flex; gap: 7px; align-items: flex-start; background: #f9f7fc; padding: 10px 11px; border-radius: 7px; color: #a58bb6; }
.next-plan > svg { margin-top: 4px; flex-shrink: 0; }
.next-plan > div { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
.next-plan span { font-size: 14px; line-height: 1.6; color: #8c739e; }
.next-plan time { font-size: 12px; color: #ab98b9; }
.timeline-empty { color: #b0a1ba; min-height: 120px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; font-size: 14px; }
.drawer-loading { flex: 1; display: flex; align-items: center; justify-content: center; gap: 12px; font-size: 14px; color: #9687a1; }
.drawer-error-state { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 35px; text-align: center; }
.error-state-icon { width: 60px; height: 60px; border-radius: 16px; display: grid; place-items: center; color: #b64c65; background: #fff2f5; }
.drawer-error-state h2 { margin: 20px 0 8px; font-size: 18px; line-height: 1.5; font-weight: 600; }
.drawer-error-state p { margin: 0 0 22px; font-size: 14px; line-height: 1.8; color: #8b7c97; max-width: 360px; }
.loading-ring { height: 22px; width: 22px; border: 2px solid #efe3f7; border-top-color: #8c40c0; border-radius: 50%; animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.detail-slide-enter-active, .detail-slide-leave-active { transition: opacity .2s ease; }
.detail-slide-enter-active .crm-drawer, .detail-slide-leave-active .crm-drawer { transition: transform .25s ease; }
.detail-slide-enter-from, .detail-slide-leave-to { opacity: 0; }
.detail-slide-enter-from .crm-drawer, .detail-slide-leave-to .crm-drawer { transform: translateX(100%); }
@media (max-width: 540px) {
  .drawer-top { padding: 0 20px; }
  .drawer-scroll { padding: 24px 20px; }
  .identity-copy h2 { font-size: 20px; }
  .profile-grid { gap: 19px 14px; }
  .timeline-header > time { width: 100%; margin-left: 0; }
  .timeline-entry { padding-left: 21px; }
  .two-columns { gap: 10px; }
}
@media (prefers-reduced-motion: reduce) { *, .crm-drawer { transition: none !important; } .loading-ring { animation: none; } }
</style>
