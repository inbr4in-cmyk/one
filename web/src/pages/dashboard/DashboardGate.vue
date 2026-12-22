<script setup lang="ts">
import { firstName } from '@/utils/name'
import { computed, defineAsyncComponent } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiSegmented } from '@/components/ui'
import { useAuthStore } from '@/stores/auth'

/**
 * One «Дашборд» for everybody, each role sees its own data (owner, 17.12.2026):
 * owner the school's dashboard, branch admin the branch's, methodist the methodist's, targetologist the ads.
 */
const DashboardPage = defineAsyncComponent(() => import('./DashboardPage.vue'))
const BranchDashPage = defineAsyncComponent(() => import('@/pages/branchdash/BranchDashPage.vue'))
const MethodistPage = defineAsyncComponent(() => import('@/pages/methodist/MethodistPage.vue'))
const SalesDashPage = defineAsyncComponent(() => import('@/pages/salesdash/SalesDashPage.vue'))
const AdsBlock = defineAsyncComponent(() => import('@/components/dashboard/AdsBlock.vue'))
const PlanTiles = defineAsyncComponent(() => import('@/components/dashboard/PlanTiles.vue'))
const ContentWeekBlock = defineAsyncComponent(() => import('@/components/dashboard/ContentWeekBlock.vue'))
const { t } = useI18n()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

type Tab = 'school' | 'branch' | 'methodist' | 'ads' | 'sales' | 'teacher'
const tabs = computed<Tab[]>(() => {
  const owner = !!auth.user?.roles.includes('owner')
  const out: Tab[] = []
  // owner 17.12.2026: everybody sees only their own dashboard; only the owner sees all of them (switch on top)
  if (owner) return ['school', 'branch', 'methodist']
  if (auth.can('methodist.view')) out.push('methodist')
  else if (auth.can('branchdash.view')) out.push('branch')
  else if (auth.can('ads.view')) out.push('ads')
  else if (auth.can('crm.view')) out.push('sales') // owner 18.12.2026: sales see their own tasks
  else if (auth.user?.roles.includes('teacher')) out.push('teacher') // owner 22.12.2026
  return out
})
const tab = computed<Tab | ''>({
  get: () => {
    const q = route.query.tab as Tab | undefined
    return q && tabs.value.includes(q) ? q : tabs.value[0] ?? ''
  },
  set: (v) => { if (v) void router.replace({ query: { ...route.query, tab: v } }) },
})
const opts = computed(() => tabs.value.map((k) => ({ value: k, label: t(`nv.dash.tabs.${k}`) })))
</script>

<template>
  <UiSegmented v-if="tabs.length > 1" v-model="tab" :options="opts" class="dg-tabs" data-testid="dash-tabs" />
  <DashboardPage v-if="tab === 'school'" />
  <BranchDashPage v-else-if="tab === 'branch'" />
  <MethodistPage v-else-if="tab === 'methodist'" />
  <SalesDashPage v-else-if="tab === 'sales'" />
  <SalesDashPage v-else-if="tab === 'teacher'" teacher />
  <div v-else-if="tab === 'ads'">
    <div class="ph"><div><h1>{{ t('nv.dash.hello', { name: firstName(auth.user?.full_name) }) }}</h1></div></div>
    <PlanTiles />
    <AdsBlock />
    <ContentWeekBlock v-if="auth.can('content.view')" />
  </div>
  <div v-else class="ph"><div><h1>{{ t('nv.dash.hello', { name: firstName(auth.user?.full_name) }) }}</h1></div></div>
</template>

<style scoped>
.dg-tabs { margin-bottom: 14px }
</style>
