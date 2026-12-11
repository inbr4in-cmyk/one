<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiField, UiInput, UiModal, UiSelect, UiTextarea } from '@/components/ui'
import { vocabApi, type VocabTopic } from '@/api/vocab'
import { academicsApi, type Homework } from '@/api/academics'
import { useToastStore } from '@/stores/toast'
import { addDays, isoDate, schoolNow, toSchool, schoolIso } from '@/utils/dates'
import { apiErr } from '@/utils/err'

/** Create or edit a group's homework. Due date is optional; it is stored as the end of that day, local time. */
const props = defineProps<{ groupId: number; homework?: Homework | null; lessonId?: number | null; defaultTitle?: string }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [h: Homework] }>()
const { t } = useI18n()
const toast = useToastStore()

const title = ref('')
const body = ref('')
const due = ref('')
const time = ref('23:59')
const error = ref<string | null>(null)
const busy = ref(false)
/** word topics of the textbook's vocabulary: the pupils learn them and take a check once */
const topics = ref<VocabTopic[]>([])
const picked = ref<number[]>([])
const level = ref('')
const levels = computed(() => [...new Set(topics.value.map((x) => x.level))].map((l) => ({ value: l, label: l })))
const shownTopics = computed(() => topics.value.filter((x) => x.level === level.value))
const sameTopics = () => { const a = (props.homework?.vocab ?? []).map((x) => x.id).sort(); const b = [...picked.value].sort(); return a.length === b.length && a.every((x, i) => x === b[i]) }

const pad = (n: number) => String(n).padStart(2, '0')
watch(open, (v) => {
  if (!v) return
  const h = props.homework
  title.value = h?.title ?? props.defaultTitle ?? ''
  body.value = h?.body ?? ''
  if (h?.due_at) {
    const d = toSchool(h.due_at)
    due.value = isoDate(d)
    time.value = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  } else {
    due.value = h ? '' : isoDate(addDays(schoolNow(), 2))
    time.value = '23:59'
  }
  error.value = null
  picked.value = (h?.vocab ?? []).map((x) => x.id)
  vocabApi.topics().then((r) => {
    topics.value = r
    level.value = h?.vocab?.[0]?.level ?? (levels.value.some((l) => l.value === level.value) ? level.value : levels.value[0]?.value ?? '')
  }).catch(() => (topics.value = []))
})

async function save() {
  error.value = title.value.trim().length < 2 ? t('hw.titleRequired') : null
  if (error.value) return
  busy.value = true
  const payload = {
    title: title.value.trim(),
    body: body.value.trim() || null,
    due_at: due.value ? schoolIso(due.value, time.value || '23:59') : null,
  }
  try {
    const h = props.homework
      ? await academicsApi.editHomework(props.homework.id, payload)
      : await academicsApi.addHomework(props.groupId, { ...payload, lesson_id: props.lessonId ?? null })
    if (!sameTopics()) h.vocab = await vocabApi.attach(h.id, picked.value)
    else h.vocab = props.homework?.vocab ?? []
    toast.ok(props.homework ? t('hw.saved') : t('groups.hw.added'))
    emit('saved', h)
    open.value = false
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="homework ? t('hw.editTitle') : t('groups.hw.new')">
    <form id="hw-form" class="stack" @submit.prevent="save">
      <UiInput v-model="title" :label="t('groups.hw.name')" :placeholder="t('attendance.hwPh')" :maxlength="255" autofocus />
      <UiTextarea v-model="body" :label="t('groups.hw.body')" :rows="4" :maxlength="8000" />
      <div class="form-2">
        <UiField :label="t('groups.hw.dueLabel')"><input v-model="due" type="date" class="inp" :aria-label="t('groups.hw.dueLabel')" /></UiField>
        <UiField :label="t('hw.time')"><input v-model="time" type="time" class="inp" :disabled="!due" :aria-label="t('hw.time')" /></UiField>
      </div>
      <UiField v-if="topics.length" :label="t('nv.vc.pick')">
        <div class="stack" style="gap: 8px">
          <UiSelect v-model="level" :options="levels" :label="t('nv.vc.level')" />
          <div class="vc-pick" data-testid="vocab-pick">
            <label v-for="x in shownTopics" :key="x.id" class="vc-opt"><input v-model="picked" type="checkbox" :value="x.id" /><span class="grow">{{ x.num }}. {{ x.title }}</span><span class="muted">{{ t('nv.vc.words', { n: x.count }) }}</span></label>
          </div>
        </div>
      </UiField>
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton type="submit" form="hw-form" variant="navy" :loading="busy">{{ homework ? t('common.save') : t('hw.give') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.vc-pick { max-height: 190px; overflow-y: auto; border: 1px solid var(--line); border-radius: 12px; padding: 4px 10px }
.vc-opt { display: flex; align-items: center; gap: 8px; padding: 6px 0; font-size: 14px; cursor: pointer }
.vc-opt .grow { flex: 1; min-width: 0 }
.vc-opt .muted { font-size: 12.5px; white-space: nowrap }
</style>
