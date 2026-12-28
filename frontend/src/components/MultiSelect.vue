<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import Icon from './Icon.vue'

const values = defineModel({ type: Array, default: () => [] })
const props = defineProps({ placeholder: String, closeOnOption: String, options: { type: Array, required: true } })
const root = ref(null)
const button = ref(null)
const panel = ref(null)
const open = ref(false)
const placement = ref({})
const panelId = useId()
const options = computed(() => props.options.map(item => typeof item === 'string' ? { value: item, label: item } : item))
const selected = computed(() => options.value.filter(item => values.value.includes(item.value)).map(item => item.label))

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
      :aria-label="placeholder" :aria-expanded="open" :aria-controls="panelId"
      :title="selected.join('、') || placeholder" @click="toggle">
      <span>{{ selected.length === 1 ? selected[0] : selected.length ? `${placeholder} (${selected.length})` : placeholder }}</span>
      <Icon name="chevron-down" :size="14"/>
    </button>
    <div v-if="open" :id="panelId" ref="panel" class="multi-options" :style="placement"
      role="group" :aria-label="placeholder + '选项'">
      <label v-for="item in options" :key="item.value"><input v-model="values" type="checkbox" :value="item.value" @change="onOptionChange($event, item.value)"/><span>{{ item.label }}</span></label>
      <div class="multi-footer"><button type="button" :disabled="!values.length" @click="values = []">清空</button></div>
    </div>
  </div>
</template>

<style scoped>
.multi-select{position:relative;min-width:0}
.multi-trigger{width:100%;justify-content:space-between;gap:5px;height:34px;padding:5px 9px;border-color:var(--border-strong);border-radius:var(--control-radius);font-size:14px;line-height:22px;font-weight:400;color:var(--text-body)}
.multi-trigger:hover:not(:disabled){border-color:var(--border-strong)}
.multi-trigger:focus-visible:not(:disabled){border-color:var(--brand);outline:2px solid var(--brand-subtle);outline-offset:0}
.multi-trigger span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.multi-trigger svg{flex:none}
.multi-options{position:absolute;top:calc(100% + 4px);left:0;min-width:max(100%,158px);max-height:265px;overflow:auto;overscroll-behavior:contain;z-index:12;background:var(--surface);border:1px solid var(--border-strong);border-radius:var(--radius);padding:4px 0;box-shadow:0 4px 14px rgb(17 24 39 / 10%)}
.multi-options > label{display:flex;align-items:center;justify-content:flex-start;gap:8px;min-height:34px;padding:6px 12px;cursor:pointer;font-size:14px;font-weight:400;line-height:22px}
.multi-options > label:is(:hover,:focus-within){background:var(--surface-hover)}
.multi-options input[type="checkbox"]{width:16px;height:16px;min-width:16px;min-height:16px;flex:0 0 auto;margin:0;padding:0;accent-color:var(--brand)}
.multi-options > label span{min-width:0;overflow-wrap:anywhere}
.multi-footer{padding:3px 8px 0;border-top:1px solid var(--border)}
.multi-footer button{border:0;border-radius:var(--control-radius);background:none;color:var(--brand);font-size:13px;padding:3px 6px}
.multi-footer button:hover:not(:disabled){background:var(--surface-hover)}
</style>
