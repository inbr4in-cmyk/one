<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCheck, UiChip, UiField, UiInput, UiModal, UiSelect, UiSkeleton } from '@/components/ui'
import { contractsApi, type ContractCard } from '@/api/contracts'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy, todayIso } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Student card → «Договор» (owner 17.12.2026): number, date, what is missing, the customer's data, PDF, signed scan. */
const props = defineProps<{ studentId: number }>()
const open = defineModel<boolean>('open', { required: true })
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const card = ref<ContractCard | null>(null)
const busy = ref(false)
const err = ref<string | null>(null)
const file = ref<HTMLInputElement | null>(null)
const f = reactive({ self_customer: false, name: '', phone: '', relation: '', iin: '', document: '', address: '', book_kind: '', photo: '', contract_date: '' })

function fill(c: ContractCard) {
  card.value = c
  const x = c.contract
  if (!x) return
  Object.assign(f, {
    self_customer: !!x.customer?.self, name: x.customer?.name ?? '', phone: x.customer?.phone ?? '', relation: x.customer?.relation ?? '',
    iin: '', document: x.customer?.document ?? '', address: x.customer?.address ?? '', book_kind: x.book_kind ?? '',
    photo: x.photo_ok === true ? 'yes' : x.photo_ok === false ? 'no' : '', contract_date: x.contract_date ?? '',
  })
}
watch(open, async (v) => {
  if (!v) return
  card.value = null
  err.value = null
  try {
    fill(await contractsApi.ofStudent(props.studentId))
  } catch (e) {
    err.value = apiErr(e)
  }
}, { immediate: true })

const c = computed(() => card.value?.contract ?? null)
const need = computed(() => new Set((c.value?.missing ?? []).map((m) => m.key)))
const bookOptions = computed(() => [{ value: '', label: '—' }, ...(['paid', 'free', 'none'] as const).map((k) => ({ value: k, label: t(`nv.ct.book.${k}`) }))])
const photoOptions = computed(() => [{ value: '', label: '—' }, { value: 'yes', label: t('nv.ct.photoYes') }, { value: 'no', label: t('nv.ct.photoNo') }])
const tone = (s: string): 'ok' | 'info' | 'warn' | undefined => (s === 'signed' ? 'ok' : s === 'ready' ? 'info' : s === 'terminated' ? undefined : 'warn')

