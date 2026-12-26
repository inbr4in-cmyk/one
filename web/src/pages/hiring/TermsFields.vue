<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiField, UiInput, UiSelect } from '@/components/ui'
import type { ContractList } from '@/api/hiring'

/** The contract blank for the position and the terms it asks (hours, sums, a foreigner's permit), in «Принять» and after it. */
const props = defineProps<{ list: ContractList | null; terms: Record<string, string> }>()
const contract = defineModel<string>('contract', { required: true })
const months = defineModel<number>('months', { required: true })
const { t } = useI18n()
const NUM = new Set(['week_hours', 'pay_amount', 'trial_rate', 'equipment_comp'])
const DATE = new Set(['permit_until'])
const options = computed(() => [
  ...(props.list?.default || !props.list?.items.length ? [{ value: '', label: t('hr.terms.common') }] : []),
  ...(props.list?.items ?? []).map((x) => ({ value: x.code, label: x.title })),
])
const asks = computed(() => props.list?.items.find((x) => x.code === contract.value)?.terms ?? [])
</script>

<template>
  <div class="grid2">
    <UiField :label="t('hr.terms.contract')"><UiSelect v-model="contract" :options="options" :label="t('hr.terms.contract')" block /></UiField>
    <UiInput :model-value="String(months)" @update:model-value="(x: string) => (months = Math.max(0, Math.min(6, Number(x) || 0)))" type="number" :min="0" :max="6" :label="t('hr.terms.probation')" />
    <UiField :label="t('hr.terms.work_mode')">
      <UiSelect :model-value="terms.work_mode ?? 'full'" @update:model-value="(x: string | number) => (terms.work_mode = String(x))" :options="[{ value: 'full', label: t('hr.terms.full') }, { value: 'part', label: t('hr.terms.part') }]" :label="t('hr.terms.work_mode')" block />
    </UiField>
    <UiInput v-model="terms.term_until" type="date" :label="t('hr.terms.term_until')" />
    <template v-for="f in asks" :key="f">
      <UiInput v-if="DATE.has(f)" v-model="terms[f]" type="date" :label="t(`hr.terms.${f}`)" />
      <UiInput v-else v-model="terms[f]" :type="NUM.has(f) ? 'number' : 'text'" :min="0" :maxlength="300" :label="t(`hr.terms.${f}`)" />
    </template>
  </div>
</template>

<style scoped>
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px }
</style>
