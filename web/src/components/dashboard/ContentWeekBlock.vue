<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { contentApi, type ContentWeek } from '@/api/content'
import { UiCard } from '@/components/ui'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** The week of the content plan on the dashboard (targetologist, SMM; owner 17.12.2026) */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const d = ref<ContentWeek | null>(null)
onMounted(async () => { d.value = await contentApi.week().catch(() => null) })
const total = computed(() => (d.value?.summary ?? []).reduce((a, s) => ({ plan: a.plan + s.plan, done: a.done + s.done }), { plan: 0, done: 0 }))
const pct = (p: number, n: number) => (p ? Math.min(100, Math.round((n * 100) / p)) : 0)
</script>

<template>
  <UiCard v-if="d" class="cw" data-testid="dash-content">
    <div class="cw-h">
      <h2>{{ t('nav.content') }} · {{ dmy(d.week_start, loc).slice(0, 5) }}–{{ dmy(d.week_end, loc).slice(0, 5) }}</h2>
      <span class="sp" />
      <RouterLink to="/content-plan" class="cw-l">{{ t('nv.dash.open') }}</RouterLink>
    </div>
    <p v-if="!d.summary.length" class="muted m0">{{ t('nv.content.empty') }}</p>
    <div v-else class="cw-g">
      <div class="cw-t tot"><span>{{ t('nv.content.total') }}</span><b class="num">{{ total.done }} / {{ total.plan }}</b><i class="bar"><i :style="{ width: `${pct(total.plan, total.done)}%` }" /></i></div>
      <div v-for="s in d.summary" :key="s.format" class="cw-t"><span>{{ s.format }}</span><b class="num">{{ s.done }} / {{ s.plan }}</b><i class="bar"><i :style="{ width: `${pct(s.plan, s.done)}%` }" /></i></div>
    </div>
  </UiCard>
</template>

<style scoped>
.cw { margin-top: 16px }
.cw-h { display: flex; align-items: center; gap: 8px; margin-bottom: 12px }
.cw-h h2 { margin: 0; font-size: 17px }
.cw-l { font-size: 13.5px; font-weight: 600 }
.cw-g { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px }
.cw-t { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; display: grid; gap: 4px; min-width: 0 }
.cw-t span { font-size: 12.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.cw-t b { font-size: 18px }
.cw-t.tot { border-color: var(--navy-600) }
.bar { display: block; height: 5px; border-radius: 3px; background: var(--line); overflow: hidden }
.bar i { display: block; height: 100%; background: var(--ok, #14703f) }
</style>
