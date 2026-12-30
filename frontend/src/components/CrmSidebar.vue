<script setup>
import Icon from './Icon.vue'
import logo from '../assets/tsingwin-logo.png'

defineProps({ mobileOpen: Boolean, auditOnly: Boolean, branding: Object })
defineEmits(['navigate'])
</script>

<template>
  <aside id="crm-sidebar" class="sidebar crm-sidebar" :class="{ 'mobile-open': mobileOpen }" aria-label="侧边栏">
    <div class="sidebar-brand"><img :src="branding?.logo_path || logo" :alt="branding?.company_name || 'TsingWin'" /></div>
    <nav class="sidebar-navigation" aria-label="主导航">
      <button type="button" class="sidebar-module" aria-current="page" @click="$emit('navigate', auditOnly ? 'audit' : 'customers')">
        <Icon name="contact" :size="20" /> {{ branding?.entity_label || '客户' }}管理
      </button>
    </nav>
  </aside>
</template>

<style scoped>
.crm-sidebar {
  position: fixed;
  inset: 0 auto 0 0;
  width: var(--sidebar-width);
  background: var(--surface);
  border-right: 1px solid var(--border);
  z-index: 30;
}
.sidebar-brand {
  display: flex;
  align-items: center;
  padding: 0 18px;
  height: var(--topbar-height);
  border-bottom: 1px solid var(--border);
}
.sidebar-brand img { display: block; width: auto; height: auto; max-width: 174px; max-height: 34px; object-fit: contain; }
.sidebar-navigation { padding: 18px 12px; }
.sidebar-module {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 40px;
  padding: 0 12px;
  border: 0;
  border-radius: var(--radius);
  background: var(--brand);
  color: var(--surface);
  font-size: 14px;
  font-weight: 600;
  text-align: left;
}
.sidebar-module:hover { background: var(--brand-hover); }
.sidebar-module:active { background: var(--brand-pressed); }
@media (max-width: 760px) {
  .crm-sidebar { transform: translateX(-100%); visibility: hidden; }
  .crm-sidebar.mobile-open { transform: translateX(0); visibility: visible; }
}
</style>
