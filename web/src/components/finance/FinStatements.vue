<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiSegmented, UiSkeleton, UiSwitch } from '@/components/ui'
import { financeApi, type Cashflow, type Turnover, type TurnRow } from '@/api/finance'
import { useAuthStore } from '@/stores/auth'
import type { Locale } from '@/i18n'
import { money } from '@/utils/dates'

/** Cash flow and the turnover sheet (owner, 11.12.2026). The month, the dates and the branch come from the page. */
const props = defineProps<{ kind: 'cashflow' | 'turnover'; period: string; branchId: number | null; dateFrom: string | null; dateTo: string | null }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const auth = useAuthStore()
const cf = ref<Cashflow | null>(null)
const tv = ref<Turnover | null>(null)
const part = ref<'money' | 'staff' | 'students'>('money')
const debtOnly = ref(false)
const exporting = ref(false)
let seq = 0

async function load() {
  const my = ++seq
  if (props.kind === 'cashflow') {
    cf.value = null
    const d = await financeApi.cashflow({ period: props.period, branch_id: props.branchId, date_from: props.dateFrom, date_to: props.dateTo }).catch(() => null)
    if (my === seq) cf.value = d
  } else {
    tv.value = null
    const d = await financeApi.turnover({ period: props.period, branch_id: props.branchId }).catch(() => null)
    if (my === seq) tv.value = d
  }
}
watch(() => [props.kind, props.period, props.branchId, props.dateFrom, props.dateTo], load, { immediate: true })

