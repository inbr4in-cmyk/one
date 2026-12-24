<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCheck, UiField, UiInput, UiModal, UiSelect, UiTextarea } from '@/components/ui'
import { hiringApi, type HireMeta, type Vacancy, type VacancyIn } from '@/api/hiring'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

/** A vacancy (ТЗ 3): role, branches, pay, texts, who runs it, interviewers, the score sheet, the internship. */
const props = defineProps<{ meta: HireMeta; vacancy: Vacancy | null }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const { t } = useI18n()
const refs = useRefsStore()
const toast = useToastStore()
const open = ref(true)
const busy = ref(false)
const v = props.vacancy
const b = reactive<VacancyIn>({
  title: v?.title ?? '', role_id: v?.role_id ?? null, branch_ids: [...(v?.branch_ids ?? [])], headcount: v?.headcount ?? 1, need_by: v?.need_by ?? null,
  employment: v?.employment ?? null, schedule: v?.schedule ?? null, pay_scheme: v?.pay_scheme ?? 'rates', salary: v?.salary ?? 0,
  salary_text: v?.salary_text ?? null, requirements: v?.requirements ?? null, duties: v?.duties ?? null, conditions: v?.conditions ?? null,
  ad_ru: v?.ad_ru ?? null, ad_kk: v?.ad_kk ?? null, owner_id: v?.owner_id ?? null, interviewer_ids: [...(v?.interviewer_ids ?? [])],
  form_code: v?.form_code ?? null, course_ids: v?.course_ids ?? [], mentor_id: v?.mentor_id ?? null, intern_days: v?.intern_days ?? 5,
  hh_publish: v?.hh_publish ?? false, hh_url: v?.hh_url ?? null, status: v?.status ?? 'open',
})
const roleOptions = computed(() => [{ value: 0, label: '—' }, ...props.meta.roles.filter((r) => r.code !== 'owner').map((r) => ({ value: r.id, label: r.name }))])
const staffOptions = computed(() => [{ value: 0, label: '—' }, ...refs.staff.map((s) => ({ value: s.id, label: s.full_name }))])
const formOptions = computed(() => [{ value: '', label: '—' }, ...Object.entries(props.meta.forms).map(([k, f]) => ({ value: k, label: f.name }))])
const statusOptions = (['draft', 'open', 'paused', 'closed'] as const).map((s) => ({ value: s, label: t(`hr.vac.st.${s}`) }))
const payOptions = (['rates', 'salary', 'both'] as const).map((s) => ({ value: s, label: t(`hr.dec.payS.${s}`) }))
const role = computed({ get: () => b.role_id ?? 0, set: (x: number) => (b.role_id = x || null) })
const owner = computed({ get: () => b.owner_id ?? 0, set: (x: number) => (b.owner_id = x || null) })
const mentor = computed({ get: () => b.mentor_id ?? 0, set: (x: number) => (b.mentor_id = x || null) })
const form = computed({ get: () => b.form_code ?? '', set: (x: string) => (b.form_code = x || null) })
const addIv = ref(0)
function toggleBranch(id: number) {
  b.branch_ids = b.branch_ids.includes(id) ? b.branch_ids.filter((x) => x !== id) : [...b.branch_ids, id]
}
function pushIv() {
  if (addIv.value && !b.interviewer_ids.includes(addIv.value)) b.interviewer_ids.push(addIv.value)
  addIv.value = 0
}
const nameOf = (id: number) => refs.staff.find((s) => s.id === id)?.full_name ?? `#${id}`

