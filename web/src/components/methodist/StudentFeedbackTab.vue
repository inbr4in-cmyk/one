<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiEmptyState, UiInput, UiSegmented, UiSkeleton, UiTextarea } from '@/components/ui'
import { methodistApi, type ParentFeedback } from '@/api/methodist'
import { useToastStore } from '@/stores/toast'
import { dmy, isoDate, schoolNow } from '@/utils/dates'
import type { Locale } from '@/i18n'
import { apiErr } from '@/utils/err'

/** «Обратная связь родителю» (owner's ТЗ, 15.12.2026): the teacher writes it once a month; the history stays here. */
const props = defineProps<{ studentId: number }>()
const { t, locale } = useI18n()
const loc = locale as unknown as { value: Locale }
const toast = useToastStore()
const items = ref<ParentFeedback[] | null>(null)
const canAdd = ref(false)
const f = reactive({ given_on: isoDate(schoolNow()), method: 'call' as 'call' | 'whatsapp' | 'meeting', text: '' })
const busy = ref(false)
const methods = [{ value: 'call' as const, label: t('nv.md.fb.m.call') }, { value: 'whatsapp' as const, label: t('nv.md.fb.m.whatsapp') },
  { value: 'meeting' as const, label: t('nv.md.fb.m.meeting') }]

async function load() {
  const r = await methodistApi.feedback(props.studentId).catch(() => ({ items: [], can_add: false }))
  items.value = r.items
  canAdd.value = r.can_add
}
async function save() {
  busy.value = true
  try {
    await methodistApi.addFeedback(props.studentId, { ...f, text: f.text.trim() })
    f.text = ''
    toast.show(t('nv.md.fb.saved'), 'ok')
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
onMounted(load)
</script>

<template>
  <div class="fbt" data-testid="student-feedback">
    <UiCard v-if="canAdd" :title="t('nv.md.fb.add')">
      <div class="fbt-f">
        <UiInput v-model="f.given_on" type="date" :label="t('nv.md.fb.date')" :max="isoDate(schoolNow())" />
        <div class="fbt-m"><span>{{ t('nv.md.fb.method') }}</span><UiSegmented v-model="f.method" :options="methods" size="sm" /></div>
      </div>
      <UiTextarea v-model="f.text" :label="t('nv.md.fb.text')" :maxlength="2000" />
      <div class="fbt-e"><UiButton variant="primary" :loading="busy" :disabled="f.text.trim().length < 3" @click="save">{{ t('common.save') }}</UiButton></div>
    </UiCard>
    <UiCard v-if="!items"><UiSkeleton :lines="3" /></UiCard>
    <UiCard v-else-if="!items.length"><UiEmptyState icon="chat" :title="t('nv.md.fb.none')" /></UiCard>
    <UiCard v-else flush>
      <div v-for="x in items" :key="x.id" class="fbt-r">
        <div class="fbt-h"><b>{{ dmy(x.given_on, loc.value) }}</b><span>{{ x.method_title }}</span><span class="fbt-w">{{ x.teacher }}</span></div>
        <p>{{ x.text }}</p>
      </div>
    </UiCard>
  </div>
</template>

<style scoped>
.fbt { display: grid; gap: 12px; max-width: 760px }
.fbt-f { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin-bottom: 10px }
.fbt-m { display: grid; gap: 4px; font-size: 13px }
.fbt-e { display: flex; justify-content: flex-end; margin-top: 8px }
.fbt-r { padding: 12px 16px; border-bottom: 1px solid var(--line) }
.fbt-r:last-child { border-bottom: 0 }
.fbt-h { display: flex; gap: 10px; font-size: 13px; color: var(--muted); align-items: baseline }
.fbt-h b { color: var(--ink, inherit) }
.fbt-w { margin-left: auto }
.fbt-r p { margin: 4px 0 0; white-space: pre-wrap }
</style>
