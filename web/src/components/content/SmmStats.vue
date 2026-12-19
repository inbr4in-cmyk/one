<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiInput, UiModal, UiSegmented, UiSkeleton } from '@/components/ui'
import { SMM_FIELDS, smmApi, type SmmField, type SmmRow, type SmmStats } from '@/api/content'
import { useToastStore } from '@/stores/toast'
import type { Locale } from '@/i18n'
import { dmy, isoDate, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import { safeUrl } from '@/utils/url'

/** «Статистика» (ТЗ SMM v5 п. 6.3): one week by platform, 12 weeks of history, top posts, social leads in the CRM. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const data = ref<SmmStats | null>(null)
const week = ref(isoDate(schoolNow()))
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    data.value = await smmApi.stats(week.value)
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    loading.value = false
  }
}
onMounted(load)
function shift(days: number) {
  const d = new Date(`${data.value?.week_start ?? week.value}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  week.value = d.toISOString().slice(0, 10)
  load()
}
const span = computed(() => (data.value ? `${dmy(data.value.week_start, loc.value).slice(0, 5)} – ${dmy(data.value.week_end, loc.value)}` : ''))
const canPrev = computed(() => !!data.value && data.value.week_start > data.value.first)
const canNext = computed(() => !!data.value && data.value.week_end < isoDate(schoolNow()))
const n = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toLocaleString('ru-RU').replace(/,/g, ' '))

// ---- 12 weeks: one metric, bars per platform ----
const metric = ref<SmmField>('followers')
const metrics = computed(() => SMM_FIELDS.map((f) => ({ value: f, label: t(`nv.smm.f.${f}`) })))
const chart = computed(() => {
  const h = data.value?.history ?? []
  const weeks = [...new Set(h.map((x) => x.week))].sort()
  const plats = [...new Set(h.map((x) => x.platform))]
  const max = Math.max(1, ...h.map((x) => x[metric.value] ?? 0))
  return { weeks, plats, max, val: (w: string, p: string) => h.find((x) => x.week === w && x.platform === p)?.[metric.value] ?? null }
})

// ---- typing the numbers ----
const cur = ref<SmmRow | null>(null)
const f = reactive<Record<SmmField | 'check', string>>({ followers: '', posts: '', reach: '', views: '', likes: '', comments: '', saves: '', shares: '', check: '' })
const busy = ref(false)
function edit(r: SmmRow) {
  cur.value = r
  for (const k of SMM_FIELDS) f[k] = r[k] === null ? '' : String(r[k])
  f.check = r.check ?? ''
}
async function save() {
  if (!cur.value || !data.value) return
  const body: Record<string, number | null> = {}
  for (const k of SMM_FIELDS) {
    const v = f[k].replace(/[\s.,]/g, '')
    if (v && !/^\d+$/.test(v)) { toast.error(t('nv.smm.badNum', { f: t(`nv.smm.f.${k}`) })); return }
    body[k] = v ? Number(v) : null
  }
  busy.value = true
  try {
    await smmApi.saveStat({ week_start: data.value.week_start, platform: cur.value.platform, check: f.check.trim() || null, ...body })
    cur.value = null
    toast.ok(t('common.saved'))
    load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="toolbar wk">
    <UiButton size="sm" variant="ghost" icon="arrow" class="flip" :disabled="!canPrev" :aria-label="t('nv.content.prev')" @click="shift(-7)" />
    <b class="wk-t">{{ span }}</b>
    <UiButton size="sm" variant="ghost" icon="arrow" :disabled="!canNext" :aria-label="t('nv.content.next')" @click="shift(7)" />
  </div>
  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <div v-else class="stack" :class="{ dim: loading }">
    <UiCard flush>
      <div class="tw">
        <table class="tbl" data-testid="smm-stats">
          <thead><tr><th>{{ t('nv.smm.platform') }}</th><th v-for="k in SMM_FIELDS" :key="k" class="r">{{ t(`nv.smm.f.${k}`) }}</th><th v-if="data.can_edit" /></tr></thead>
          <tbody>
            <tr v-for="r in data.rows" :key="r.platform">
              <td><b>{{ r.platform }}</b><div v-if="r.check" class="chk"><UiChip tone="warn" small>{{ r.check }}</UiChip></div></td>
              <td v-for="k in SMM_FIELDS" :key="k" class="r num" :class="{ auto: r.auto.includes(k) }" :title="r.auto.includes(k) ? t('nv.smm.auto') : undefined">{{ n(r[k]) }}</td>
              <td v-if="data.can_edit"><UiButton size="sm" variant="ghost" icon="edit" :aria-label="t('common.edit')" @click="edit(r)" /></td>
            </tr>
          </tbody>
        </table>
      </div>
    </UiCard>

    <UiCard :title="t('nv.smm.history')">
      <UiSegmented v-model="metric" :options="metrics" :label="t('nv.smm.history')" size="sm" />
      <div v-if="chart.weeks.length" class="ch">
        <div v-for="w in chart.weeks" :key="w" class="ch-w">
          <div class="ch-b">
            <i v-for="(p, i) in chart.plats" :key="p" :class="`c${i}`" :style="{ height: `${((chart.val(w, p) ?? 0) * 100) / chart.max}%` }" :title="`${p}: ${n(chart.val(w, p))}`" />
          </div>
          <span>{{ dmy(w, loc).slice(0, 5) }}</span>
        </div>
      </div>
      <div class="lg"><span v-for="(p, i) in chart.plats" :key="p"><i :class="`c${i}`" /> {{ p }}</span></div>
    </UiCard>

    <div class="two">
      <UiCard :title="t('nv.smm.top')">
        <p v-if="!data.top.length" class="muted m0">{{ t('nv.smm.noTop') }}</p>
        <ol class="top">
          <li v-for="(m, i) in data.top" :key="i">
            <a v-if="safeUrl(m.permalink)" :href="safeUrl(m.permalink)!" target="_blank" rel="noopener noreferrer">{{ m.caption?.slice(0, 70) || m.kind }}</a>
            <span v-else>{{ m.caption?.slice(0, 70) || m.kind }}</span>
            <span class="muted sm"> · {{ dmy(m.posted_at, loc).slice(0, 5) }} · ♥ {{ n(m.likes) }} · 💬 {{ n(m.comments) }}</span>
          </li>
        </ol>
      </UiCard>
      <UiCard :title="t('nv.smm.avg')">
        <p v-if="!data.avg.length" class="muted m0">{{ t('nv.smm.noAvg') }}</p>
        <div v-for="a in data.avg" :key="a.kind + a.name" class="kv"><span>{{ a.name }} <span class="muted sm">· {{ t(`nv.smm.${a.kind}`) }}, {{ a.posts }}</span></span><b>♥ {{ n(a.likes) }}</b></div>
      </UiCard>
    </div>

    <UiCard :title="t('nv.smm.crm')">
      <p v-if="!data.crm.length" class="muted m0">{{ t('nv.smm.noCrm') }}</p>
      <table v-else class="tbl">
        <thead><tr><th>{{ t('nv.smm.source') }}</th><th class="r">{{ t('nv.smm.leads') }}</th><th class="r">{{ t('nv.smm.trials') }}</th><th class="r">{{ t('nv.smm.paid') }}</th></tr></thead>
        <tbody><tr v-for="c in data.crm" :key="c.source"><td>{{ c.name }}</td><td class="r num">{{ c.leads }}</td><td class="r num">{{ c.trials }}</td><td class="r num">{{ c.paid }}</td></tr></tbody>
      </table>
    </UiCard>
  </div>

  <UiModal :open="cur !== null" :title="cur ? `${cur.platform} · ${span}` : ''" @update:open="(v: boolean) => !v && (cur = null)">
    <div v-if="cur" class="grid2">
      <UiInput v-for="k in SMM_FIELDS" :key="k" v-model="f[k]" inputmode="numeric" :label="t(`nv.smm.f.${k}`)" :maxlength="14" />
      <UiInput v-model="f.check" class="full" :label="t('nv.smm.check')" :maxlength="255" />
    </div>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :loading="busy" data-testid="smm-save" @click="save">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.wk { align-items: center; gap: 8px }
.wk-t { font-size: 15px; min-width: 150px; text-align: center }
.flip :deep(svg) { transform: scaleX(-1) }
.dim { opacity: 0.6 }
.tw { overflow-x: auto }
.tbl { width: 100%; border-collapse: collapse; font-size: 14px }
.tbl th, .tbl td { padding: 8px 12px; border-bottom: 1px solid var(--line); text-align: left; white-space: nowrap }
.tbl th { font-size: 12.5px; color: var(--muted); font-weight: 600 }
.r { text-align: right !important }
.num { font-variant-numeric: tabular-nums }
.auto { color: var(--navy-600) }
.chk { margin-top: 4px; white-space: normal }
.pad { padding: 8px 12px; margin: 0 }
.sm { font-size: 12.5px }
.ch { display: flex; gap: 8px; align-items: flex-end; height: 160px; margin-top: 12px; overflow-x: auto }
.ch-w { display: flex; flex-direction: column; align-items: center; gap: 4px; min-width: 40px; height: 100% }
.ch-b { flex: 1; display: flex; gap: 3px; align-items: flex-end; width: 100% }
.ch-b i { flex: 1; border-radius: 4px 4px 0 0; min-height: 2px }
.ch-w span { font-size: 11.5px; color: var(--muted) }
.c0 { background: var(--navy, #1b2a6b) }
.c1 { background: var(--red, #d0202c) }
.c2 { background: var(--muted) }
.lg { display: flex; gap: 14px; margin-top: 8px; font-size: 12.5px }
.lg i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; vertical-align: middle }
.two { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px }
.top { margin: 0; padding-left: 20px; display: grid; gap: 6px }
.kv { display: flex; justify-content: space-between; gap: 10px; padding: 6px 0; border-bottom: 1px solid var(--line) }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px }
.full { grid-column: 1 / -1 }
.m0 { margin: 0 }
</style>
