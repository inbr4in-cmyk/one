<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiInput, UiModal, UiSegmented, UiTextarea } from '@/components/ui'
import { academicsApi, type LessonPay } from '@/api/academics'
import { useToastStore } from '@/stores/toast'
import { dmy, hm, money } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

/** Teacher's pay of a held lesson: administrators correct it by hand, always with a reason (owner, 30.11.2026). */
const props = defineProps<{ lessonId: number; pay: LessonPay }>()
const emit = defineEmits<{ changed: [LessonPay] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const open = ref(false)
const mode = ref<'none' | 'sum' | 'auto'>('none')
const sum = ref('')
const reason = ref('')
const err = ref<string | null>(null)
const busy = ref(false)
const modes = computed(() => [
  { value: 'none' as const, label: t('nv.lpay.none') },
  { value: 'sum' as const, label: t('nv.lpay.sum') },
  ...(props.pay.fixed ? [{ value: 'auto' as const, label: t('nv.lpay.auto') }] : []),
])
function show() {
  mode.value = 'none'
  sum.value = String(props.pay.amount)
  reason.value = ''
  err.value = null
  open.value = true
}
async function save() {
  const amount = mode.value === 'none' ? 0 : mode.value === 'auto' ? null : Math.round(Number(sum.value))
  err.value = reason.value.trim().length < 3 ? t('nv.lpay.needReason') : amount !== null && !(amount >= 0) ? t('settingsPage.numInvalid') : null
  if (err.value) return
  busy.value = true
  try {
    emit('changed', await academicsApi.fixPay(props.lessonId, { amount, reason: reason.value.trim() }))
    open.value = false
    toast.ok(t('nv.lpay.saved'))
  } catch (e) {
    err.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="card lp" data-testid="lesson-pay">
    <div class="lp-head">
      <div class="grow"><span class="muted">{{ t('nv.lpay.title') }} · {{ pay.teacher }}</span><b class="num">{{ money(pay.amount, loc) }}</b><small v-if="pay.fixed" class="lp-fixed">{{ t('nv.lpay.fixed') }}</small></div>
      <UiButton v-if="!pay.locked" size="sm" icon="edit" data-testid="lesson-pay-fix" @click="show">{{ t('nv.lpay.fix') }}</UiButton>
      <span v-else class="muted">{{ t('nv.lpay.locked') }}</span>
    </div>
    <div v-if="pay.history.length" class="lp-hist">
      <div v-for="(h, i) in pay.history" :key="i" class="lp-row">
        <span class="num muted">{{ dmy(h.at, loc) }} {{ hm(h.at, loc) }}</span>
        <span>{{ h.by ?? '—' }}</span>
        <b v-if="h.kind === 'pay'" class="num">{{ money(h.before ?? 0, loc) }} → {{ money(h.after ?? 0, loc) }}</b>
        <b v-else>{{ t('nv.lpay.marks') }}</b>
        <span class="grow">{{ h.reason }}</span>
      </div>
    </div>
    <UiModal v-model:open="open" :title="t('nv.lpay.fixTitle')">
      <form id="lp-form" class="stack" @submit.prevent="save">
        <UiSegmented v-model="mode" :options="modes" :label="t('nv.lpay.fixTitle')" />
        <UiInput v-if="mode === 'sum'" v-model="sum" type="number" :min="0" inputmode="numeric" :label="t('nv.lpay.sumLabel')" />
        <UiTextarea v-model="reason" :label="t('attendance.reason')" :rows="2" :maxlength="255" />
        <p v-if="err" class="form-err" role="alert">{{ err }}</p>
      </form>
      <template #footer="{ close }">
        <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
        <UiButton variant="primary" type="submit" form="lp-form" :loading="busy">{{ t('common.save') }}</UiButton>
      </template>
    </UiModal>
  </div>
</template>

<style scoped>
.lp { margin-top: 14px; padding: 14px 18px }
.lp-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap }
.lp-head .grow { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap }
.lp-head b { font-size: 18px }
.lp-fixed { color: var(--red-ink); font-weight: 600 }
.lp-hist { margin-top: 10px; border-top: 1px solid var(--line); padding-top: 8px; display: grid; gap: 6px; font-size: 13px }
.lp-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: baseline }
</style>
