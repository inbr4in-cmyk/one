<script setup lang="ts">
// The daily ads block of the dashboard: Meta numbers of a day (or 7 / 30 days) next to what the CRM made of those leads.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiIcon, UiInput, UiSegmented, UiSkeleton } from '@/components/ui'
import { adsApi, adsDashApi, type AdsDashboard } from '@/api/ads'
import { adminApi } from '@/api/admin'
import { useAuthStore } from '@/stores/auth'
import { addDays, dmy, hm, isoDate, parseDate, todayIso } from '@/utils/dates'
import type { Locale } from '@/i18n'

const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const auth = useAuthStore()

const tab = ref<'meta' | 'tiktok'>('meta')
const days = ref<1 | 7 | 30>(1)
const day = ref(todayIso())
const d = ref<AdsDashboard | null>(null)
const busy = ref(false)
const syncing = ref(false)
const rateIn = ref('')
const open = ref(new Set<string>())
function toggle(id: string) {
  const n = new Set(open.value)
  if (n.has(id)) n.delete(id)
  else n.add(id)
  open.value = n
}

async function load() {
  busy.value = true
  try { d.value = await adsDashApi.get({ day: day.value, days: days.value }) } finally { busy.value = false }
}
onMounted(load)
watch([day, days], load)

function shift(n: number) {
  const x = isoDate(addDays(parseDate(day.value), n * days.value))
  day.value = x > todayIso() ? todayIso() : x
}
async function sync() {
  syncing.value = true
  try { await adsApi.sync(); await load() } finally { syncing.value = false }
}
async function saveRate() {
  const v = Number(rateIn.value.replace(',', '.'))
  if (!(v > 0)) return
  await adminApi.putSetting('ads_usd_rate', v)
  rateIn.value = ''
  await load()
}

const cur = computed(() => (d.value?.currency === 'USD' ? '$' : d.value?.currency ?? ''))
const money = (n: number | null | undefined) => n == null ? '—' : `${cur.value}${n.toLocaleString('ru-RU', { maximumFractionDigits: 2 })}`
/** the server converts each day at that day's rate of the National Bank */
const tenge = (n: number | null | undefined) => (n == null || d.value?.currency === 'KZT') ? '' : `≈ ${Math.round(n).toLocaleString('ru-RU')} ₸`
const int = (n: number) => n.toLocaleString('ru-RU').replace(/,/g, ' ')

function delta(now: number | null, prev: number | null, lowerIsBetter = false) {
  if (now == null || prev == null || prev === 0) return null
  const p = Math.round((100 * (now - prev)) / prev)
  return { p, good: lowerIsBetter ? p <= 0 : p >= 0 }
}

/** a little line of the last two weeks (or the period, if longer) for one figure */
function spark(key: 'results' | 'cpl' | 'spend') {
  const s = d.value?.series ?? []
  const v = s.map((x) => (x[key] ?? 0) as number)
  const max = Math.max(...v, 0.0001)
  const w = 120, h = 30
  return v.map((y, i) => `${(i * w) / Math.max(v.length - 1, 1)},${h - (y / max) * (h - 3) - 1}`).join(' ')
}

const tiles = computed(() => {
  const x = d.value
  if (!x) return []
  const all = [
    { key: 'leads', icon: 'users', tone: 'navy', v: int(x.total.results), sub: '', dl: delta(x.total.results, x.prev_total.results), line: spark('results') },
    { key: 'cpl', icon: 'funnel', tone: 'info', v: money(x.total.cpl), sub: tenge(x.total.cpl_kzt), dl: delta(x.total.cpl, x.prev_total.cpl, true), line: spark('cpl') },
    { key: 'spend', icon: 'wallet', tone: 'red', v: money(x.total.spend), sub: tenge(x.total.spend_kzt), dl: delta(x.total.spend, x.prev_total.spend), line: spark('spend') },
    { key: 'roas', icon: 'trend', tone: 'ok', v: x.total.roas == null ? (x.rate ? '—' : t('nv.adsd.noRate')) : `${x.total.roas}×`,
      sub: x.crm.revenue ? t('nv.adsd.revenue', { s: `${int(Math.round(x.crm.revenue))} ₸` }) : '', dl: delta(x.total.roas, x.prev_total.roas), line: '' },
  ]
  // without finance the server sends no revenue: no ROAS tile
  return x.crm.revenue == null ? all.filter((i) => i.key !== 'roas') : all
})

