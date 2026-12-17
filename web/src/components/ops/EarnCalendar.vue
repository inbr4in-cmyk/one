<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { payrollApi, type EarnCalendar, type EarnDay } from '@/api/payroll'
import { UiCard, UiDrawer, UiSkeleton } from '@/components/ui'
import { money, parseDate, todayIso } from '@/utils/dates'
import { periodLabel } from '@/utils/period'
import type { Locale } from '@/i18n'

/** «Мой заработок» (owner, 17.12.2026): a month calendar, every day shows what it brought; a click shows where from. */
const props = defineProps<{ period: string; userId?: number }>()
const { t, locale } = useI18n()
const router = useRouter()
const loc = computed(() => locale.value as Locale)
const d = ref<EarnCalendar | null>(null)
const open = ref<EarnDay | null>(null)

async function load() {
  d.value = null
  d.value = await payrollApi.calendar({ period: props.period, user_id: props.userId }).catch(() => null)
}
watch(() => [props.period, props.userId], load, { immediate: true })

const signed = (n: number) => (n > 0 ? `+${money(n, loc.value)}` : n < 0 ? `−${money(-n, loc.value)}` : money(0, loc.value))
/** phone cells are narrow: +4,8к */
const short = (n: number) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n) >= 1000 ? `${(Math.abs(n) / 1000).toFixed(1).replace(/\.0$/, '').replace('.', ',')}к` : Math.abs(n)}`
const byDay = computed(() => new Map((d.value?.days ?? []).map((x) => [x.day, x])))
const today = todayIso()
/** Monday-first grid of the month, with empty cells before the 1st */
const cells = computed(() => {
  const [y, m] = props.period.split('-').map(Number) as [number, number]
  const first = new Date(y, m - 1, 1)
  const n = new Date(y, m, 0).getDate()
  const out: ({ iso: string; n: number; sun: boolean } | null)[] = Array.from({ length: (first.getDay() + 6) % 7 }, () => null)
  for (let i = 1; i <= n; i++) {
    const iso = `${props.period}-${String(i).padStart(2, '0')}`
    out.push({ iso, n: i, sun: parseDate(iso).getDay() === 0 })
  }
  return out
})
const wds = computed(() => Array.from({ length: 7 }, (_, i) => new Intl.DateTimeFormat(loc.value === 'kk' ? 'kk-KZ' : 'ru-RU', { weekday: 'short' }).format(new Date(2024, 0, 1 + i))))
const dayTitle = (iso: string) => new Intl.DateTimeFormat(loc.value === 'kk' ? 'kk-KZ' : 'ru-RU', { day: 'numeric', month: 'long', weekday: 'long' }).format(parseDate(iso))
const maxKind = computed(() => Math.max(1, ...(d.value?.by_kind ?? []).map((k) => Math.abs(k.amount))))
const groups = computed(() => (['salary', 'bonus', 'fine'] as const).map((g) => ({ g, items: (open.value?.items ?? []).filter((i) => i.group === g) })).filter((x) => x.items.length))
/** owner 17.12.2026: the salary and the bonuses of a day on lines of their own */
const parts = (x: EarnDay) => (['salary', 'bonus', 'fine'] as const).map((g) => ({ g, n: x[g] ?? 0 })).filter((p) => p.n !== 0)
function go(link: string) {
  open.value = null
  void router.push(link)
}
</script>

<template>
  <div class="ec" data-testid="earn-calendar">
    <UiSkeleton v-if="!d" :lines="6" />
    <template v-else>
      <div class="ec-tiles">
        <div class="ec-tile main"><span>{{ t('nv.earn.month', { m: periodLabel(period, loc, { month: 'long' }).toLowerCase() }) }}</span><b class="num">{{ money(d.totals.total ?? 0, loc) }}</b></div>
        <div class="ec-tile"><span>{{ t('nv.earn.salary') }}</span><b class="num">{{ money(d.totals.salary ?? 0, loc) }}</b></div>
        <div class="ec-tile"><span>{{ t('nv.earn.bonus') }}</span><b class="num okc">{{ signed(d.totals.bonus ?? 0) }}</b></div>
        <div class="ec-tile"><span>{{ t('nv.earn.fine') }}</span><b class="num" :class="{ redc: (d.totals.fine ?? 0) < 0 }">{{ signed(d.totals.fine ?? 0) }}</b></div>
        <div v-if="d.totals.best_day" class="ec-tile"><span>{{ t('nv.earn.best') }}</span><b class="num">{{ parseDate(d.totals.best_day).getDate() }} · {{ signed(d.totals.best ?? 0) }}</b></div>
      </div>

      <UiCard>
        <div class="ec-h"><h3>{{ periodLabel(period, loc) }}</h3><span class="sp" /><span class="muted ec-hint">{{ t('nv.earn.hint') }}</span></div>
        <div class="ec-cal">
          <div v-for="w in wds" :key="w" class="ec-wd">{{ w }}</div>
          <template v-for="(c, i) in cells" :key="i">
            <div v-if="!c" class="ec-d out" />
            <button v-else type="button" class="ec-d" :class="{ sun: c.sun, today: c.iso === today, has: byDay.has(c.iso) }" :disabled="!byDay.has(c.iso)"
                    :data-testid="`earn-day-${c.n}`" @click="open = byDay.get(c.iso) ?? null">
              <span class="ec-n">{{ c.n }}</span>
              <template v-if="byDay.get(c.iso)">
                <b class="num ec-s" :class="{ neg: (byDay.get(c.iso)?.total ?? 0) < 0 }"><span class="full">{{ signed(byDay.get(c.iso)?.total ?? 0) }}</span><span class="short">{{ short(byDay.get(c.iso)?.total ?? 0) }}</span></b>
                <span v-for="g in parts(byDay.get(c.iso)!)" :key="g.g" class="ec-p" :class="g.g">
                  <em>{{ t(`nv.earn.g.${g.g}`) }}</em><b class="num"><span class="full">{{ signed(g.n) }}</span><span class="short">{{ short(g.n) }}</span></b>
                </span>
              </template>
            </button>
          </template>
        </div>
        <p v-if="!d.days.length && !d.undated.length" class="muted m0 ec-empty">{{ t('nv.earn.empty') }}</p>
        <div v-if="d.undated.length" class="ec-und">
          <b>{{ t('nv.earn.undated') }}</b>
          <span v-for="(u, i) in d.undated" :key="i">{{ u.description }} <b class="num">{{ signed(u.amount) }}</b></span>
        </div>
      </UiCard>

      <UiCard v-if="d.by_kind.length" :title="t('nv.earn.byKind')" class="ec-bk">
        <div v-for="k in d.by_kind" :key="k.kind" class="ec-bar">
          <span class="ec-bt">{{ k.title }} <em class="muted">× {{ k.count }}</em></span>
          <i class="ec-track"><i :class="{ neg: k.amount < 0 }" :style="{ width: `${Math.round((Math.abs(k.amount) * 100) / maxKind)}%` }" /></i>
          <b class="num" :class="k.amount < 0 ? 'redc' : undefined">{{ signed(k.amount) }}</b>
        </div>
      </UiCard>
    </template>

    <UiDrawer :open="open !== null" :title="open ? dayTitle(open.day) : ''" @update:open="(v) => !v && (open = null)">
      <template v-if="open">
        <div class="muted">{{ d?.user.full_name }}</div>
        <div class="ec-tot num" :class="{ neg: open.total < 0 }">{{ signed(open.total) }}</div>
        <template v-for="x in groups" :key="x.g">
          <div class="ec-grp">{{ t(`nv.earn.g.${x.g}`) }}</div>
          <div v-for="(it, i) in x.items" :key="i" class="ec-row">
            <div class="grow">
              <b>{{ it.title }}</b>
              <span>{{ it.description }}</span>
              <button v-if="it.link" type="button" class="linkish" @click="go(it.link)">{{ t('nv.earn.open') }}</button>
            </div>
            <b class="num" :class="it.amount < 0 ? 'redc' : it.amount > 0 ? 'okc' : 'muted'">{{ signed(it.amount) }}</b>
          </div>
        </template>
      </template>
    </UiDrawer>
  </div>
</template>

<style scoped>
.ec { display: grid; gap: 16px; margin-bottom: 16px }
.ec-tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 12px }
.ec-tile { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px; display: grid; gap: 4px; min-width: 0 }
.ec-tile span { font-size: 12.5px; color: var(--muted) }
.ec-tile b { font-size: 20px }
.ec-tile.main { border-color: var(--navy-600) }
.ec-h { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; flex-wrap: wrap }
.ec-h h3 { margin: 0 }
.ec-hint { font-size: 12.5px }
.ec-cal { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px }
.ec-wd { font-size: 12px; color: var(--muted); text-align: center }
.ec-d { border: 1px solid var(--line); border-radius: 12px; min-height: 84px; padding: 8px 10px; display: flex; flex-direction: column; gap: 3px; background: var(--surface); text-align: left; font: inherit; color: inherit; min-width: 0 }
.ec-d.out { visibility: hidden }
.ec-d.has { cursor: pointer }
.ec-d.has:hover { border-color: var(--navy-600) }
.ec-d.sun { background: var(--bg, #fafafa); border-style: dashed }
.ec-d.today { box-shadow: 0 0 0 1px var(--red-600) inset; border-color: var(--red-600) }
.ec-d:disabled { cursor: default }
.ec-n { font-size: 12.5px; color: var(--muted) }
.ec-s { font-size: 15px; color: var(--ok, #14703f) }
.ec-s.neg { color: var(--red-600) }
.ec-s .short { display: none }
.ec-p { display: flex; justify-content: space-between; gap: 6px; font-size: 12px; line-height: 1.3; min-width: 0 }
.ec-p em { font-style: normal; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.ec-p b { font-weight: 700 }
.ec-p.bonus b { color: var(--ok, #14703f) }
.ec-p.fine b { color: var(--red-600) }
.ec-p .short { display: none }
.ec-k { font-size: 11.5px; color: var(--muted); line-height: 1.25; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical }
.ec-empty { margin-top: 12px }
.ec-und { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 12px; font-size: 13px }
.ec-bar { display: grid; grid-template-columns: minmax(0, 220px) 1fr auto; gap: 12px; align-items: center; padding: 6px 0; font-size: 13.5px }
.ec-bt { overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.ec-track { display: block; height: 8px; border-radius: 4px; background: var(--line); overflow: hidden }
.ec-track i { display: block; height: 100%; background: var(--ok, #14703f); border-radius: 4px }
.ec-track i.neg { background: var(--red-600) }
.ec-tot { font-size: 26px; font-weight: 700; color: var(--ok, #14703f); margin: 8px 0 4px }
.ec-tot.neg { color: var(--red-600) }
.ec-grp { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-top: 14px }
.ec-row { display: flex; gap: 10px; padding: 10px 0; border-bottom: 1px solid var(--line); align-items: flex-start }
.ec-row .grow { display: grid; gap: 2px; min-width: 0 }
.ec-row .grow span { font-size: 12.5px; color: var(--muted) }
.linkish { background: none; border: 0; padding: 0; color: var(--navy-600); font: inherit; font-size: 12.5px; text-align: left; cursor: pointer }
@media (max-width: 700px) {
  .ec-cal { gap: 4px }
  .ec-d { min-height: 56px; padding: 5px; border-radius: 9px }
  .ec-k { display: none }
  .ec-p em { display: none }
  .ec-p .full { display: none }
  .ec-p .short { display: inline }
  .ec-p { font-size: 10.5px }
  .ec-s { font-size: 12px }
  .ec-s .full { display: none }
  .ec-s .short { display: inline }
  .ec-n { font-size: 11px }
  .ec-bar { grid-template-columns: 1fr auto; }
  .ec-track { grid-column: 1 / -1; order: 3 }
}
</style>
