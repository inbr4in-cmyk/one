<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCheck, UiField, UiInput, UiModal, UiSelect } from '@/components/ui'
import { hiringApi, type Candidate, type HireMeta, type Vacancy } from '@/api/hiring'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

/** A new candidate by hand (ТЗ 5): the phone and e-mail are checked against candidates, staff and students first. */
const props = defineProps<{ meta: HireMeta; vacancies: Vacancy[] }>()
const emit = defineEmits<{ close: []; created: [id: number] }>()
const { t } = useI18n()
const refs = useRefsStore()
const toast = useToastStore()
const open = ref(true)
const busy = ref(false)
const dups = ref<Candidate['duplicates']>([])
const b = reactive({ full_name: '', phone: '', email: '', vacancy_id: 0, branch_id: 0, source: 'hh', referrer_id: 0, salary_expect: '', consent: false })
const vacOptions = computed(() => [{ value: 0, label: '—' }, ...props.vacancies.filter((v) => v.status !== 'closed').map((v) => ({ value: v.id, label: v.title }))])
const branchOptions = computed(() => [{ value: 0, label: '—' }, ...refs.branches.map((x) => ({ value: x.id, label: x.name }))])
const srcOptions = computed(() => props.meta.sources.filter((s) => s !== 'self').map((s) => ({ value: s, label: t(`hr.src.${s}`) })))
const staffOptions = computed(() => [{ value: 0, label: '—' }, ...refs.staff.map((s) => ({ value: s.id, label: s.full_name }))])

async function check() {
  if (!b.phone.trim() && !b.email.trim()) return
  dups.value = await hiringApi.check(b.phone, b.email).catch(() => [])
}
async function save() {
  busy.value = true
  try {
    const c = await hiringApi.create({
      full_name: b.full_name.trim(), phone: b.phone || null, email: b.email || null, vacancy_id: b.vacancy_id || null, branch_id: b.branch_id || null,
      source: b.source, referrer_id: b.source === 'referral' ? b.referrer_id || null : null, consent: b.consent,
      salary_expect: props.meta.rights.pii ? b.salary_expect || null : undefined, force: dups.value.length > 0,
    })
    emit('created', c.id)
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
    await check()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="t('hr.addTitle')" @update:open="(v) => !v && emit('close')">
    <form class="stack" @submit.prevent="save">
      <UiInput v-model="b.full_name" :label="t('hr.f.name')" :maxlength="255" required />
      <div class="grid2">
        <UiInput v-model="b.phone" :label="t('hr.f.phone')" type="tel" :maxlength="32" @blur="check" />
        <UiInput v-model="b.email" :label="t('hr.f.email')" type="email" :maxlength="255" @blur="check" />
      </div>
      <div v-if="dups.length" class="warnbox">
        <b>{{ t('hr.dup') }}</b>
        <span v-for="d in dups" :key="`${d.kind}${d.id}`">{{ t(`hr.dupKind.${d.kind}`) }}: {{ d.name }}</span>
      </div>
      <div class="grid2">
        <UiField :label="t('hr.f.vacancy')"><UiSelect v-model="b.vacancy_id" :options="vacOptions" :label="t('hr.f.vacancy')" block /></UiField>
        <UiField :label="t('hr.f.branch')"><UiSelect v-model="b.branch_id" :options="branchOptions" :label="t('hr.f.branch')" block /></UiField>
        <UiField :label="t('hr.f.source')"><UiSelect v-model="b.source" :options="srcOptions" :label="t('hr.f.source')" block /></UiField>
        <UiField v-if="b.source === 'referral'" :label="t('hr.f.referrer')"><UiSelect v-model="b.referrer_id" :options="staffOptions" :label="t('hr.f.referrer')" block /></UiField>
        <UiInput v-if="meta.rights.pii" v-model="b.salary_expect" :label="t('hr.f.salary')" :maxlength="255" />
      </div>
      <UiCheck v-model="b.consent" :label="t('hr.f.consent')" />
      <UiButton type="submit" variant="primary" :loading="busy" :disabled="b.full_name.trim().length < 2">{{ dups.length ? t('hr.saveAnyway') : t('hr.card.save') }}</UiButton>
    </form>
  </UiModal>
</template>

<style scoped>
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px }
.warnbox { display: grid; gap: 2px; padding: 10px 12px; border-radius: 10px; background: #fff6e5; font-size: 13px }
</style>
