<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiInput, UiModal, UiSegmented, UiSelect } from '@/components/ui'
import { closuresApi, type Closure, type ClosureKind, type ClosurePreview } from '@/api/academics'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { useTeachers } from '@/composables/useTeachers'
import { dayLabel, dmy, parseDate } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Школа не работает» (owner's ТЗ 01.01.2027), or mass cancelling of lessons (mode 'bulk'). */
const props = defineProps<{
  mode: 'closure' | 'bulk'
  day: string
  to?: string
  kind?: ClosureKind
  branchId: number | null
  wholeSchool: boolean
  /** the marks already on this day: shown with «Снять отметку» */
  existing: Closure[]
  groups?: { id: number; name: string }[]
}>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ done: [] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const teachers = useTeachers()

const f = reactive({ kind: 'holiday' as ClosureKind, reason: '', from: '', to: '', branch: 0, teacher: 0, group: 0 })
const prev = ref<ClosurePreview | null>(null)
const busy = ref(false)
watch(open, (v) => {
  if (!v) return
  Object.assign(f, { kind: props.kind ?? 'holiday', reason: '', from: props.day, to: props.to ?? props.day,
    branch: props.branchId ?? (props.wholeSchool ? 0 : refs.branches[0]?.id ?? 0), teacher: 0, group: 0 })
  prev.value = null
  void loadPreview()
}, { immediate: true })

const kinds = computed(() => (['weekend', 'holiday', 'vacation'] as const).map((k) => ({ value: k, label: t(`nv.cl.k.${k}`) })))
const branchOpts = computed(() => [
  ...(props.wholeSchool ? [{ value: 0, label: t('nv.cl.school') }] : []),
  ...refs.branches.map((b) => ({ value: b.id, label: b.name })),
])
const teacherOpts = computed(() => [{ value: 0, label: t('nv.cl.anyTeacher') }, ...teachers.value.map((x) => ({ value: x.id, label: x.name }))])
const groupOpts = computed(() => [{ value: 0, label: t('nv.cl.anyGroup') }, ...(props.groups ?? []).map((g) => ({ value: g.id, label: g.name }))])
const range = computed(() => ({ date_from: f.from, date_to: f.to, branch_id: f.branch || null }))
const valid = computed(() => !!f.from && !!f.to && f.from <= f.to && f.reason.trim().length >= 3)

async function loadPreview() {
  if (!f.from || !f.to || f.from > f.to) return (prev.value = null)
  try {
    prev.value = props.mode === 'bulk'
      ? await closuresApi.bulkPreview({ ...range.value, teacher_id: f.teacher || null, group_id: f.group || null })
      : await closuresApi.preview(range.value)
  } catch {
    prev.value = null
  }
}
watch(() => [f.from, f.to, f.branch, f.teacher, f.group], loadPreview)

async function save() {
  busy.value = true
  try {
    if (props.mode === 'bulk') {
      const r = await closuresApi.bulk({ ...range.value, teacher_id: f.teacher || null, group_id: f.group || null, reason: f.reason.trim() })
      toast.ok(t('nv.cl.cancelled', { n: r.cancelled }))
    } else {
      const r = await closuresApi.create({ ...range.value, kind: f.kind, reason: f.reason.trim() })
      toast.ok(t('nv.cl.saved', { n: r.lessons }))
    }
    open.value = false
    emit('done')
  } catch {
    /* toast */
  } finally {
    busy.value = false
  }
}
async function lift(c: Closure) {
  busy.value = true
  try {
    const r = await closuresApi.remove(c.id)
    toast.ok(t('nv.cl.lifted', { n: r.lessons_back }))
    open.value = false
    emit('done')
  } catch {
    /* toast */
  } finally {
    busy.value = false
  }
}
const span = (c: Closure) => (c.date_from === c.date_to ? dmy(c.date_from, loc.value) : `${dmy(c.date_from, loc.value)} — ${dmy(c.date_to, loc.value)}`)
</script>

<template>
  <UiModal v-model:open="open" :title="mode === 'bulk' ? t('nv.cl.bulk') : t('nv.cl.title')">
    <div class="stack">
      <div v-for="c in existing" :key="c.id" class="alert warn cl-ex" data-testid="cl-existing">
        <div class="grow"><b>{{ c.label }}</b><span>{{ span(c) }} · {{ c.branch ?? t('nv.cl.school') }} · {{ t('nv.cl.nLessons', { n: c.lessons }) }}</span></div>
        <UiButton size="sm" :loading="busy" data-testid="cl-lift" @click="lift(c)">{{ t('nv.cl.lift') }}</UiButton>
      </div>
      <UiSegmented v-if="mode === 'closure'" v-model="f.kind" :options="kinds" :label="t('nv.cl.kind')" />
      <UiInput v-model="f.reason" :label="mode === 'bulk' ? t('nv.cl.bulkReason') : t('nv.cl.reason')" :placeholder="mode === 'bulk' ? '' : t('nv.cl.reasonPh')" data-testid="cl-reason" />
      <div class="cl-row">
        <UiInput v-model="f.from" type="date" :label="t('nv.cl.from')" />
        <UiInput v-model="f.to" type="date" :min="f.from" :label="t('nv.cl.to')" />
        <UiSelect v-model="f.branch" :options="branchOpts" :label="t('branch.label')" />
      </div>
      <div v-if="mode === 'bulk'" class="cl-row">
        <UiSelect v-model="f.teacher" :options="teacherOpts" :label="t('nv.cl.teacher')" />
        <UiSelect v-model="f.group" :options="groupOpts" :label="t('nv.cl.group')" />
      </div>
      <div v-if="prev" class="cl-prev" data-testid="cl-preview">
        <b>{{ t('nv.cl.willCancel', { n: prev.total }) }}</b>
        <table v-if="prev.rows.length" class="tbl">
          <tbody><tr v-for="r in prev.rows" :key="r.day + r.branch_id"><td>{{ dayLabel(parseDate(r.day), loc, { weekday: 'short', day: 'numeric', month: 'long' }) }}</td><td>{{ r.branch }}</td><td class="r num">{{ r.lessons }}</td></tr></tbody>
        </table>
      </div>
    </div>
    <template #footer>
      <UiButton variant="ghost" @click="open = false">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :disabled="!valid" :loading="busy" data-testid="cl-save" @click="save">{{ mode === 'bulk' ? t('nv.cl.doBulk') : t('nv.cl.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.cl-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; }
.cl-prev { background: var(--bg-soft, #f5f7fb); border-radius: 10px; padding: 10px 12px; }
.cl-prev .tbl { margin-top: 6px; }
.cl-ex { margin: 0; }
</style>
