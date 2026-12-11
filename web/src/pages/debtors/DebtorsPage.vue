<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiEmptyState, UiSkeleton } from '@/components/ui'
import { debtApi, type Debtors } from '@/api/tasks'
import { useBranchStore } from '@/stores/branch'
import type { Locale } from '@/i18n'
import { dmy } from '@/utils/dates'
import { formatPhone } from '@/utils/phone'

/** «Должники» (owner, 11.12.2026): who owes lessons, since when, and how the work with each of them goes. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const branch = useBranchStore()
const data = ref<Debtors | null>(null)
async function load() {
  data.value = null
  data.value = await debtApi.list(branch.filterId).catch(() => null)
}
watch(() => branch.filterId, load)
onMounted(load)
</script>

<template>
  <div class="ph"><div><h1>{{ t('nav.debtors') }}</h1></div></div>
  <div v-if="data" class="grid kpis" style="margin-bottom: 16px" data-testid="debt-tiles">
    <div class="card kpi"><div class="k">{{ t('nv.debt.count') }}</div><div class="v num">{{ data.count }}</div></div>
    <div class="card kpi"><div class="k">{{ t('nv.debt.sum') }}</div><div class="v num">{{ data.lessons }}</div></div>
    <div v-for="b in data.branches" :key="b.branch_id" class="card kpi"><div class="k">{{ b.branch }}</div><div class="v num">{{ b.count }} <small>· {{ t('nv.debt.lessons', { n: b.lessons }) }}</small></div></div>
  </div>
  <UiCard flush>
    <div v-if="!data" class="card-pad"><UiSkeleton :lines="8" /></div>
    <UiEmptyState v-else-if="!data.items.length" icon="wallet" :title="t('nv.debt.none')" />
    <div v-else class="scroll-x">
      <table class="tbl" style="min-width: 860px" data-testid="debtors">
        <thead><tr><th>{{ t('nv.debt.student') }}</th><th>{{ t('nv.splan.branch') }}</th><th class="r">{{ t('nv.debt.debt') }}</th><th class="r">{{ t('nv.debt.days') }}</th><th>{{ t('nv.debt.lastPay') }}</th><th>{{ t('nv.debt.work') }}</th></tr></thead>
        <tbody>
          <tr v-for="r in data.items" :key="r.student_id">
            <td><RouterLink :to="`/students/${r.student_id}`">{{ r.name }}</RouterLink><div v-if="r.phone" class="muted" style="font-size: 12px">{{ formatPhone(r.phone) }}</div></td>
            <td>{{ r.branch }}</td>
            <td class="r num redc"><b>{{ r.lessons }}</b></td>
            <td class="r num">{{ r.days ?? '—' }}</td>
            <td>{{ r.last_payment_at ? dmy(r.last_payment_at, loc) : '—' }}</td>
            <td>
              <RouterLink v-if="r.task_id" :to="`/tasks/${r.task_id}`">
                {{ r.result ? t(`nv.debt.r.${r.result}`) : t('nv.debt.taskOpen') }}<template v-if="r.result === 'promised' && r.promise_date"> · {{ dmy(r.promise_date, loc) }}</template>
              </RouterLink>
              <span v-else class="muted">{{ t('nv.debt.noTask') }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </UiCard>
</template>
