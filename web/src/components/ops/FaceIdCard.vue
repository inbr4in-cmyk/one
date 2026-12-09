<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiPrompt, UiSelect } from '@/components/ui'
import { payrollApi, type FaceLesson, type FacePerson, type FaceReport } from '@/api/payroll'
import { useToastStore } from '@/stores/toast'
import { money } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

/** Face ID: the door device's month report under the timesheet — who came when, late lessons, fines. */
const props = defineProps<{ period: string; branchId: number }>()
const emit = defineEmits<{ applied: [] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const rep = ref<FaceReport | null>(null)
const busy = ref(false)
const open = ref<number | null>(null)
const confirm = ref(false)
const input = ref<HTMLInputElement | null>(null)

async function load() {
  try { rep.value = await payrollApi.faceReport(props.period, props.branchId) } catch { rep.value = null }
}
watch(() => [props.period, props.branchId], () => { rep.value = null; open.value = null; load() }, { immediate: true })

const staffOptions = computed(() => [{ value: 0, label: '—' }, ...(rep.value?.staff ?? []).map((s) => ({ value: s.id, label: s.full_name }))])
const shown = computed(() => (rep.value?.people ?? []).filter((p) => p.days > 0 || p.lessons.length))
const totals = computed(() => {
  const p = shown.value
  return { late: p.reduce((a, x) => a + x.late, 0), fines: p.reduce((a, x) => a + x.fines, 0), fineSum: p.reduce((a, x) => a + x.fine_sum, 0) }
})

async function pick(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (input.value) input.value.value = ''
  if (!file) return
  busy.value = true
  try {
    const r = await payrollApi.faceUpload(props.branchId, file)
    toast.ok(t('nv.face.loaded', { n: r.added, from: r.from.slice(8) + '.' + r.from.slice(5, 7), to: r.to.slice(8) + '.' + r.to.slice(5, 7) }))
    if (r.period !== props.period) toast.error(t('nv.face.otherMonth', { m: r.period.slice(5) + '.' + r.period.slice(0, 4) }))
    await load()
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
async function setUser(p: FacePerson, v: number) {
  try {
    await payrollApi.facePerson(p.person_id, v || null)
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  }
  await load()
}
async function apply() {
  confirm.value = false
  busy.value = true
  try {
    const r = await payrollApi.faceApply(props.branchId, props.period)
    toast.ok(t('nv.face.applied', { late: r.late, fines: r.fines, days: r.days }))
    await load()
    emit('applied')
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
const dm = (iso: string) => `${iso.slice(8)}.${iso.slice(5, 7)}`
const tone = (k: FaceLesson['kind']) => (k === 'late' ? 'red' : k === 'fine' || k === 'check' ? 'warn' : undefined)
</script>

<template>
  <UiCard class="face" data-testid="face-card">
    <div class="face-h">
      <h3 class="m0">Face ID</h3>
      <span v-if="rep?.events" class="muted">{{ t('nv.face.events', { n: rep.events }) }}</span>
      <span class="sp" />
      <input ref="input" type="file" accept=".xls,.html,.htm" hidden data-testid="face-file" @change="pick" />
      <UiButton size="sm" variant="ghost" icon="clip" :loading="busy" @click="input?.click()">{{ t('nv.face.upload') }}</UiButton>
      <UiButton v-if="rep?.events" size="sm" variant="navy" :disabled="busy || rep.locked || !rep.todo" data-testid="face-apply" @click="confirm = true">{{ t('nv.face.apply') }}</UiButton>
    </div>
    <div v-if="rep?.events && shown.length" class="face-wrap">
      <table class="tbl">
        <thead>
          <tr>
            <th>{{ t('nv.face.name') }}</th><th>{{ t('nv.face.staff') }}</th><th class="r">{{ t('nv.face.days') }}</th>
            <th class="r">{{ t('nv.face.late') }}</th><th class="r">{{ t('nv.face.fines') }}</th><th class="r">{{ t('nv.face.check') }}</th><th class="r">{{ t('nv.face.noPass') }}</th><th />
          </tr>
        </thead>
        <tbody>
          <template v-for="p in shown" :key="p.person_id">
            <tr>
              <td><b>{{ p.name }}</b></td>
              <td><UiSelect :model-value="p.user_id ?? 0" :options="staffOptions" :label="t('nv.face.staff')" :disabled="rep.locked" @update:model-value="(v: number) => setUser(p, v)" /></td>
              <td class="r num">{{ p.days }}</td>
              <td class="r num"><template v-if="p.late"><b class="bad">{{ p.late }}</b><span v-if="p.late_lost" class="muted"> · −{{ money(p.late_lost, loc) }}</span></template><template v-else>—</template></td>
              <td class="r num"><template v-if="p.fines"><b class="bad">{{ p.fines }}</b><span class="muted"> · −{{ money(p.fine_sum, loc) }}</span></template><template v-else>—</template></td>
              <td class="r num">{{ p.check || '—' }}</td>
              <td class="r num">{{ p.no_pass || '—' }}</td>
              <td class="r"><button v-if="p.lessons.length" type="button" class="linkbtn" @click="open = open === p.person_id ? null : p.person_id">{{ open === p.person_id ? t('nv.face.hide') : t('nv.face.show') }}</button></td>
            </tr>
            <tr v-if="open === p.person_id" class="face-det">
              <td colspan="8">
                <div v-for="x in p.lessons" :key="x.lesson_id" class="face-row">
                  <span class="num">{{ dm(x.day) }}</span>
                  <RouterLink :to="`/attendance/${x.lesson_id}`">{{ x.group }}, {{ x.starts }}</RouterLink>
                  <span class="muted">{{ x.came ? t('nv.face.came', { t: x.came }) : t('nv.face.noPassOne') }}</span>
                  <UiChip small :tone="tone(x.kind)">{{ t(`nv.face.kind.${x.kind}`, { n: x.minutes ?? 0 }) }}</UiChip>
                  <span v-if="x.applied" class="muted">{{ t('nv.face.done') }}</span>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
        <tfoot>
          <tr><td colspan="3"><b>{{ t('nv.face.total') }}</b></td><td class="r num"><b>{{ totals.late }}</b></td><td class="r num"><b>{{ totals.fines }}</b><span v-if="totals.fineSum" class="muted"> · −{{ money(totals.fineSum, loc) }}</span></td><td colspan="3" /></tr>
        </tfoot>
      </table>
    </div>
    <UiPrompt v-model:open="confirm" :title="t('nv.face.applyTitle')" :text="t('nv.face.applyText')" :confirm-label="t('nv.face.apply')" @confirm="apply" />
  </UiCard>
</template>

<style scoped>
.face { margin-top: 16px }
.face-h { display: flex; align-items: center; gap: 10px; flex-wrap: wrap }
.face-h .sp { flex: 1 }
.face-wrap { overflow-x: auto; margin-top: 12px }
.bad { color: var(--red-600) }
.face-det td { background: var(--navy-50) }
.face-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; padding: 4px 0; font-size: 13px }
</style>
