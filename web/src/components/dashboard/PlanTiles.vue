<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { planApi, type PlanTile } from '@/api/plan'
import { useBranchStore } from '@/stores/branch'

/** The running week against the plan, by branch: the same numbers as the «План» section (owner's ТЗ, 08.12.2026). */
const { t } = useI18n()
const branch = useBranchStore()
const rows = ref<PlanTile[]>([])
onMounted(async () => (rows.value = await planApi.tile().catch(() => [])))
const shown = computed(() => rows.value.filter((r) => (branch.filterId === null || r.branch_id === branch.filterId) && (r.sales.plan || r.leads.plan)))
const tone = (p: number | null) => (p === null ? '' : p >= 100 ? 'ok' : p >= 70 ? 'warn' : 'bad')
</script>

<template>
  <div v-if="shown.length" class="pt-row" data-testid="plan-tiles">
    <RouterLink v-for="r in shown" :key="r.branch_id" to="/plan" class="card pt">
      <div class="k">{{ t('nv.splan.tile') }} · {{ r.branch }}</div>
      <div class="ln"><span>{{ t('nv.splan.tileSales') }}</span><b :class="tone(r.sales.percent)">{{ t('nv.splan.of', { x: r.sales.fact, y: r.sales.plan }) }}</b></div>
      <div class="ln"><span>{{ t('nv.splan.tileLeads') }}</span><b :class="tone(r.leads.percent)">{{ t('nv.splan.of', { x: r.leads.fact, y: r.leads.plan }) }}</b></div>
    </RouterLink>
  </div>
</template>

<style scoped>
.pt-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; margin-bottom: 16px }
.pt { display: block; padding: 16px 18px; color: var(--ink); text-decoration: none }
.pt .k { font-size: 13px; color: var(--muted); margin-bottom: 8px }
.pt .ln { display: flex; justify-content: space-between; gap: 12px; padding: 3px 0; font-size: 15px }
.pt b.ok { color: #14703f }
.pt b.warn { color: #8a5a00 }
.pt b.bad { color: #b00d23 }
</style>
