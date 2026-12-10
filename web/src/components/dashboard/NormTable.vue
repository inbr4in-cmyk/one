<script setup lang="ts">
// «Норма 3 в день» (owner, 10.12.2026): the days of the month, trial visits and sales apart, a column per person.
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiModal, UiSegmented } from '@/components/ui'
import { financeApi, type NormCell, type NormTable } from '@/api/finance'
import { dmy } from '@/utils/dates'
import { num, periodLabel } from '@/utils/period'
import type { Locale } from '@/i18n'

const props = defineProps<{ month: string; branchId: number | null }>()
const { t, locale } = useI18n()
const data = ref<NormTable | null>(null)
const kind = ref<'trial_visit' | 'sale'>('trial_visit')
const shown = ref<{ title: string; names: string[] } | null>(null)

async function load() {
  data.value = await financeApi.norm({ month: props.month, branch_id: props.branchId }).catch(() => null)
}
watch(() => [props.month, props.branchId], load, { immediate: true })
const section = () => data.value?.sections.find((s) => s.kind === kind.value)
const open = (c: NormCell, who: string, day: string) => (shown.value = { title: `${who} · ${dmy(day, locale.value as Locale)}`, names: c.names })
</script>

<template>
  <UiCard v-if="data" :title="t('nv.norm.title')" flush style="margin-bottom: 16px" data-testid="dash-norm">
    <template #actions><span class="muted" style="font-size: 12px">{{ periodLabel(data.month, locale as Locale) }}</span></template>
    <div class="card-pad" style="padding-bottom: 0">
      <UiSegmented v-model="kind" :options="[{ value: 'trial_visit', label: t('nv.norm.trials') }, { value: 'sale', label: t('nv.norm.sales') }]" :label="t('nv.norm.title')" size="sm" />
    </div>
    <div v-if="section()?.days.length" class="scroll-x">
      <table class="tbl nt">
        <thead><tr><th>{{ t('nv.norm.day') }}</th><th v-for="p in section()!.people" :key="p.id" class="r">{{ p.name }}</th></tr></thead>
        <tbody class="num">
          <tr v-for="d in section()!.days" :key="d.day">
            <td>{{ dmy(d.day, locale as Locale) }}</td>
            <td v-for="(c, i) in d.cells" :key="i" class="r">
              <button v-if="c" type="button" class="nt-c" :class="{ ok: c.n >= data.norm }" @click="open(c, section()!.people[i]!.name, d.day)">{{ c.n }}<b v-if="c.over"> (+{{ c.over }})</b></button>
              <span v-else class="muted">0</span>
            </td>
          </tr>
        </tbody>
        <tfoot class="num">
          <tr><td>{{ t('nv.norm.total') }}</td><td v-for="(x, i) in section()!.totals" :key="i" class="r"><b>{{ x.n }}</b></td></tr>
          <tr><td>{{ t('nv.norm.over') }}</td><td v-for="(x, i) in section()!.totals" :key="i" class="r">{{ x.over }}</td></tr>
          <tr><td>{{ t('nv.norm.bonus') }}</td><td v-for="(x, i) in section()!.totals" :key="i" class="r">{{ num(x.bonus, locale as Locale) }} ₸</td></tr>
        </tfoot>
      </table>
    </div>
    <p v-else class="muted m0 card-pad">{{ t('nv.norm.none') }}</p>
  </UiCard>
  <UiModal :open="!!shown" :title="shown?.title ?? ''" @update:open="(v: boolean) => !v && (shown = null)">
    <ol v-if="shown" class="nt-names"><li v-for="(n, i) in shown.names" :key="i">{{ n }}</li></ol>
  </UiModal>
</template>

<style scoped>
.nt td, .nt th { white-space: nowrap; }
.nt tfoot td { border-top: 1px solid var(--line); }
.nt-c { border: 0; background: var(--navy-50); color: var(--ink); border-radius: 8px; padding: 3px 10px; cursor: pointer; font: inherit; }
.nt-c.ok { background: var(--ok-bg); color: var(--ok); }
.nt-c:hover { outline: 2px solid var(--line); }
.nt-names { margin: 0; padding-left: 22px; line-height: 1.8; }
</style>
