<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCheck, UiChip, UiField, UiInput, UiModal, UiPrompt, UiSelect, UiSkeleton } from '@/components/ui'
import { refsApi, type RefCheck, type StudyRef } from '@/api/references'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy, todayIso } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Student card → «Справка об обучении» (owner's ТЗ, 17.12.2026): fill what is missing, preview, issue, the list. */
const props = defineProps<{ studentId: number }>()
const open = defineModel<boolean>('open', { required: true })
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const chk = ref<RefCheck | null>(null)
const list = ref<StudyRef[]>([])
const canVoid = ref(false)
const busy = ref(false)
const err = ref<string | null>(null)
const voiding = ref<StudyRef | null>(null)
const f = reactive({ purpose: '', with_birth: true, with_schedule: true, group_ids: [] as number[], level_id: 0, birth_date: '', gender: '' as '' | 'm' | 'f', study_start: '' })

async function load(first = false) {
  try {
    chk.value = await refsApi.check(props.studentId, {
      purpose: f.purpose || t('nv.ref.purposeDef'), with_birth: f.with_birth, with_schedule: f.with_schedule,
      group_ids: f.group_ids.join(',') || undefined, level_id: f.level_id || null,
    })
    if (first) {
      f.group_ids = chk.value.groups.filter((g) => g.picked).map((g) => g.id)
      f.birth_date = chk.value.card.birth_date ?? ''
      f.gender = (chk.value.card.gender as 'm' | 'f' | null) ?? ''
      f.study_start = chk.value.card.study_start ?? chk.value.study_start_hint ?? ''
    }
  } catch (e) {
    err.value = apiErr(e)
  }
}
async function loadList() {
  const r = await refsApi.ofStudent(props.studentId).catch(() => ({ items: [], can_void: false }))
  list.value = r.items
  canVoid.value = r.can_void
}
watch(open, (v) => {
  if (!v) return
  Object.assign(f, { purpose: t('nv.ref.purposeDef'), with_birth: true, with_schedule: true, group_ids: [], level_id: 0, birth_date: '', gender: '', study_start: '' })
  chk.value = null
  err.value = null
  load(true)
  loadList()
}, { immediate: true })
watch(() => [f.with_birth, f.with_schedule, f.group_ids.join(','), f.level_id], () => open.value && chk.value && load())

const need = computed(() => new Set(chk.value?.missing ?? []))
const levelOptions = computed(() => [{ value: 0, label: '—' }, ...refs.levels.filter((l) => !/indiv|инд/i.test(l.name)).map((l) => ({ value: l.id, label: l.name }))])
const genderOptions = computed(() => [{ value: '', label: '—' }, { value: 'm', label: t('nv.ref.m') }, { value: 'f', label: t('nv.ref.f') }])
const d = computed(() => chk.value?.data)
const who = computed(() => ((f.gender || d.value?.gender) === 'f' ? 'она' : 'он'))
const ready = computed(() => !!chk.value && !chk.value.blocks.length
  && (!need.value.has('birth_date') || !!f.birth_date) && (!need.value.has('gender') || !!f.gender)
  && (!need.value.has('study_start') || !!f.study_start) && (!need.value.has('level') || !!f.level_id))

async function make() {
  busy.value = true
  err.value = null
  try {
    const r = await refsApi.issue(props.studentId, {
      purpose: f.purpose.trim() || t('nv.ref.purposeDef'), with_birth: f.with_birth, with_schedule: f.with_schedule,
      group_ids: f.group_ids.length ? f.group_ids : null, level_id: f.level_id || null,
      birth_date: need.value.has('birth_date') ? f.birth_date || null : null, gender: f.gender || null,
      study_start: need.value.has('study_start') ? f.study_start || null : null,
    })
    toast.ok(t('nv.ref.made', { n: r.number }))
    await refsApi.pdf(r.id)
    await Promise.all([load(), loadList()])
  } catch (e) {
    err.value = apiErr(e)
  } finally {
    busy.value = false
  }
}
async function doVoid(reason: string) {
  if (!voiding.value) return
  await refsApi.void(voiding.value.id, reason)
  voiding.value = null
  await Promise.all([load(), loadList()])
}
function toggleGroup(id: number, on: boolean) {
  f.group_ids = on ? [...f.group_ids, id] : f.group_ids.filter((x) => x !== id)
}
</script>

<template>
  <UiModal v-model:open="open" :title="t('nv.ref.title')" wide>
    <UiSkeleton v-if="!chk" :lines="6" />
    <div v-else class="stack rf">
      <p v-for="b in chk.blocks" :key="b" class="form-err" role="alert">{{ b }}</p>
      <p v-for="w in chk.warnings" :key="w" class="rf-warn">{{ w }}</p>
      <div class="form-2">
        <UiInput v-model="f.purpose" :label="t('nv.ref.purpose')" :maxlength="255" />
        <div class="stack" style="gap: 6px; padding-top: 22px">
          <UiCheck v-model="f.with_birth" :label="t('nv.ref.withBirth')" />
          <UiCheck v-model="f.with_schedule" :label="t('nv.ref.withSchedule')" />
        </div>
      </div>
      <div v-if="chk.groups.length > 1" class="rf-groups">
        <small class="muted">{{ t('nv.ref.groups') }}</small>
        <UiCheck v-for="g in chk.groups" :key="g.id" :model-value="f.group_ids.includes(g.id)" :label="`${g.name}${g.level ? ` · ${g.level}` : ''}`" @update:model-value="(v: boolean) => toggleGroup(g.id, v)" />
      </div>
      <div v-if="need.size" class="rf-need">
        <b>{{ t('nv.ref.need') }}</b>
        <div class="form-2">
          <UiInput v-if="need.has('birth_date')" v-model="f.birth_date" type="date" :label="t('nv.ref.birth')" :max="todayIso()" />
          <UiField v-if="need.has('gender')" :label="t('nv.ref.gender')"><UiSelect v-model="f.gender" :options="genderOptions" :label="t('nv.ref.gender')" block /></UiField>
          <UiInput v-if="need.has('study_start')" v-model="f.study_start" type="date" :label="t('nv.ref.start')" :max="todayIso()"
                   :hint="chk.study_start_hint && chk.card.source === 'import' ? t('nv.ref.startHint', { d: dmy(chk.study_start_hint, loc) }) : undefined" />
          <UiField v-if="need.has('level')" :label="t('nv.ref.level')"><UiSelect v-model="f.level_id" :options="levelOptions" :label="t('nv.ref.level')" block /></UiField>
        </div>
      </div>
      <section v-if="d" class="rf-paper" :aria-label="t('nv.ref.preview')">
        <p class="c"><b>{{ d.ip_name || '—' }}</b><br />Школа английского языка One English<br />г. Шымкент<template v-if="d.address">, {{ d.address }}</template><template v-if="d.phone">, тел. {{ d.phone }}</template></p>
        <h3 class="c">СПРАВКА</h3>
        <p>Дана {{ d.full_name }}<template v-if="f.with_birth && (f.birth_date || d.birth)">, дата рождения {{ f.birth_date ? dmy(f.birth_date, loc) : d.birth }},</template> в том, что {{ who }} действительно обучается английскому языку в школе One English, филиал «{{ d.branch }}», с {{ f.study_start ? dmy(f.study_start, loc) : d.start ?? '…' }} по настоящее время.</p>
        <p v-if="d.level || f.level_id">Уровень: {{ f.level_id ? refs.level(f.level_id)?.name : d.level }}</p>
        <p v-if="d.groups">Группа: {{ d.groups }}</p>
        <p v-if="d.schedule">Дни и время занятий: {{ d.schedule }}</p>
        <p>Форма обучения: {{ d.form }}</p>
        <p>Справка дана для предъявления {{ f.purpose || t('nv.ref.purposeDef') }}.</p>
        <p>Руководитель ____________ {{ d.director }}</p>
      </section>
      <p v-if="err" class="form-err" role="alert">{{ err }}</p>
      <div class="rf-list">
        <b>{{ t('nv.ref.issued') }}</b>
        <p v-if="!list.length" class="muted">{{ t('nv.ref.none') }}</p>
        <div v-for="r in list" :key="r.id" class="list-row">
          <div class="grow"><b>{{ r.number ?? '—' }}</b><span>{{ r.purpose }} · {{ dmy(r.created_at, loc) }} · {{ t(`nv.ref.by.${r.created_kind}`) }}<template v-if="r.void_reason"> · {{ r.void_reason }}</template></span></div>
          <UiChip small :tone="r.status === 'ready' ? 'ok' : r.status === 'void' ? undefined : 'warn'">{{ t(`nv.ref.st.${r.status}`) }}</UiChip>
          <UiButton v-if="r.number && r.status !== 'void'" size="sm" variant="ghost" icon="dl" @click="refsApi.pdf(r.id)">{{ t('nv.ref.pdf') }}</UiButton>
          <UiButton v-if="r.has_scan" size="sm" variant="ghost" icon="file" @click="refsApi.scan(r.id)">{{ t('nv.ref.scan') }}</UiButton>
          <UiButton v-if="canVoid && r.status !== 'void'" size="sm" variant="ghost" icon="x" :aria-label="t('nv.ref.void')" :title="t('nv.ref.void')" @click="voiding = r" />
        </div>
      </div>
    </div>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.close') }}</UiButton>
      <UiButton variant="primary" icon="file" :loading="busy" :disabled="!ready" data-testid="ref-make" @click="make">{{ t('nv.ref.make') }}</UiButton>
    </template>
    <UiPrompt :open="!!voiding" :title="t('nv.ref.void')" :label="t('nv.ref.voidReason')" :confirm-label="t('nv.ref.void')" reason required danger
              @update:open="(v: boolean) => !v && (voiding = null)" @confirm="doVoid" />
  </UiModal>
</template>

<style scoped>
.rf-warn { margin: 0; padding: 8px 12px; border-radius: 10px; background: var(--warn-bg); color: var(--warn) }
.rf-need { display: grid; gap: 8px; padding: 12px; border-radius: 12px; background: var(--red-100) }
.rf-groups { display: grid; gap: 4px }
.rf-paper { border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px; background: var(--surface); font-family: 'Times New Roman', Georgia, serif; font-size: 14px; line-height: 1.45 }
.rf-paper p { margin: 0 0 6px }
.rf-paper .c { text-align: center }
.rf-paper h3 { margin: 10px 0 }
.rf-list { display: grid; gap: 4px }
</style>