const cols = computed(() => (cf.value ? [...cf.value.branches, ...(cf.value.branches.length > 1 ? [{ ...cf.value.total, branch_id: -1, branch: t('nv.fs.total') }] : [])] : []))
const keys = (k: 'in_by_method' | 'out_by_category') => [...new Set(cols.value.flatMap((c) => Object.keys(c[k])))]
const m = (v: number | undefined) => money(v ?? 0, loc.value)
const parts = computed(() => [
  { value: 'money' as const, label: t('nv.fs.money') }, { value: 'staff' as const, label: t('nv.fs.staff') }, { value: 'students' as const, label: t('nv.fs.students') },
])
const rows = computed<TurnRow[]>(() => {
  const d = tv.value
  if (!d) return []
  return part.value === 'students' ? d.students.filter((r) => !debtOnly.value || r.closing < 0) : d[part.value]
})
const total = computed(() => (tv.value ? tv.value[`${part.value}_total`] : null))
const val = (v: number) => (part.value === 'students' ? String(v) : m(v))
async function exportXlsx() {
  exporting.value = true
  try {
    await (props.kind === 'cashflow'
      ? financeApi.exportCashflow({ period: props.period, branch_id: props.branchId, date_from: props.dateFrom, date_to: props.dateTo })
      : financeApi.exportTurnover({ period: props.period, branch_id: props.branchId }))
  } catch {
    /* toast */
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <template v-if="kind === 'cashflow'">
    <div v-if="auth.can('finance.export')" class="toolbar"><span class="sp" /><UiButton size="sm" icon="dl" :loading="exporting" @click="exportXlsx">Excel</UiButton></div>
    <UiCard flush data-testid="fin-cashflow">
      <div v-if="!cf" class="card-pad"><UiSkeleton :lines="8" /></div>
      <div v-else class="scroll-x">
        <table class="tbl fs">
          <thead><tr><th>{{ t('nv.fs.line') }}</th><th v-for="c in cols" :key="c.branch_id ?? 0" class="r">{{ c.branch }}</th></tr></thead>
          <tbody>
            <tr class="hl"><td>{{ t('nv.fs.opening') }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num"><b>{{ m(c.opening) }}</b></td></tr>
            <tr class="sec"><td :colspan="cols.length + 1">{{ t('nv.fs.in') }}</td></tr>
            <tr><td class="sub"><b>{{ t('nv.fs.inPay') }}</b></td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num"><b>{{ m(c.in_split?.pay) }}</b></td></tr>
            <tr><td class="sub"><b>{{ t('nv.fs.inBook') }}</b></td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num"><b>{{ m(c.in_split?.book) }}</b></td></tr>
            <tr v-if="cols.some((c) => c.in_split?.other)"><td class="sub">{{ t('nv.fs.inOther') }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num">{{ m(c.in_split?.other) }}</td></tr>
            <tr class="mth"><td :colspan="cols.length + 1">{{ t('nv.fs.byMethod') }}</td></tr>
            <tr v-for="k in keys('in_by_method')" :key="k"><td class="sub">{{ k }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num">{{ m(c.in_by_method[k]) }}</td></tr>
            <tr class="tot"><td>{{ t('nv.fs.inTotal') }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num"><b>{{ m(c.in) }}</b></td></tr>
            <tr class="sec"><td :colspan="cols.length + 1">{{ t('nv.fs.out') }}</td></tr>
            <tr><td class="sub">{{ t('nv.fs.refunds') }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num">{{ m(c.refunds) }}</td></tr>
            <tr v-for="k in keys('out_by_category')" :key="k"><td class="sub">{{ k }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num">{{ m(c.out_by_category[k]) }}</td></tr>
            <tr class="tot"><td>{{ t('nv.fs.outTotal') }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num"><b>{{ m(c.out) }}</b></td></tr>
            <tr class="hl"><td>{{ t('nv.fs.closing') }}</td><td v-for="c in cols" :key="c.branch_id ?? 0" class="r num" :class="{ redc: c.closing < 0 }"><b>{{ m(c.closing) }}</b></td></tr>
          </tbody>
        </table>
      </div>
    </UiCard>
  </template>

  <template v-else>
    <div class="toolbar">
      <UiSegmented v-model="part" :options="parts" :label="t('nv.fs.turnover')" size="sm" />
      <UiSwitch v-if="part === 'students'" v-model="debtOnly" :label="t('nv.fs.debtOnly', { n: tv?.debtors ?? 0 })" />
      <span class="sp" />
      <UiButton v-if="auth.can('finance.export')" size="sm" icon="dl" :loading="exporting" @click="exportXlsx">Excel</UiButton>
    </div>
    <UiCard flush data-testid="fin-turnover">
      <div v-if="!tv || !total" class="card-pad"><UiSkeleton :lines="8" /></div>
      <div v-else class="scroll-x tall">
        <table class="tbl fs">
          <thead>
            <tr>
              <th>{{ t(`nv.fs.who.${part}`) }}</th><th class="r">{{ t('nv.fs.opening') }}</th>
              <th class="r">{{ t(`nv.fs.debit.${part}`) }}</th><th class="r">{{ t(`nv.fs.credit.${part}`) }}</th><th class="r">{{ t('nv.fs.closing') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(r, i) in rows" :key="i">
              <td>
                <RouterLink v-if="r.student_id" :to="`/students/${r.student_id}`">{{ r.name }}</RouterLink><template v-else>{{ r.name }}</template>
                <span v-if="r.branch || r.position" class="muted sm"> · {{ r.branch ?? r.position }}</span>
              </td>
              <td class="r num">{{ val(r.opening) }}</td><td class="r num">{{ val(r.debit) }}</td><td class="r num">{{ val(r.credit) }}</td>
              <td class="r num" :class="{ redc: r.closing < 0 }"><b>{{ val(r.closing) }}</b></td>
            </tr>
            <tr v-if="!debtOnly || part !== 'students'" class="tot">
              <td><b>{{ t('nv.fs.total') }}</b></td><td class="r num"><b>{{ val(total.opening) }}</b></td><td class="r num"><b>{{ val(total.debit) }}</b></td>
              <td class="r num"><b>{{ val(total.credit) }}</b></td><td class="r num"><b>{{ val(total.closing) }}</b></td>
            </tr>
          </tbody>
        </table>
      </div>
    </UiCard>
  </template>
</template>

<style scoped>
.fs { min-width: 620px }
.fs tr.mth td { color: var(--muted); font-size: 11.5px; padding-top: 8px }
.fs tr.sec td { font-weight: 700; color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; padding-top: 14px }
.fs td.sub { padding-left: 28px }
.fs tr.hl td { background: color-mix(in srgb, var(--navy) 6%, transparent) }
.fs .sm { font-size: 12px }
.tall { max-height: 70vh; overflow-y: auto }
</style>
