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
 * Who has several (the owner) switches between them on top.
 */
const DashboardPage = defineAsyncComponent(() => import('./DashboardPage.vue'))
const BranchDashPage = defineAsyncComponent(() => import('@/pages/branchdash/BranchDashPage.vue'))
const MethodistPage = defineAsyncComponent(() => import('@/pages/methodist/MethodistPage.vue'))
const AdsBlock = defineAsyncComponent(() => import('@/components/dashboard/AdsBlock.vue'))
const ContentWeekBlock = defineAsyncComponent(() => import('@/components/dashboard/ContentWeekBlock.vue'))
const { t } = useI18n()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

type Tab = 'school' | 'branch' | 'methodist' | 'ads'
const tabs = computed<Tab[]>(() => {
  const owner = !!auth.user?.roles.includes('owner')
  const out: Tab[] = []
  if (owner) out.push('school')
  if (auth.can('branchdash.view')) out.push('branch')
  if (auth.can('methodist.view')) out.push('methodist')
  if (!owner && auth.can('ads.view')) out.push('ads') // the owner sees the ads on the school's dashboard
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
  <div v-else-if="tab === 'ads'">
    <div class="ph"><div><h1>{{ t('nv.dash.hello', { name: firstName(auth.user?.full_name) }) }}</h1></div></div>
    <AdsBlock />
    <ContentWeekBlock v-if="auth.can('content.view')" />
  </div>
  <div v-else class="ph"><div><h1>{{ t('nv.dash.hello', { name: firstName(auth.user?.full_name) }) }}</h1></div></div>
</template>

<style scoped>
.dg-tabs { margin-bottom: 14px }
</style>