async function save() {
  busy.value = true
  err.value = null
  try {
    fill(await contractsApi.save(props.studentId, {
      self_customer: f.self_customer, name: f.name.trim() || null, phone: f.phone.trim() || null, relation: f.relation.trim() || null,
      ...(f.iin.trim() ? { iin: f.iin.trim() } : {}), document: f.document.trim() || null, address: f.address.trim() || null,
      book_kind: f.book_kind, photo_ok: f.photo === 'yes' ? true : f.photo === 'no' ? false : null,
      ...(f.contract_date && f.contract_date !== c.value?.contract_date ? { contract_date: f.contract_date } : {}),
    }))
    toast.ok(t('common.saved'))
  } catch (e) {
    err.value = apiErr(e)
  } finally {
    busy.value = false
  }
}
async function upload(e: Event) {
  const x = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (!x || !c.value) return
  busy.value = true
  try {
    await contractsApi.upload(c.value.id, x)
    fill(await contractsApi.ofStudent(props.studentId))
    toast.ok(t('nv.ct.signedOk'))
  } catch (er) {
    err.value = apiErr(er)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="c ? t('nv.ct.title', { n: c.number }) : t('nv.ct.titleNone')" wide>
    <UiSkeleton v-if="!card && !err" :lines="6" />
    <p v-else-if="card && !c" class="muted">{{ card.reason }}</p>
    <div v-else-if="c" class="stack ct">
      <div class="ct-head">
        <UiChip :tone="tone(c.status)">{{ t(`nv.ct.st.${c.status}`) }}</UiChip>
        <span>{{ t('nv.ct.date') }}: <b>{{ c.contract_date ? dmy(c.contract_date, loc) : '—' }}</b></span>
        <span v-if="c.signed_at" class="muted">{{ t('nv.ct.signedAt', { d: dmy(c.signed_at, loc) }) }}</span>
      </div>
      <div v-if="c.missing.length" class="ct-need">
        <b>{{ t('nv.ct.need') }}</b>
        <span>{{ c.missing.map((m) => m.text).join(', ') }}</span>
      </div>
      <dl v-if="card?.preview" class="ct-pre">
        <template v-for="k in ['level_name', 'format_name', 'group_schedule', 'package_name', 'total_amount', 'book_text', 'first_lesson_date', 'end_date']" :key="k">
          <dt>{{ t(`nv.ct.f.${k}`) }}</dt><dd>{{ card.preview[k] || '—' }}<template v-if="k === 'total_amount' && card.preview[k]"> ₸</template></dd>
        </template>
      </dl>
      <form v-if="card?.can_edit" class="stack" @submit.prevent="save">
        <b>{{ t('nv.ct.customer') }}</b>
        <UiCheck v-model="f.self_customer" :label="t('nv.ct.self')" />
        <div class="form-2">
          <UiInput v-model="f.name" :label="t('nv.ct.name')" :maxlength="200" :error="need.has('customer_name') ? t('nv.ct.req') : undefined" />
          <UiInput v-model="f.phone" :label="t('nv.ct.phone')" :maxlength="32" :error="need.has('customer_phone') ? t('nv.ct.req') : undefined" />
          <UiInput v-model="f.relation" :label="t('nv.ct.relation')" :maxlength="60" :error="need.has('customer_relation') ? t('nv.ct.req') : undefined" placeholder="Мать, Отец, Опекун" />
          <UiInput v-model="f.iin" :label="c.customer?.has_iin ? t('nv.ct.iinSaved', { t: c.customer?.iin_tail }) : t('nv.ct.iin')" :maxlength="12" inputmode="numeric" autocomplete="off" :error="need.has('customer_iin') ? t('nv.ct.req') : undefined" />
          <UiInput v-model="f.document" :label="t('nv.ct.document')" :maxlength="255" :error="need.has('customer_document') ? t('nv.ct.req') : undefined" />
          <UiInput v-model="f.address" :label="t('nv.ct.address')" :maxlength="255" :error="need.has('customer_address') ? t('nv.ct.req') : undefined" />
          <UiField :label="t('nv.ct.bookKind')"><UiSelect v-model="f.book_kind" :options="bookOptions" :label="t('nv.ct.bookKind')" block /></UiField>
          <UiField :label="t('nv.ct.photo')"><UiSelect v-model="f.photo" :options="photoOptions" :label="t('nv.ct.photo')" block /></UiField>
          <UiInput v-model="f.contract_date" type="date" :label="t('nv.ct.date')" :max="todayIso()" />
        </div>
        <div><UiButton type="submit" variant="navy" :loading="busy">{{ t('common.save') }}</UiButton></div>
      </form>
      <p v-if="err" class="form-err" role="alert">{{ err }}</p>
    </div>
    <p v-else-if="err" class="form-err" role="alert">{{ err }}</p>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.close') }}</UiButton>
      <UiButton v-if="c?.has_scan" icon="file" @click="contractsApi.scan(c.id)">{{ t('nv.ct.scan') }}</UiButton>
      <UiButton v-if="c && card?.can_edit" icon="attach" :loading="busy" @click="file?.click()">{{ t('nv.ct.upload') }}</UiButton>
      <UiButton v-if="c" variant="primary" icon="dl" data-testid="ct-pdf" @click="contractsApi.pdf(c.id)">{{ t('nv.ct.pdf') }}</UiButton>
    </template>
    <input ref="file" type="file" accept="application/pdf,image/jpeg,image/png" hidden @change="upload" />
  </UiModal>
</template>

<style scoped>
.ct-head { display: flex; gap: 14px; align-items: center; flex-wrap: wrap }
.ct-need { display: grid; gap: 4px; padding: 12px; border-radius: 12px; background: var(--red-100) }
.ct-pre { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 0; font-size: 14px }
.ct-pre dt { color: var(--muted) }
.ct-pre dd { margin: 0 }
</style>
