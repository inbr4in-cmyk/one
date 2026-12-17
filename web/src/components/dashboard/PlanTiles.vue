<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { planApi, type PlanTile } from '@/api/plan'
import { useBranchStore } from '@/stores/branch'
import { RouterLink } from 'vue-router'

/** The running week against the plan, by branch, as rings (owner, 11.12.2026): the same numbers as the «План» section. */
const { t } = useI18n()
const branch = useBranchStore()
const rows = ref<PlanTile[]>([])
onMounted(async () => (rows.value = await planApi.tile().catch(() => [])))
const shown = computed(() => rows.value.filter((r) => (branch.filterId === null || r.branch_id === branch.filterId) && (r.sales?.plan || r.leads.plan)))

type Num = PlanTile['leads']
const R = 46
const C = 2 * Math.PI * R
const share = (n: Num) => (n.plan > 0 ? Math.min(1, n.fact / n.plan) : 0)
const pct = (n: Num) => (n.plan > 0 ? Math.round((n.fact / n.plan) * 100) : 0)
const tone = (n: Num) => (pct(n) >= 100 ? 'ok' : pct(n) >= 70 ? 'warn' : 'bad')
const dash = (n: Num) => `${C * share(n)} ${C}`
/** where the week's plan should be by today: a short tick across the ring */
const tick = (n: Num) => (n.plan > 0 ? Math.min(1, n.plan_today / n.plan) * 360 : 0)
const big = (r: PlanTile) => (r.leads_only ? [{ key: 'tileLeads', n: r.leads }] : [{ key: 'tileSales', n: r.sales as Num }, { key: 'tileLeads', n: r.leads }])
const small = (r: PlanTile) => [{ key: 'm.trial_booked', n: r.trial_booked }, { key: 'm.trial_visited', n: r.trial_visited }].filter((x): x is { key: string; n: Num } => !!x.n && x.n.plan > 0)
</script>

<template>
  <div v-if="shown.length" class="pt-row" data-testid="plan-tiles">
    <component :is="r.leads_only ? 'div' : RouterLink" v-for="r in shown" :key="r.branch_id" v-bind="r.leads_only ? {} : { to: '/plan' }" class="card ptile">
      <div class="k">{{ t('nv.splan.tile') }} · <b>{{ r.branch }}</b></div>
      <div class="rings" :class="{ one: r.leads_only }">
        <div v-for="x in big(r)" :key="x.key" class="pring" :class="tone(x.n)">
          <svg viewBox="0 0 120 120" role="img" :aria-label="`${t('nv.splan.' + x.key)}: ${x.n.fact} / ${x.n.plan}`">
            <circle class="track" cx="60" cy="60" :r="R" />
            <circle v-if="x.n.fact > 0" class="arc" cx="60" cy="60" :r="R" :stroke-dasharray="dash(x.n)" transform="rotate(-90 60 60)" />
            <line v-if="x.n.plan > 0 && x.n.plan_today < x.n.plan" class="tick" x1="60" y1="5" x2="60" y2="23" :transform="`rotate(${tick(x.n)} 60 60)`" />
            <text class="big" x="60" y="59">{{ x.n.fact }}</text>
            <text class="of" x="60" y="77">{{ t('nv.splan.of', { x: '', y: x.n.plan }).trim() }}</text>
          </svg>
          <b class="name">{{ t('nv.splan.' + x.key) }} · {{ pct(x.n) }}%</b>
          <span class="need">{{ x.n.fact >= x.n.plan ? t('nv.splan.tileDone') : t('nv.splan.tileNeed', { n: x.n.plan_today, m: x.n.plan - x.n.fact }) }}</span>
        </div>
      </div>
      <div v-if="small(r).length" class="minis">
        <div v-for="x in small(r)" :key="x.key" class="pmini" :class="tone(x.n)">
          <svg viewBox="0 0 120 120" aria-hidden="true">
            <circle class="track" cx="60" cy="60" :r="R" />
            <circle v-if="x.n.fact > 0" class="arc" cx="60" cy="60" :r="R" :stroke-dasharray="dash(x.n)" transform="rotate(-90 60 60)" />
          </svg>
          <div><span>{{ t('nv.splan.' + x.key) }}</span><b>{{ t('nv.splan.of', { x: x.n.fact, y: x.n.plan }) }}</b></div>
        </div>
      </div>
    </component>
  </div>
</template>

<style scoped>
.pt-row { display: grid; align-items: start; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; margin-bottom: 16px }
.ptile { display: block; align-self: start; padding: 16px 18px; color: var(--ink); text-decoration: none }
.ptile .k { font-size: 13px; color: var(--muted); margin-bottom: 10px }
.ptile .k b { color: var(--ink); font-size: 15px }
.rings { display: grid; grid-template-columns: 1fr 1fr; gap: 12px }
.rings.one { grid-template-columns: 1fr }
.pring { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 2px; min-width: 0 }
.pring svg { width: 128px; max-width: 100%; height: auto }
.track { fill: none; stroke: var(--line); stroke-width: 12 }
.arc { fill: none; stroke: currentColor; stroke-width: 12; stroke-linecap: round }
.tick { stroke: var(--ink); stroke-width: 3; stroke-linecap: round }
.ok { color: #14703f }
.warn { color: #b7791f }
.bad { color: #b00d23 }
.big { fill: var(--ink); font-size: 30px; font-weight: 800; text-anchor: middle; font-variant-numeric: tabular-nums }
.of { fill: var(--muted); font-size: 12px; text-anchor: middle }
.name { color: var(--ink); font-size: 14px; margin-top: 4px }
.need { color: var(--muted); font-size: 12px }
.minis { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--line) }
.pmini { display: flex; align-items: center; gap: 8px; min-width: 0 }
.pmini svg { width: 34px; height: 34px; flex: none }
.pmini div { display: flex; flex-direction: column; min-width: 0 }
.pmini span { color: var(--muted); font-size: 12px }
.pmini b { color: var(--ink); font-size: 14px }
</style>
