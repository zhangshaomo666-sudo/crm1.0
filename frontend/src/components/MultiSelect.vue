<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import Icon from './Icon.vue'

const values = defineModel({ type: Array, default: () => [] })
const props = defineProps({
  placeholder: String,
  closeOnOption: String,
  single: Boolean,
  options: { type: Array, default: () => [] },
  groups: { type: Array, default: () => [] },
})
const root = ref(null)
const button = ref(null)
const panel = ref(null)
const open = ref(false)
const placement = ref({})
const panelId = useId()
const normalizeOption = item => (typeof item === 'string' ? { value: item, label: item } : item)
const normalizedGroups = computed(() => {
  if (props.groups.length) {
    return props.groups
      .map(group => ({ label: group.label || '', options: (group.options || []).map(normalizeOption) }))
      .filter(group => group.options.length > 0)
  }
  const list = props.options.map(normalizeOption)
  return list.length ? [{ label: '', options: list }] : []
})
const showGroupHeaders = computed(() => normalizedGroups.value.length > 1)
const flatOptions = computed(() => normalizedGroups.value.flatMap(group => group.options))
const selected = computed(() => flatOptions.value.filter(item => values.value.includes(item.value)).map(item => item.label))

function dismiss(event) {
  if (!root.value?.contains(event.target)) open.value = false
}
function close(event) {
  if (!open.value) return
  event.stopPropagation()
  closePanel()
}
function closePanel() {
  open.value = false
  button.value?.focus()
}
function onOptionChange(event, value) {
  if (props.single) {
    values.value = event.target.checked ? [value] : []
    closePanel()
  }
  if (event.target.checked && value === props.closeOnOption) closePanel()
}
function alignPanel() {
  if (!panel.value || !root.value) return
  const anchor = root.value.getBoundingClientRect()
  const scrollport = root.value.closest('.modal, .drawer-scroll')?.getBoundingClientRect()
  const top = Math.max(scrollport?.top ?? 0, 0) + 8
  const bottom = Math.min(scrollport?.bottom ?? window.innerHeight, window.innerHeight) - 8
  if (anchor.bottom < top || anchor.top > bottom) {
    open.value = false
    return
  }
  const below = bottom - anchor.bottom - 4
  const above = anchor.top - top - 4
  const preferredHeight = Math.min(panel.value.scrollHeight + 2, 265)
  const opensUp = below < preferredHeight && above > below
  const width = panel.value.offsetWidth
  placement.value = {
    left: Math.max(8 - anchor.left, Math.min(0, document.documentElement.clientWidth - 8 - anchor.left - width)) + 'px',
    maxHeight: Math.max(0, Math.min(preferredHeight, opensUp ? above : below)) + 'px',
    top: opensUp ? 'auto' : 'calc(100% + 4px)',
    bottom: opensUp ? 'calc(100% + 4px)' : 'auto',
  }
}
async function toggle() {
  open.value = !open.value
  if (open.value) { placement.value = {}; await nextTick(); alignPanel() }
}
onMounted(() => {
  document.addEventListener('pointerdown', dismiss)
  window.addEventListener('resize', alignPanel)
  window.addEventListener('scroll', alignPanel, true)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', dismiss)
  window.removeEventListener('resize', alignPanel)
  window.removeEventListener('scroll', alignPanel, true)
})
</script>

<template>
  <div ref="root" class="multi-select" @keydown.esc="close">
    <button ref="button" type="button" class="btn btn-secondary multi-trigger"
      :class="{ 'has-value': values.length > 0 }"
      :aria-label="placeholder" :aria-expanded="open" :aria-controls="panelId"
      :title="selected.join('、') || placeholder" @click="toggle">
      <span>{{ selected.length === 1 ? selected[0] : selected.length ? `${placeholder} (${selected.length})` : placeholder }}</span>
      <Icon name="chevron-down" :size="14"/>
    </button>
    <div v-if="open" :id="panelId" ref="panel" class="multi-options" :style="placement"
      role="group" :aria-label="placeholder + '选项'">
      <template v-for="(group, groupIndex) in normalizedGroups" :key="group.label || groupIndex">
        <div v-if="showGroupHeaders && group.label" class="multi-group-label" role="presentation">{{ group.label }}</div>
        <label v-for="item in group.options" :key="`${groupIndex}:${item.value}`"><input v-model="values" type="checkbox" :value="item.value" @change="onOptionChange($event, item.value)"/><span>{{ item.label }}</span></label>
      </template>
      <div class="multi-footer"><button type="button" :disabled="!values.length" @click="values = []">清空</button></div>
    </div>
  </div>
</template>

<style scoped>
.multi-select{position:relative;min-width:0}
.multi-trigger{width:100%;justify-content:space-between;gap:5px;height:var(--control-height,32px);min-height:var(--control-height,32px);padding:4px 9px;border-color:var(--border-strong);border-radius:var(--control-radius);font-size:13px;line-height:20px;font-weight:400;color:var(--text-body)}
.multi-trigger.has-value{border-color:var(--brand);background:var(--brand-subtle);color:var(--brand);font-weight:500}
.multi-trigger:hover:not(:disabled){border-color:var(--brand)}
.multi-trigger:focus-visible:not(:disabled){border-color:var(--brand);outline:2px solid var(--brand-subtle);outline-offset:0}
.multi-trigger span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.multi-trigger svg{flex:none;color:var(--text-faint)}
.multi-trigger.has-value svg{color:var(--brand)}
.multi-options{position:absolute;top:calc(100% + 4px);left:0;min-width:max(100%,168px);max-height:265px;overflow:auto;overscroll-behavior:contain;z-index:12;background:var(--surface);border:1px solid var(--border-strong);border-radius:var(--radius);padding:4px 0;box-shadow:0 4px 14px rgb(17 24 39 / 10%)}
.multi-options > label{display:flex;align-items:center;justify-content:flex-start;gap:8px;min-height:32px;padding:5px 12px;cursor:pointer;font-size:13px;font-weight:400;line-height:20px}
.multi-group-label{padding:6px 12px 3px;font-size:11px;font-weight:600;color:var(--text-muted);line-height:16px;user-select:none}
.multi-options > .multi-group-label:not(:first-child){margin-top:4px;border-top:1px solid var(--border);padding-top:7px}
.multi-options > label:is(:hover,:focus-within){background:var(--surface-hover)}
.multi-options input[type="checkbox"]{width:15px;height:15px;min-width:15px;min-height:15px;flex:0 0 auto;margin:0;padding:0;accent-color:var(--brand)}
.multi-options > label span{min-width:0;overflow-wrap:anywhere}
.multi-footer{padding:4px 8px 2px;border-top:1px solid var(--border);display:flex;justify-content:flex-end}
.multi-footer button{border:0;border-radius:var(--control-radius);background:none;color:var(--brand);font-size:12px;padding:3px 8px}
.multi-footer button:hover:not(:disabled){background:var(--surface-hover)}
</style>