async function save() {
  busy.value = true
  try {
    if (v) await hiringApi.saveVacancy(v.id, b)
    else await hiringApi.createVacancy(b)
    emit('saved')
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="v ? v.title : t('hr.vac.add')" wide @update:open="(x) => !x && emit('close')">
    <form class="stack" @submit.prevent="save">
      <div class="grid2">
        <UiInput v-model="b.title" :label="t('hr.vac.title')" :maxlength="255" required />
        <UiField :label="t('hr.vac.role')"><UiSelect v-model="role" :options="roleOptions" :label="t('hr.vac.role')" block /></UiField>
        <UiField :label="t('hr.vac.status')"><UiSelect v-model="b.status" :options="statusOptions" :label="t('hr.vac.status')" block /></UiField>
        <UiInput :model-value="String(b.headcount)" @update:model-value="(x: string) => (b.headcount = Number(x) || 0)" type="number" :min="1" :label="t('hr.vac.headcount')" />
        <UiInput :model-value="b.need_by ?? ''" type="date" :label="t('hr.vac.needBy')" @update:model-value="(x: string) => (b.need_by = x || null)" />
        <UiField :label="t('hr.vac.owner')"><UiSelect v-model="owner" :options="staffOptions" :label="t('hr.vac.owner')" block /></UiField>
      </div>
      <div class="chips">
        <span>{{ t('hr.vac.branches') }}:</span>
        <UiCheck v-for="br in refs.branches" :key="br.id" :model-value="b.branch_ids.includes(br.id)" :label="br.name" @update:model-value="toggleBranch(br.id)" />
      </div>
      <div class="grid2">
        <UiInput :model-value="b.employment ?? ''" :label="t('hr.vac.employment')" :maxlength="255" @update:model-value="(x: string) => (b.employment = x || null)" />
        <UiInput :model-value="b.schedule ?? ''" :label="t('hr.vac.schedule')" :maxlength="255" @update:model-value="(x: string) => (b.schedule = x || null)" />
        <UiField :label="t('hr.dec.pay')"><UiSelect v-model="b.pay_scheme" :options="payOptions" :label="t('hr.dec.pay')" block /></UiField>
        <UiInput v-if="b.pay_scheme !== 'rates'" :model-value="String(b.salary)" @update:model-value="(x: string) => (b.salary = Number(x) || 0)" type="number" :min="0" :label="t('hr.dec.salary')" />
        <UiInput :model-value="b.salary_text ?? ''" :label="t('hr.vac.salaryText')" :maxlength="255" @update:model-value="(x: string) => (b.salary_text = x || null)" />
      </div>
      <UiTextarea :model-value="b.requirements ?? ''" :label="t('hr.vac.req')" :maxlength="5000" @update:model-value="(x: string) => (b.requirements = x || null)" />
      <UiTextarea :model-value="b.duties ?? ''" :label="t('hr.vac.duties')" :maxlength="5000" @update:model-value="(x: string) => (b.duties = x || null)" />
      <UiTextarea :model-value="b.conditions ?? ''" :label="t('hr.vac.cond')" :maxlength="5000" @update:model-value="(x: string) => (b.conditions = x || null)" />
      <div class="grid2">
        <UiTextarea :model-value="b.ad_ru ?? ''" :label="t('hr.vac.adRu')" :rows="4" :maxlength="5000" @update:model-value="(x: string) => (b.ad_ru = x || null)" />
        <UiTextarea :model-value="b.ad_kk ?? ''" :label="t('hr.vac.adKk')" :rows="4" :maxlength="5000" @update:model-value="(x: string) => (b.ad_kk = x || null)" />
      </div>
      <div class="grid2">
        <UiField :label="t('hr.vac.interviewers')">
          <div class="chips">
            <span v-for="id in b.interviewer_ids" :key="id" class="tag">{{ nameOf(id) }} <button type="button" @click="b.interviewer_ids = b.interviewer_ids.filter((x) => x !== id)">×</button></span>
            <UiSelect v-model="addIv" :options="staffOptions" :label="t('hr.vac.interviewers')" @update:model-value="pushIv" />
          </div>
        </UiField>
        <UiField :label="t('hr.vac.form')"><UiSelect v-model="form" :options="formOptions" :label="t('hr.vac.form')" block /></UiField>
        <UiField :label="t('hr.vac.mentor')"><UiSelect v-model="mentor" :options="staffOptions" :label="t('hr.vac.mentor')" block /></UiField>
        <UiInput :model-value="String(b.intern_days)" @update:model-value="(x: string) => (b.intern_days = Number(x) || 0)" type="number" :min="0" :label="t('hr.vac.internDays')" />
      </div>
      <UiCheck v-model="b.hh_publish" :label="t('hr.vac.hh')" />
      <UiInput v-if="b.hh_publish" :model-value="b.hh_url ?? ''" :label="t('hr.vac.hhUrl')" :maxlength="255" @update:model-value="(x: string) => (b.hh_url = x || null)" />
      <UiButton type="submit" variant="primary" :loading="busy" :disabled="b.title.trim().length < 2">{{ t('hr.card.save') }}</UiButton>
    </form>
  </UiModal>
</template>

<style scoped>
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px }
.chips { display: flex; gap: 8px; flex-wrap: wrap; align-items: center }
.tag { background: var(--surface-2, #f4f6fb); border-radius: 999px; padding: 3px 10px; font-size: 13px }
.tag button { border: 0; background: none; cursor: pointer; font: inherit }
</style>
