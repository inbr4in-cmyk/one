<script setup lang="ts">
import { firstName } from '@/utils/name'
import { computed, defineAsyncComponent } from 'vue'
import { useI18n } from 'vue-i18n'
import { useAuthStore } from '@/stores/auth'

/** Owner, 02.12.2026: the dashboard is shown to the admin only; the other roles get an empty page for now. */
const DashboardPage = defineAsyncComponent(() => import('./DashboardPage.vue'))
/** Targetologist (owner, 17.12.2026): only the ads block, without the school's money */
const AdsBlock = defineAsyncComponent(() => import('@/components/dashboard/AdsBlock.vue'))
const { t } = useI18n()
const auth = useAuthStore()
const admin = computed(() => !!auth.user?.roles.includes('owner'))
</script>

<template>
  <DashboardPage v-if="admin" />
  <div v-else-if="auth.can('ads.view')">
    <div class="ph"><div><h1>{{ t('nv.dash.hello', { name: firstName(auth.user?.full_name) }) }}</h1></div></div>
    <AdsBlock />
  </div>
  <div v-else class="ph"><div><h1>{{ t('nv.dash.hello', { name: firstName(auth.user?.full_name) }) }}</h1></div></div>
</template>
