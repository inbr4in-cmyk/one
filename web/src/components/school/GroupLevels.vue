<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiField, UiInput, UiModal, UiSelect } from '@/components/ui'
import { academicsApi, type GroupLevelRow, type GroupMember } from '@/api/academics'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { addDays, dmy, isoDate, schoolNow, todayIso } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

/** «Изменить уровень» (owner, 17.12.2026): the group's levels one after another; the methodist moves it on after the final. */
const props = defineProps<{ groupId: number; levelId: number | null; members: GroupMember[] }>()
const emit = defineEmits<{ changed: [] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const rows = ref<GroupLevelRow[]>([])
const canChange = ref(false)
const nextId = ref<number | null>(null)
const open = ref(false)
const busy = ref(false)
const form = ref<{ level_id: number; on: string; keep: Record<number, boolean> }>({ level_id: 0, on: todayIso(), keep: {} })

async function load() {
  const r = await academicsApi.groupLevels(props.groupId).catch(() => null)
  rows.value = r?.items ?? []
  canChange.value = !!r?.can_change
  nextId.value = r?.next_level_id ?? null
}
watch(() => [props.groupId, props.levelId], load, { immediate: true })

const levelOptions = computed(() => refs.levels.filter((l) => l.id !== props.levelId).map((l) => ({ value: l.id, label: l.name })))
const minDay = computed(() => isoDate(addDays(schoolNow(), -92)))
const maxDay = computed(() => isoDate(addDays(schoolNow(), 31)))
function start() {
  form.value = { level_id: nextId.value ?? 0, on: todayIso(), keep: Object.fromEntries(props.members.map((m) => [m.student_id, true])) }
  open.value = true
}
async function save() {
  if (!form.value.level_id || !form.value.on) return
  busy.value = true
  try {
    const remove = props.members.filter((m) => !form.value.keep[m.student_id]).map((m) => m.student_id)
    await academicsApi.levelUp(props.groupId, { level_id: form.value.level_id, on: form.value.on, remove })
    open.value = false
    toast.ok(t('common.saved'))
    emit('changed')
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
const period = (r: GroupLevelRow) => [r.started_on ? dmy(r.started_on, loc.value) : '', r.finished_on ? dmy(r.finished_on, loc.value) : t('nv.glv.now')].filter(Boolean).join(' – ')
</script>

<template>
  <UiCard v-if="levelId" :title="t('nv.glv.title')" icon="level" data-testid="group-levels">
    <template v-if="canChange" #actions>
      <UiButton size="sm" variant="navy" icon="level" data-testid="level-up" @click="start">{{ t('nv.glv.change') }}</UiButton>
    </template>
    <div class="glv">
      <div v-for="(r, i) in rows" :key="i" class="glv-row" :class="{ cur: !r.finished_on }">
        <b>{{ r.level }}</b>
        <span class="muted">{{ period(r) }}</span>
        <UiChip v-if="r.finished_on" tone="ok" small>{{ t('nv.glv.done') }}</UiChip>
        <UiChip v-else tone="info" small>{{ t('nv.glv.current') }}</UiChip>
        <span v-if="r.finished_on" class="muted glv-n">{{ t('nv.glv.counts', { s: r.students, c: r.certificates }) }}</span>
      </div>
    </div>
  </UiCard>

  <UiModal :open="open" :title="t('nv.glv.change')" @update:open="(v) => (open = v)">
    <div class="glv-form">
      <UiField :label="t('nv.glv.next')"><UiSelect v-model="form.level_id" :options="levelOptions" :label="t('nv.glv.next')" block /></UiField>
      <UiInput v-model="form.on" type="date" :min="minDay" :max="maxDay" :label="t('nv.glv.from')" />
      <div class="glv-k">{{ t('nv.glv.who') }}</div>
      <label v-for="m in members" :key="m.student_id" class="glv-m">
        <input v-model="form.keep[m.student_id]" type="checkbox" />
        <span>{{ m.full_name }}</span>
        <em v-if="!form.keep[m.student_id]" class="redc">{{ t('nv.glv.out') }}</em>
      </label>
    </div>
    <template #footer="{ close }">
      <UiButton variant="ghost" @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :loading="busy" :disabled="!form.level_id || !form.on" data-testid="level-up-save" @click="save">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.glv { display: grid; gap: 8px }
.glv-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding: 8px 10px; border: 1px solid var(--line); border-radius: 10px }
.glv-row.cur { border-color: var(--navy-600) }
.glv-n { flex-basis: 100%; font-size: 12.5px }
.glv-form { display: grid; gap: 12px }
.glv-k { font-size: 13px; color: var(--muted) }
.glv-m { display: flex; align-items: center; gap: 8px; font-size: 14px }
.glv-m em { font-style: normal; font-size: 12px }
</style>
