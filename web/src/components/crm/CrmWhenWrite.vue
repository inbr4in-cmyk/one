<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiInput, UiSegmented, UiSelect } from '@/components/ui'
import { whenWriteApi, type WhenWrite } from '@/api/crm'
import { useRefsStore } from '@/stores/refs'
import { addDays, isoDate, schoolNow } from '@/utils/dates'

/** «Когда пишут» (owner's ТЗ 26.12.2026): when clients write and call, by weekday and hour, and how many got no answer. */
const { t } = useI18n()
const refs = useRefsStore()
const now = schoolNow()
const f = reactive({ from: isoDate(addDays(now, -27)), to: isoDate(now), branch_id: 0, channel: 'all' })
const data = ref<WhenWrite | null>(null)
const hours = Array.from({ length: 15 }, (_, i) => i + 7) // 07..21; the rest is summed into the edges
const days = computed(() => [0, 1, 2, 3, 4, 5, 6].map((d) => t(`nv.ww.d${d}`)))
const channels = computed(() => ['all', 'whatsapp', 'instagram', 'calls'].map((v) => ({ value: v, label: t(`nv.ww.ch.${v}`) })))
const branchOpts = computed(() => [{ value: 0, label: t('nv.calls.all') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))])
function cell(d: number, h: number) {
  const g = data.value?.grid[d]
  if (!g) return { n: 0, lost: 0 }
  if (h === 7) return g.slice(0, 8).reduce((a, c) => ({ n: a.n + c.n, lost: a.lost + c.lost }), { n: 0, lost: 0 })
  if (h === 21) return g.slice(21).reduce((a, c) => ({ n: a.n + c.n, lost: a.lost + c.lost }), { n: 0, lost: 0 })
  return g[h]!
}
const max = computed(() => Math.max(1, ...[0, 1, 2, 3, 4, 5, 6].flatMap((d) => hours.map((h) => cell(d, h).n))))
async function load() {
  data.value = await whenWriteApi.get({ date_from: f.from, date_to: f.to, branch_id: f.branch_id || null, channel: f.channel }).catch(() => null)
}
watch(f, load)
onMounted(load)
</script>

<template>
  <UiCard :title="t('nv.ww.title')" data-testid="when-write">
    <div class="toolbar">
      <UiInput v-model="f.from" type="date" :max="f.to" class="tb-date" :aria-label="t('payments.from')" />
      <UiInput v-model="f.to" type="date" :min="f.from" class="tb-date" :aria-label="t('payments.to')" />
      <UiSelect v-model="f.branch_id" :options="branchOpts" :label="t('branch.label')" size="sm" />
      <UiSegmented v-model="f.channel" :options="channels" :label="t('nv.ww.title')" />
    </div>
    <p v-if="data" class="muted">{{ t('nv.ww.total', { chats: data.total.chats, calls: data.total.calls, lost: data.total.lost }) }}</p>
    <div class="scroll-x">
      <table class="ww">
        <thead><tr><th /><th v-for="h in hours" :key="h">{{ h === 7 ? '≤7' : h === 21 ? '21+' : h }}</th></tr></thead>
        <tbody>
          <tr v-for="(dn, d) in days" :key="d">
            <th>{{ dn }}</th>
            <td v-for="h in hours" :key="h" :style="{ background: `color-mix(in srgb, var(--navy, #1b2a6b) ${Math.round((cell(d, h).n / max) * 70)}%, transparent)` }"
                :class="{ hot: cell(d, h).n / max > 0.45 }" :title="t('nv.ww.cell', { n: cell(d, h).n, lost: cell(d, h).lost })">
              <b v-if="cell(d, h).n">{{ cell(d, h).n }}</b><small v-if="cell(d, h).lost" class="lost">{{ cell(d, h).lost }}</small>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </UiCard>
</template>

<style scoped>
.ww { border-collapse: separate; border-spacing: 3px; min-width: 760px; width: auto }
.ww td { width: 44px; height: 36px; text-align: center; border-radius: 6px; font-size: 13px; position: relative }
.ww td.hot { color: #fff }
.ww td .lost { position: absolute; right: 3px; bottom: 1px; font-size: 10px; color: var(--red, #c8102e); font-weight: 700 }
.ww td.hot .lost { color: #ffd2d8 }
.ww th { width: 36px; font-weight: 600; font-size: 12px; color: var(--muted) }
</style>