const funnel = computed(() => {
  const x = d.value
  if (!x) return []
  const steps = [
    { k: 'imp', n: x.total.impressions }, { k: 'clicks', n: x.total.clicks }, { k: 'lfa', n: x.crm.leads || x.total.results },
    { k: 'booked', n: x.crm.trial_booked }, { k: 'visited', n: x.crm.trial_visited }, { k: 'paid', n: x.crm.paid },
  ]
  return steps.map((s, i) => ({ ...s, conv: i && steps[i - 1]!.n ? Math.round((100 * s.n) / steps[i - 1]!.n) : null, w: 100 - i * 12 }))
})
const empty = computed(() => d.value && !d.value.total.impressions && !d.value.total.spend)
const canRate = computed(() => auth.can('settings.edit') && d.value && !d.value.rate && d.value.currency && d.value.currency !== 'KZT')
</script>

<template>
  <section class="ab" data-testid="dash-ads">
    <div class="ab-head">
      <h2 class="ab-h">{{ t('nv.adsd.title') }}</h2>
      <div class="ab-tabs" role="tablist">
        <button type="button" role="tab" :aria-selected="tab === 'meta'" :class="{ on: tab === 'meta' }" @click="tab = 'meta'">Meta Ads</button>
        <button type="button" role="tab" :aria-selected="tab === 'tiktok'" :class="{ on: tab === 'tiktok' }" @click="tab = 'tiktok'">TikTok</button>
      </div>
      <span class="sp" />
      <template v-if="tab === 'meta'">
        <div class="ab-day">
          <button type="button" class="ab-arr" :aria-label="'←'" @click="shift(-1)"><UiIcon name="down" :size="14" class="l" /></button>
          <span class="num">{{ days === 1 ? dmy(day, loc) : `${dmy(d?.period[0] ?? day, loc)} – ${dmy(day, loc)}` }}</span>
          <button type="button" class="ab-arr" :disabled="day >= todayIso()" :aria-label="'→'" @click="shift(1)"><UiIcon name="down" :size="14" class="r" /></button>
        </div>
        <UiSegmented v-model="days" size="sm" :options="[{ value: 1, label: t('nv.adsd.day') }, { value: 7, label: t('nv.adsd.d7') }, { value: 30, label: t('nv.adsd.d30') }]" />
        <UiButton v-if="auth.can('finance.edit') || auth.can('settings.edit') || auth.can('ads.sync')" size="sm" variant="ghost" :loading="syncing" @click="sync">{{ t('nv.adsd.refresh') }}</UiButton>
      </template>
    </div>

    <div v-if="tab === 'tiktok'" class="card ab-off">{{ t('nv.adsd.tiktok') }}</div>
    <template v-else-if="!d"><div class="ab-row"><div v-for="i in 4" :key="i" class="card"><UiSkeleton :lines="2" /></div></div></template>
    <div v-else-if="!d.configured" class="card ab-off">{{ t('nv.adsd.off') }}</div>
    <div v-else :class="{ dim: busy }">
      <div class="ab-row">
        <div v-for="x in tiles" :key="x.key" class="card ab-k" :class="`t-${x.tone}`">
          <div class="ab-kt"><span class="ab-ico"><UiIcon :name="x.icon" :size="16" /></span>{{ t(`nv.adsd.${x.key}`) }}</div>
          <div class="ab-kv num">{{ x.v }}</div>
          <div class="ab-ks">
            <span v-if="x.dl" class="ab-dl" :class="x.dl.good ? 'ok' : 'bad'">{{ x.dl.p > 0 ? '+' : '' }}{{ x.dl.p }}%</span>
            <span v-if="x.dl" class="mut">{{ t('nv.adsd.vsPrev') }}</span>
            <span v-if="x.sub" class="mut">{{ x.sub }}</span>
          </div>
          <svg v-if="x.line" class="ab-sp" viewBox="0 0 120 30" preserveAspectRatio="none" aria-hidden="true"><polyline :points="x.line" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" /></svg>
          <form v-if="x.key === 'roas' && canRate" class="ab-rate" @submit.prevent="saveRate">
            <UiInput v-model="rateIn" inputmode="numeric" :placeholder="t('nv.adsd.rate', { c: d.currency })" />
            <UiButton size="sm" type="submit">{{ t('nv.adsd.save') }}</UiButton>
          </form>
        </div>
      </div>
      <div v-if="empty" class="card ab-off">{{ t('nv.adsd.none') }}</div>
      <div class="ab-grid">
        <div class="card ab-box">
          <h3>{{ t('nv.adsd.funnel') }}</h3>
          <div v-for="s in funnel" :key="s.k" class="ab-f">
            <div class="ab-fb" :style="{ width: `${s.w}%` }"><span>{{ t(`nv.adsd.${s.k}`) }}</span><b class="num">{{ int(s.n) }}</b></div>
            <span class="ab-fc num">{{ s.conv == null ? '' : `${s.conv}%` }}</span>
          </div>
        </div>
        <div class="card ab-box">
          <h3>{{ t('nv.adsd.ages') }}</h3>
          <p v-if="!d.ages.length" class="mut">{{ t('nv.adsd.noAges') }}</p>
          <div v-for="a in d.ages" :key="a.age" class="ab-age">
            <span class="num">{{ a.age }}</span>
            <span class="ab-bar"><i :style="{ width: `${a.share}%` }" /></span>
            <span class="num">{{ a.share }}%</span>
          </div>
        </div>
      </div>
      <div class="ab-grid">
        <div class="card ab-box flush">
          <h3>{{ t('nv.adsd.camps') }}</h3>
          <table class="ab-t">
            <thead><tr><th>{{ t('nv.adsd.camp') }}</th><th>{{ t('nv.adsd.spend') }}</th><th>{{ t('nv.adsd.clicks') }}</th><th>{{ t('nv.adsd.lfa') }}</th><th>{{ t('nv.adsd.cpl') }}</th></tr></thead>
            <tbody>
              <template v-for="c in d.campaigns" :key="c.id">
                <tr :class="{ 'ab-open': c.ads?.length }" @click="c.ads?.length && toggle(c.id)">
                  <td class="nm"><UiIcon v-if="c.ads?.length" name="down" :size="11" class="ab-car" :class="{ on: open.has(c.id) }" />{{ c.name }}</td>
                  <td class="num">{{ money(c.spend) }}</td><td class="num">{{ int(c.clicks) }}</td><td class="num">{{ c.results }}</td><td class="num">{{ money(c.cpl) }}</td>
                </tr>
                <template v-if="open.has(c.id)">
                  <tr v-for="a in c.ads" :key="a.id" class="ab-ad">
                    <td class="nm" :title="a.adset ? `${a.adset} · ${a.name}` : a.name"><UiIcon name="video" :size="11" /> {{ a.name }}<small v-if="a.ctr != null"> · CTR {{ a.ctr }}%</small></td>
                    <td class="num">{{ money(a.spend) }}</td><td class="num">{{ int(a.clicks) }}</td><td class="num">{{ a.results }}</td><td class="num">{{ money(a.cpl) }}</td>
                  </tr>
                </template>
              </template>
              <tr v-if="!d.campaigns.length"><td colspan="5" class="mut">—</td></tr>
            </tbody>
          </table>
        </div>
        <div v-if="d.by_day.length" class="card ab-box flush">
          <h3>{{ t('nv.adsd.byDay') }}</h3>
          <table class="ab-t">
            <thead><tr><th>{{ t('nv.adsd.date') }}</th><th>{{ t('nv.adsd.spend') }}</th><th>{{ t('nv.adsd.clicks') }}</th><th>{{ t('nv.adsd.lfa') }}</th><th>{{ t('nv.adsd.cpl') }}</th></tr></thead>
            <tbody><tr v-for="r in [...d.by_day].reverse()" :key="r.day"><td class="num">{{ dmy(r.day, loc) }}</td><td class="num">{{ money(r.spend) }}</td><td class="num">{{ int(r.clicks) }}</td><td class="num">{{ r.results }}</td><td class="num">{{ money(r.cpl) }}</td></tr></tbody>
          </table>
        </div>
      </div>
      <p class="mut ab-sync">
        <template v-if="d.synced_at">{{ t('nv.adsd.synced', { t: `${dmy(d.synced_at, loc)} ${hm(d.synced_at, loc)}` }) }}</template>
        <template v-if="d.rate && d.currency !== 'KZT'"> · {{ d.rate_source === 'nbk' && d.rate_day ? t('nv.adsd.nbk', { d: dmy(d.rate_day, loc), r: d.rate.toLocaleString('ru-RU', { maximumFractionDigits: 2 }) }) : t('nv.adsd.manual', { r: d.rate.toLocaleString('ru-RU', { maximumFractionDigits: 2 }) }) }}</template>
      </p>
    </div>
  </section>
