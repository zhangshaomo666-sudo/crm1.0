<script setup>
import { computed } from 'vue'

const props = defineProps({
  name: { type: String, default: 'layout' },
  size: { type: [Number, String], default: 20 },
  strokeWidth: { type: [Number, String], default: 1.8 },
})

const paths = {
  building: ['M4 21V7l8-4 8 4v14M2 21h20M8 9h1m6 0h1M8 13h1m6 0h1M10 21v-4h4v4'],
  layout: ['M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
  dashboard: ['M3 13h7v8H3zM14 3h7v18h-7zM3 3h7v6H3z'],
  users: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 3a4 4 0 0 1 0 8M22 21v-2a4 4 0 0 0-3-3.87', 'M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z'],
  user: ['M20 21v-2a6 6 0 0 0-6-6h-4a6 6 0 0 0-6 6v2', 'M16 6a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z'],
  contact: ['M4 4h16v17H4zM8 2v4m8-4v4M7 16a5 5 0 0 1 10 0', 'M14.5 10.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z'],
  message: ['M21 11.5a8.5 8.5 0 0 1-8.5 8.5 9 9 0 0 1-4-.9L3 21l1.9-5.5a9 9 0 0 1-.9-4A8.5 8.5 0 0 1 12.5 3H13a8.5 8.5 0 0 1 8 8v.5Z', 'M8 11h8M8 14h5'],
  calendar: ['M4 5h16v16H4zM4 10h16M8 3v4m8-4v4M8 14h2m4 0h2m-8 3h2'],
  file: ['M14 2H5v20h14V7l-5-5Zm0 0v6h5M8 12h8M8 16h8'],
  chart: ['M3 3v18h18M7 14l4-4 4 2 6-8M17 4h4v4'],
  'chevron-down': ['m6 9 6 6 6-6'],
  'chevron-up': ['m6 15 6-6 6 6'],
  'chevron-left': ['m15 18-6-6 6-6'],
  'chevron-right': ['m9 18 6-6-6-6'],
  search: ['M21 21l-4.35-4.35', 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z'],
  filter: ['M4 4h16l-6 7v7l-4 2v-9L4 4Z'],
  plus: ['M12 5v14M5 12h14'],
  x: ['m6 6 12 12M6 18 18 6'],
  clock: ['M12 8v5l3 2', 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z'],
  edit: ['m16 3 5 5M3 21l5-1L21 7a2.1 2.1 0 0 0-5-5L3 15v6Z'],
  check: ['m5 12 4 4L19 6'],
  refresh: ['M20 7a9 9 0 0 0-15-2L2 8m0-5v5h5M4 17a9 9 0 0 0 15 2l3-3m0 5v-5h-5'],
  'arrow-right': ['M4 12h16m-6-6 6 6-6 6'],
  lock: ['M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4M12 15v2'],
  briefcase: ['M3 7h18v14H3zM8 7V3h8v4M3 12a24 24 0 0 0 18 0M10 12v3h4v-3'],
  settings: ['m9 3-.7 2.2-2 .9-2.1-.5L2 9l1.5 1.7v2.6L2 15l2.2 3.4 2.1-.5 2 .9L9 21h6l.7-2.2 2-.9 2.1.5L22 15l-1.5-1.7v-2.6L22 9l-2.2-3.4-2.1.5-2-.9L15 3H9Z', 'M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z'],
  logout: ['M9 5H4v14h5M13 8l4 4-4 4m-5-4h13'],
  help: ['M9.1 8.5a3 3 0 0 1 5.8 1c0 2-3 2-3 4M12 17h.01', 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z'],
  sparkles: ['m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3ZM20 2v4m-2-2h4M3 18v4m-2-2h4'],
  menu: ['M4 6h16M4 12h16M4 18h16'],
  activity: ['M2 12h5l3-8 4 16 3-8h5'],
  dots: ['M5 12h.01M12 12h.01M19 12h.01'],
  phone: ['M22 16.9v3a2 2 0 0 1-2.2 2A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7l.5 3a2 2 0 0 1-.6 1.7L7.7 9.7a16 16 0 0 0 6.6 6.6l1.3-1.3a2 2 0 0 1 1.7-.6l3 .5a2 2 0 0 1 1.7 2Z'],
  mail: ['M3 5h18v14H3zM3 5l9 7 9-7'],
  shield: ['M12 2 3 6v6c0 5 9 10 9 10s9-5 9-10V6l-9-4Z', 'm8 12 3 3 5-5'],
  copy: ['M9 9h12v12H9zM15 5V3H3v12h2'],
  support: ['M4 14v-3a8 8 0 0 1 16 0v3M4 12H2v6h4v-6H4Zm16 0h2v6h-4v-6h2ZM20 18v2h-6'],
  alert: ['m12 3 10 18H2L12 3ZM12 9v5M12 17h.01'],
  wallet: ['M3 6h17v15H3V6Zm0 0 14-3v3M15 11h6v6h-6v-6ZM17 14h.01'],
}

const iconPaths = computed(() => paths[props.name] || ['M4 4h16v16H4z'])
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    :stroke-width="strokeWidth" stroke-linecap="round" stroke-linejoin="round"
    aria-hidden="true" focusable="false" class="app-icon">
    <path v-for="(path, index) in iconPaths" :key="index" :d="path" />
  </svg>
</template>

<style scoped>
.app-icon { flex: 0 0 auto; vertical-align: middle; }
</style>
