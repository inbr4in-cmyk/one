<script setup lang="ts">
// A Kaspi payment opened from the app (owner, 15.12.2026): the branch admin finds the money in Kaspi and takes it with the usual
// payment form (amount and payer preset), which closes the task; or says it was not found, and the parent is told why.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiTextarea } from '@/components/ui'
import PaymentModal from '@/components/students/PaymentModal.vue'
import { kaspiPayApi, type Task } from '@/api/tasks'
import { studentsApi, type Student } from '@/api/students'
import type { Payment } from '@/api/payments'
import { useToastStore } from '@/stores/toast'
import { dmy, hm, money } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const props = defineProps<{ task: Task }>()
const emit = defineEmits<{ changed: [Task] }>()
const { t, locale } = useI18n()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const k = computed(() => props.task.kaspi!)
const open = computed(() => !['done', 'cancelled'].includes(props.task.status))
const tone = computed(() => (k.value.decision === 'accepted' ? 'ok' : k.value.decision === 'not_found' || k.value.state === 'not_paid' ? 'red' : k.value.state === 'paid' ? 'warn' : 'info'))
const chip = computed(() => (k.value.decision === 'accepted' ? t('nv.ksp.accepted') : k.value.decision === 'not_found' ? t('nv.ksp.notFound') : t(`nv.ksp.st.${k.value.state}`)))
const who = computed(() => [k.value.payer, k.value.payer_kind === 'student' ? t('nv.ksp.studentKind') : k.value.payer_kind ? t('nv.ksp.parent') : null].filter(Boolean).join(', '))
const at = (iso: string | null | undefined) => (iso ? `${dmy(iso, loc.value)} ${hm(iso, loc.value)}` : '')

const student = ref<Student | null>(null)
const payOpen = ref(false)
const noOpen = ref(false)
const text = ref('')
const busy = ref(false)
const error = ref<string | null>(null)

async function accept() {
  error.value = null
  if (!k.value.student_id) return
  busy.value = true
  try {
    student.value = await studentsApi.get(k.value.student_id)
    payOpen.value = true
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}

async function send(body: { accepted: boolean; payment_id?: number; text?: string }) {
  busy.value = true
  try {
    const x = await kaspiPayApi.result(props.task.id, body)
    toast.ok(t('common.saved'))
    emit('changed', x)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}

const paid = (p: Payment) => send({ accepted: true, payment_id: p.id })

function notFound() {
  error.value = text.value.trim().length < 5 ? t('nv.ksp.needText') : null
  if (!error.value) void send({ accepted: false, text: text.value.trim() })
}
</script>

<template>
  <UiCard :title="t('nv.ksp.card')" data-testid="kaspi-card">
    <template #actions><UiChip :tone="tone">{{ chip }}</UiChip></template>
    <dl class="dl">
      <dt>{{ t('nv.ksp.payer') }}</dt><dd>{{ who }}</dd>
      <template v-if="k.payer_phone"><dt>{{ t('nv.ksp.phone') }}</dt><dd><a :href="`tel:${k.payer_phone}`">{{ k.payer_phone }}</a></dd></template>
      <dt>{{ t('nv.ksp.student') }}</dt><dd><RouterLink v-if="k.student_id" :to="`/students/${k.student_id}`">{{ k.student }}</RouterLink></dd>
      <dt>{{ t('nv.ksp.amount') }}</dt><dd class="num"><b>{{ money(k.amount, loc) }}</b></dd>
      <dt>{{ t('nv.ksp.opened') }}</dt><dd>{{ at(k.opened_at) }}</dd>
      <template v-if="k.answered_at"><dt>{{ t('nv.ksp.answered') }}</dt><dd>{{ at(k.answered_at) }} · {{ t(`nv.ksp.st.${k.state}`) }}</dd></template>
      <template v-if="k.admin_text"><dt>{{ t('nv.ksp.notFound') }}</dt><dd>{{ k.admin_text }}</dd></template>
      <template v-if="k.payment_id && k.student_id"><dt>{{ t('nv.ksp.accepted') }}</dt><dd><RouterLink :to="`/students/${k.student_id}`">#{{ k.payment_id }}</RouterLink></dd></template>
    </dl>
    <div v-if="open" class="stack">
      <p class="muted m0">{{ t('nv.ksp.hint') }}</p>
      <template v-if="noOpen">
        <UiTextarea v-model="text" :label="t('nv.ksp.why')" :rows="2" :maxlength="1000" />
      </template>
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
      <div style="display: flex; gap: 10px; flex-wrap: wrap">
        <template v-if="!noOpen">
          <UiButton variant="primary" :loading="busy" data-testid="kaspi-accept" @click="accept">{{ t('nv.ksp.accept') }}</UiButton>
          <UiButton :disabled="busy" data-testid="kaspi-not-found" @click="noOpen = true">{{ t('nv.ksp.notFound') }}</UiButton>
        </template>
        <template v-else>
          <UiButton variant="primary" :loading="busy" data-testid="kaspi-not-found-send" @click="notFound">{{ t('nv.ksp.send') }}</UiButton>
          <UiButton :disabled="busy" @click="(noOpen = false), (error = null)">{{ t('common.cancel') }}</UiButton>
        </template>
      </div>
    </div>
    <PaymentModal v-if="student" v-model:open="payOpen" :student="student" :amount="k.amount" :note="t('nv.ksp.note', { who })" @paid="paid" />
  </UiCard>
</template>