</template>

<style scoped>
.ab { margin-bottom: 20px }
.ab-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px }
.ab-h { font-size: 12px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); margin: 0 }
.ab-row { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px }
.sp { flex: 1 }
.ab-tabs { display: inline-flex; gap: 2px; background: var(--navy-50); border-radius: 10px; padding: 2px }
.ab-tabs button { border: 0; background: none; padding: 5px 10px; border-radius: 8px; font-size: 12px; font-weight: 600; color: var(--muted); cursor: pointer }
.ab-tabs button.on { background: var(--paper); color: var(--ink); box-shadow: var(--shadow) }
.ab-day { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 600 }
.ab-arr { border: 1px solid var(--line); background: var(--paper); border-radius: 8px; width: 28px; height: 28px; display: grid; place-items: center; cursor: pointer; color: var(--ink) }
.ab-arr:disabled { opacity: .4; cursor: default }
.ab-arr .l { transform: rotate(90deg) }
.ab-arr .r { transform: rotate(-90deg) }
.ab-off { padding: 16px; color: var(--muted); font-size: 14px; margin-bottom: 14px }
.dim { opacity: .6; transition: opacity .2s }
.ab-k { padding: 12px 14px; position: relative; overflow: hidden; min-height: 112px }
.ab-kt { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); font-weight: 600 }
.ab-ico { width: 28px; height: 28px; border-radius: 9px; display: grid; place-items: center; background: var(--navy-50); color: var(--navy) }
.t-red .ab-ico { background: var(--red-100); color: var(--red) }
.t-ok .ab-ico { background: var(--ok-bg); color: var(--ok) }
.t-info .ab-ico { background: var(--info-bg); color: var(--info) }
.ab-kv { font-size: 22px; font-weight: 700; margin: 6px 0 2px; color: var(--ink) }
.ab-ks { display: flex; gap: 6px; flex-wrap: wrap; font-size: 11px; position: relative; z-index: 1 }
.ab-dl { font-weight: 700 }
.ab-dl.ok { color: var(--ok) }
.ab-dl.bad { color: var(--red) }
.mut { color: var(--muted); font-size: 12px }
.ab-sp { position: absolute; right: 10px; top: 12px; width: 90px; height: 28px; color: var(--navy); opacity: .55 }
.t-red .ab-sp { color: var(--red) }
.t-ok .ab-sp { color: var(--ok) }
.t-info .ab-sp { color: var(--info) }
.ab-rate { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px }
.ab-rate > :first-child { flex: 1 1 110px; min-width: 0 }
.ab-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px }
.ab-box { padding: 14px }
.ab-box.flush { padding: 14px 0 6px }
.ab-box.flush h3 { padding: 0 14px }
.ab-box h3 { font-size: 14px; margin: 0 0 10px }
.ab-f { display: flex; align-items: center; gap: 8px; margin-bottom: 6px }
.ab-fb { display: flex; justify-content: space-between; gap: 8px; padding: 7px 10px; border-radius: 9px; background: var(--navy); color: #fff; font-size: 12px; min-width: 150px }
.ab-f:nth-child(n+4) .ab-fb { background: var(--navy-600) }
.ab-f:last-child .ab-fb { background: var(--red) }
.ab-fc { font-size: 12px; color: var(--muted); width: 40px }
.ab-age { display: grid; grid-template-columns: 52px 1fr 40px; align-items: center; gap: 8px; font-size: 12px; margin-bottom: 7px }
.ab-bar { height: 8px; border-radius: 6px; background: var(--navy-50); overflow: hidden }
.ab-bar i { display: block; height: 100%; background: var(--navy); border-radius: 6px }
.ab-t { width: 100%; border-collapse: collapse; font-size: 12px }
.ab-t th { text-align: left; color: var(--muted); font-weight: 600; padding: 6px 14px; border-bottom: 1px solid var(--line) }
.ab-t td { padding: 7px 14px; border-bottom: 1px solid var(--line) }
.ab-t tr:last-child td { border-bottom: 0 }
.ab-t .nm { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.ab-sync { margin: 0 }
.ab-open { cursor: pointer }
.ab-open:hover td { background: var(--navy-50) }
.ab-car { margin-right: 4px; transform: rotate(-90deg); transition: transform .15s; vertical-align: middle }
.ab-car.on { transform: none }
.ab-ad td { background: var(--paper); color: var(--muted); font-size: 11.5px }
.ab-ad .nm { padding-left: 28px }
@media (max-width: 1100px) { .ab-row { grid-template-columns: repeat(2, minmax(0, 1fr)) } }
@media (max-width: 900px) { .ab-grid { grid-template-columns: 1fr } }
@media (max-width: 640px) { .ab-row { gap: 10px } .ab-sp { display: none } }
</style>
