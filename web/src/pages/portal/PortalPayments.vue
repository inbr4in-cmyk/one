<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiEmptyState, UiIcon, UiInput, UiModal, UiSkeleton } from '@/components/ui'
import { portalApi, type PortalPayments } from '@/api/portal'
import { kaspiPayApi, type KaspiPay } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { usePortalStore } from '@/stores/portal'
import { dmy, money } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Balance and payment history. Stays open while access is blocked: this is how a parent sees what to pay. */
const { t, te, locale } = useI18n()
const portal = usePortalStore()
const loc = computed(() => locale.value as Locale)
const data = ref<PortalPayments | null>(null)

watch(() => portal.child?.id, async (id) => {
  data.value = null
  if (id) data.value = await portalApi.payments(id).catch(() => null)
}, { immediate: true })
const cat = (c: string) => (te(`fin.revCat.${c}`) ? t(`fin.revCat.${c}`) : c)
const method = (m: string) => (te(`payments.method.${m}`) ? t(`payments.method.${m}`) : m)
/** the branch's Kaspi Pay link, set in Справочники → Филиалы */
const payUrl = computed(() => portal.child?.branch.pay_url || null)

/* Kaspi does not tell the school who paid (owner, 15.12.2026): the amount is asked first and the branch gets a task with who
   paid for whom; back here the person answers «Вы оплатили?». */
const toast = useToastStore()
const debtSum = computed(() => (data.value?.lesson_price && data.value.debt_lessons > 0 ? data.value.lesson_price * data.value.debt_lessons : null))
const askOpen = ref(false)
const amount = ref('')
const busy = ref(false)
const error = ref<string | null>(null)
const pending = ref<KaspiPay | null>(null)

function startPay() {
  amount.value = debtSum.value ? String(debtSum.value) : ''
  error.value = null
  askOpen.value = true
}
async function goKaspi() {
  const id = portal.child?.id
  const sum = Math.floor(Number(amount.value) || 0)
  if (!id) return
  if (sum < 100) {
    error.value = t('portal.payMin')
    return
  }
  /* opened before the request so the browser does not block it as a popup */
  const w = window.open('', '_blank')
  busy.value = true
  try {
    const r = await kaspiPayApi.start(id, sum)
    pending.value = r.request
    askOpen.value = false
    if (w) w.location.href = r.pay_url
    else window.location.href = r.pay_url
  } catch (e) {
    w?.close()
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
async function loadPending() {
  const id = portal.child?.id
  pending.value = id && payUrl.value ? (await kaspiPayApi.pending(id).catch(() => null))?.pending ?? null : null
}
async function answer(paid: boolean) {
  if (!pending.value) return
  busy.value = true
  try {
    await kaspiPayApi.answer(pending.value.id, paid)
    pending.value = null
    toast.ok(paid ? t('portal.paidThanks') : t('portal.paidCancel'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
watch(() => [portal.child?.id, payUrl.value], loadPending, { immediate: true })
/* back from the Kaspi tab */
const onVisible = () => document.visibilityState === 'visible' && void loadPending()
onMounted(() => document.addEventListener('visibilitychange', onVisible))
onBeforeUnmount(() => document.removeEventListener('visibilitychange', onVisible))
</script>

<template>
  <div class="ph"><div><h1>{{ t('portal.nav.payments') }}</h1><p>{{ portal.child?.full_name }}</p></div></div>
  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="5" /></div>
  <template v-else>
    <div class="grid fin-k" style="grid-template-columns: repeat(2, minmax(0, 1fr))">
      <div class="card kpi"><div class="k">{{ t('portal.lessonsLeft') }}</div><div class="v num" :class="{ redc: data.lessons_left <= 0 }">{{ data.lessons_left }}</div><span v-if="data.lesson_price" class="muted" style="font-size: 12px">{{ t('portal.pricePer', { sum: money(data.lesson_price, loc) }) }}</span></div>
      <div class="card kpi"><div class="k">{{ t('portal.balance') }}</div><div class="v num">{{ money(data.money_balance, loc) }}</div><span v-if="data.debt_lessons" class="redc" style="font-size: 12px">{{ t('portal.debtLessons', { n: data.debt_lessons }) }}</span></div>
    </div>
    <div v-if="data.debt_lessons || data.blocked" class="alert red">
      <UiIcon name="debt" :size="18" class="ico" />
      <div class="grow">
        <b>{{ data.blocked ? t('portal.blockedTitle') : t('portal.debtTitle') }}</b>
        <span>{{ t('portal.payHow', { sum: data.lesson_price ? money(data.lesson_price * data.debt_lessons, loc) : '—' }) }}</span>
      </div>
    </div>
    <div v-if="pending" class="alert info" data-testid="kaspi-pending">
      <UiIcon name="wallet" :size="18" class="ico" />
      <div class="grow">
        <b>{{ t('portal.paidAsk', { sum: money(pending.amount, loc), name: portal.child?.full_name }) }}</b>
        <div style="display: flex; gap: 10px; margin-top: 10px; flex-wrap: wrap">
          <UiButton variant="primary" :loading="busy" data-testid="kaspi-paid-yes" @click="answer(true)">{{ t('portal.paidYes') }}</UiButton>
          <UiButton :disabled="busy" data-testid="kaspi-paid-no" @click="answer(false)">{{ t('portal.paidNo') }}</UiButton>
        </div>
      </div>
    </div>
    <div v-if="payUrl" class="card card-pad">
      <button type="button" class="btn primary full" data-testid="pay-kaspi" @click="startPay"><UiIcon name="wallet" :size="18" />{{ t('portal.payKaspi') }}</button>
      <p class="muted" style="font-size: 12.5px; margin: 8px 0 0">{{ t('portal.payKaspiHint') }}</p>
    </div>
    <UiModal v-model:open="askOpen" :title="t('portal.payKaspi')">
      <form id="kaspi-form" class="stack" @submit.prevent="goKaspi">
        <UiInput v-model="amount" type="number" inputmode="numeric" :min="100" :label="t('portal.payAmount')" autofocus data-testid="kaspi-amount" />
        <div class="alert">
          <UiIcon name="alert" :size="18" class="ico" />
          <div class="grow"><b>{{ t('portal.payWarnTitle') }}</b><span>{{ t('portal.payWarn', { name: portal.child?.full_name }) }}</span></div>
        </div>
        <p v-if="error" class="form-err m0" role="alert">{{ error }}</p>
      </form>
      <template #footer>
        <UiButton :disabled="busy" @click="askOpen = false">{{ t('common.cancel') }}</UiButton>
        <UiButton variant="primary" type="submit" form="kaspi-form" :loading="busy" data-testid="kaspi-go">{{ t('portal.payGo') }}</UiButton>
      </template>
    </UiModal>
    <UiCard :title="t('portal.history')">
      <UiEmptyState v-if="!data.items.length" icon="wallet" :title="t('portal.noPayments')" />
      <div v-for="p in data.items" :key="p.id" class="list-row">
        <div class="grow">
          <b class="num">{{ money(p.amount, loc) }}</b>
          <span>{{ dmy(p.paid_at, loc) }} · {{ cat(p.category) }} · {{ method(p.method) }}<template v-if="p.lessons"> · {{ t('students.nLessons', { n: p.lessons }) }}</template></span>
          <span v-if="p.note" style="display: block">{{ p.note }}</span>
        </div>
        <span v-if="p.refunded" class="redc num" style="font-size: 12.5px">{{ t('payments.refunded', { sum: money(p.refunded, loc) }) }}</span>
      </div>
    </UiCard>
  </template>
</template>
