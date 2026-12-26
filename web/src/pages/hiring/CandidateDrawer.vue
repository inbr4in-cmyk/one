<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCheck, UiChip, UiField, UiInput, UiModal, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import { ApiError } from '@/api/http'
import { hiringApi, type Answer, type Candidate, type ContractList, type HireInterview, type HireMeta, type PayScheme, type Vacancy } from '@/api/hiring'
import TermsFields from './TermsFields.vue'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy, hm, todayIso, wallToIso } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** The candidate's card (ТЗ 5–10): data, files, interviews with score sheets, decision, internship, «Принять». */
const props = defineProps<{ id: number; meta: HireMeta; vacancies: Vacancy[] }>()
const emit = defineEmits<{ close: []; changed: [] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const auth = useAuthStore()
const toast = useToastStore()
const open = ref(true)
const c = ref<Candidate | null>(null)
const busy = ref(false)
const panel = ref<'' | 'edit' | 'iv' | 'reject' | 'offer' | 'intern' | 'hire' | 'terms' | 'msg'>('')
const r = computed(() => props.meta.rights)
const stage = computed(() => props.meta.stages.find((s) => s.id === c.value?.stage_id))
const fileInput = ref<HTMLInputElement | null>(null)

async function load() {
  c.value = await hiringApi.get(props.id)
}
watch(() => props.id, load, { immediate: true })
watch(open, (v) => !v && emit('close'))

async function run<T>(fn: () => Promise<T>, after?: (x: T) => void) {
  busy.value = true
  try {
    const x = await fn()
    if (x && typeof x === 'object' && 'stage_id' in (x as object)) c.value = x as unknown as Candidate
    after?.(x)
    emit('changed')
    return true
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
    return false
  } finally {
    busy.value = false
  }
}
const staffOptions = computed(() => refs.staff.map((s) => ({ value: s.id, label: s.full_name })))
const staff0 = computed(() => [{ value: 0, label: '—' }, ...staffOptions.value])
const roleOptions = computed(() => props.meta.roles.filter((x) => x.code !== 'owner').map((x) => ({ value: x.id, label: x.name })))
const branchOptions = computed(() => refs.branches.map((b) => ({ value: b.id, label: b.name })))
const payOptions = (['rates', 'salary', 'both'] as const).map((s) => ({ value: s, label: t(`hr.dec.payS.${s}`) }))
const moveOptions = computed(() => props.meta.stages.filter((s) => s.kind === 'work' && s.code !== 'intern' && (!s.teacher_only || c.value?.teacher_vacancy))
  .map((s) => ({ value: s.id, label: s.name })))
const moveTo = ref(0)
watch(c, (x) => { if (x) moveTo.value = x.stage_id })
const when = (iso: string) => `${dmy(iso, loc.value)} ${hm(iso, loc.value)}`

// ---------- edit ----------
const ed = reactive({ full_name: '', phone: '', email: '', district: '', english_claimed: '', english_test: '', schedule_pref: '', salary_expect: '',
  certificates: '', languages: '', tags: '', vacancy_id: 0, branch_id: 0, owner_id: 0, education: [] as Candidate['education'], experience: [] as Candidate['experience'], consent: false })
function startEdit() {
  const x = c.value!
  Object.assign(ed, { full_name: x.full_name, phone: x.phone ?? '', email: x.email ?? '', district: x.district ?? '', english_claimed: x.english_claimed ?? '',
    english_test: x.english_test ?? '', schedule_pref: x.schedule_pref ?? '', salary_expect: x.salary_expect ?? '', certificates: x.certificates ?? '',
    languages: x.languages.join(', '), tags: x.tags.join(', '), vacancy_id: x.vacancy_id ?? 0, branch_id: x.branch_id ?? 0, owner_id: x.owner_id ?? 0,
    education: x.education.map((e) => ({ ...e })), experience: x.experience.map((e) => ({ ...e })), consent: !!x.consent_at })
  panel.value = 'edit'
}
const split = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)
const saveEdit = () => run(() => hiringApi.update(props.id, {
  full_name: ed.full_name, phone: ed.phone || null, email: ed.email || null, district: ed.district || null, english_claimed: ed.english_claimed || null,
  english_test: ed.english_test || null, schedule_pref: ed.schedule_pref || null, certificates: ed.certificates || null, languages: split(ed.languages),
  tags: split(ed.tags), vacancy_id: ed.vacancy_id || null, branch_id: ed.branch_id || null, owner_id: ed.owner_id || null, education: ed.education,
  experience: ed.experience, consent: ed.consent, ...(r.value.pii ? { salary_expect: ed.salary_expect || null } : {}),
}), () => (panel.value = ''))
const vacOptions = computed(() => [{ value: 0, label: '—' }, ...props.vacancies.map((v) => ({ value: v.id, label: v.title }))])
const branch0 = computed(() => [{ value: 0, label: '—' }, ...branchOptions.value])

// ---------- files, comment ----------
async function upload(e: Event) {
  const x = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (x) await run(() => hiringApi.upload(props.id, x, /\.(jpe?g|png)$/i.test(x.name) ? 'other' : /\.mp4$/i.test(x.name) ? 'video' : 'resume'))
}
const note = ref('')
const addComment = () => run(() => hiringApi.comment(props.id, note.value.trim()), () => (note.value = ''))

// ---------- interviews ----------
const iv = reactive({ kind: 'interview', at: '', minutes: 45, branch_id: 0, online_url: '', interviewers: [] as number[], add: 0 })
const busyWarn = ref<string | null>(null)
function startIv() {
  const v = props.vacancies.find((x) => x.id === c.value?.vacancy_id)
  Object.assign(iv, { kind: 'interview', at: '', minutes: 45, branch_id: c.value?.branch_id ?? 0, online_url: '', interviewers: [...(v?.interviewer_ids ?? [])], add: 0 })
  busyWarn.value = null
  panel.value = 'iv'
}
function pushIv() {
  if (iv.add && !iv.interviewers.includes(iv.add)) iv.interviewers.push(iv.add)
  iv.add = 0
}
async function saveIv(force = false) {
  busy.value = true
  try {
    c.value = await hiringApi.interview(props.id, { kind: iv.kind, starts_at: wallToIso(iv.at), minutes: iv.minutes, branch_id: iv.branch_id || null,
      room_id: null, online_url: iv.online_url || null, interviewer_ids: iv.interviewers, force })
    panel.value = ''
    emit('changed')
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) busyWarn.value = apiErr(e)
    else toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
const nameOf = (id: number) => refs.staff.find((s) => s.id === id)?.full_name ?? `#${id}`
const sheetFor = ref<number | null>(null)
const sheet = reactive({ answers: [] as Answer[], verdict: 'maybe', comment: '' })
function openSheet(i: HireInterview) {
  const mine = i.scores.find((s) => s.mine)
  const form = c.value!.forms[i.form_code]
  sheet.answers = mine ? mine.answers.map((a) => ({ ...a })) : (form?.criteria ?? []).map((x) => ({ name: x.name, weight: x.weight, score: null, comment: '' }))
  sheet.verdict = mine?.verdict ?? 'maybe'
  sheet.comment = mine?.comment ?? ''
  sheetFor.value = i.id
}
const sheetTotal = computed(() => {
  const a = sheet.answers.filter((x) => x.score)
  const w = a.reduce((s, x) => s + x.weight, 0)
  return w ? Math.round((a.reduce((s, x) => s + x.weight * (x.score ?? 0), 0) / w) * 100) / 100 : 0
})
const saveSheet = (i: HireInterview) => run(() => hiringApi.score(i.id, { form_code: i.form_code, answers: sheet.answers, verdict: sheet.verdict, comment: sheet.comment || null }),
  () => (sheetFor.value = null))
const amInterviewer = (i: HireInterview) => i.interviewers.some((x) => x.id === meId.value)
const meId = computed(() => auth.user?.id ?? 0)

// ---------- decision ----------
const rej = reactive({ reason: '', note: '', reserve: false, reserve_role_id: 0 })
const reasonOptions = computed(() => props.meta.reject_reasons.map((x) => ({ value: x, label: x })))
const saveReject = () => run(() => hiringApi.reject(props.id, { reason: rej.reason, note: rej.note || null, reserve: rej.reserve, reserve_role_id: rej.reserve ? rej.reserve_role_id || null : null }),
  () => (panel.value = ''))
const of = reactive({ role_id: 0, branch_id: 0, position: '', pay_scheme: 'rates' as PayScheme, salary: 0, start: todayIso(), intern_days: 0, probation: '', note: '' })
function startOffer() {
  const v = props.vacancies.find((x) => x.id === c.value?.vacancy_id)
  const o = c.value?.offer
  Object.assign(of, { role_id: o?.role_id ?? v?.role_id ?? 0, branch_id: o?.branch_id ?? c.value?.branch_id ?? v?.branch_ids[0] ?? 0, position: o?.position ?? v?.title ?? '',
    pay_scheme: o?.pay_scheme ?? v?.pay_scheme ?? 'rates', salary: o?.salary ?? v?.salary ?? 0, start: o?.start ?? todayIso(), intern_days: o?.intern_days ?? v?.intern_days ?? 0,
    probation: o?.probation ?? '', note: '' })
  panel.value = 'offer'
}
const saveOffer = () => run(() => hiringApi.offer(props.id, { ...of, probation: of.probation || null, note: of.note || null }), () => (panel.value = ''))
const offerOk = computed(() => c.value?.offer?.status === 'approved' || c.value?.offer?.status === 'sent')

// ---------- internship ----------
const intern = reactive({ mentor_id: 0, days: 5, start: todayIso(), password: '', result: '' })
function startIntern() {
  const v = props.vacancies.find((x) => x.id === c.value?.vacancy_id)
  Object.assign(intern, { mentor_id: v?.mentor_id ?? 0, days: c.value?.offer?.intern_days || v?.intern_days || 5, start: todayIso(), password: '' })
  panel.value = 'intern'
}
const saveIntern = () => run(() => hiringApi.intern(props.id, { mentor_id: intern.mentor_id, days: intern.days, start: intern.start, password: intern.password || null }),
  () => (panel.value = ''))
const progress = ref<{ id: number; title: string; total: number; done: number }[]>([])
watch(c, async (x) => {
  if (x?.user_id && x.intern_from && !x.hired_at && r.value.view) progress.value = (await hiringApi.progress(x.id).catch(() => ({ courses: [] }))).courses
})
const saveResult = () => run(() => hiringApi.internResult(props.id, intern.result.trim()), () => { intern.result = ''; load() })

// ---------- hire ----------
const hi = reactive({ role_ids: [] as number[], branch_ids: [] as number[], position: '', start: todayIso(), pay_scheme: 'rates' as PayScheme, salary: 0,
  face: 0, doc: '', iin: '', address: '', iban: '', password: '', probation: '' })
const contracts = ref<ContractList | null>(null)
const ct = reactive({ contract: '', months: 3, terms: {} as Record<string, string> })
const cleanTerms = () => Object.fromEntries(Object.entries(ct.terms).filter(([, v]) => String(v ?? '').trim()).map(([k, v]) => [k, String(v).trim()]))
async function loadContracts(position: string) {
  contracts.value = await hiringApi.contracts({ cid: props.id, position }).catch(() => null)
}
const faces = ref<{ id: number; name: string }[]>([])
async function startHire() {
  const o = c.value!.offer!
  Object.assign(hi, { role_ids: [o.role_id], branch_ids: [o.branch_id], position: o.position, start: o.start, pay_scheme: o.pay_scheme, salary: o.salary,
    face: 0, doc: '', iin: '', address: '', iban: '', password: '', probation: o.probation ?? '' })
  await loadContracts(o.position)
  Object.assign(ct, { contract: contracts.value?.pick ?? '', months: o.probation_months ?? 3, terms: { work_mode: 'full' } })
  faces.value = await hiringApi.facePeople(o.branch_id).catch(() => [])
  panel.value = 'hire'
}
const faceOptions = computed(() => [{ value: 0, label: t('hr.dec.faceSkip') }, ...faces.value.map((f) => ({ value: f.id, label: f.name }))])
const toggle = (arr: number[], id: number) => (arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id])
const saveHire = () => run(() => hiringApi.hire(props.id, { role_ids: hi.role_ids, branch_ids: hi.branch_ids, position: hi.position, start: hi.start,
  pay_scheme: hi.pay_scheme, salary: hi.salary, face_person_id: hi.face || null, hire_data: { doc: hi.doc, iin: hi.iin, address: hi.address, iban: hi.iban },
  password: hi.password || null, probation_months: ct.months, contract: ct.contract || null, terms: cleanTerms() }), () => (panel.value = ''))
async function startTerms() {
  const o = c.value!.offer!
  await loadContracts(o.position)
  Object.assign(ct, { contract: o.contract ?? '', months: o.probation_months ?? 3, terms: { work_mode: 'full', ...(o.terms ?? {}) } })
  panel.value = 'terms'
}
const saveTerms = () => run(() => hiringApi.terms(props.id, { contract: ct.contract || null, probation_months: ct.months, terms: cleanTerms() }),
  () => (panel.value = ''))

const hd = reactive({ doc: '', iin: '', address: '', iban: '' })
const saveHd = () => run(() => hiringApi.hireData(props.id, Object.fromEntries(Object.entries(hd).filter(([, v]) => v.trim()))), () => {
  Object.assign(hd, { doc: '', iin: '', address: '', iban: '' })
  load()
})

// ---------- texts ----------
const msg = reactive({ kind: 'invite', lang: 'ru', text: '', wa: null as string | null })
async function loadMsg() {
  const x = await hiringApi.message(props.id, msg.kind, msg.lang)
  msg.text = x.text
  msg.wa = x.wa
}
function startMsg(kind: string) {
  msg.kind = kind
  panel.value = 'msg'
  loadMsg()
}
async function copy() {
  await navigator.clipboard?.writeText(msg.text)
  toast.ok(t('hr.card.copied'))
}
function act(what: string, ref = 0) {
  const id = props.id
  const fns: Record<string, () => Promise<unknown>> = {
    move: () => hiringApi.move(id, moveTo.value), approve: () => hiringApi.approve(id, true, null), decline: () => hiringApi.approve(id, false, null),
    sent: () => hiringApi.offerSent(id), drop: () => hiringApi.dropFile(id, ref), done: () => hiringApi.patchInterview(ref, { status: 'done' }),
    cancel: () => hiringApi.patchInterview(ref, { status: 'cancelled' }), archive: () => hiringApi.archive(id),
  }
  return run(fns[what]!, () => { if (what === 'archive') open.value = false })
}
const toneOf = (k?: string) => (k === 'won' ? 'ok' : k === 'lost' ? 'red' : k === 'reserve' ? 'warn' : 'info') as 'ok' | 'red' | 'warn' | 'info'
</script>

<template>
  <UiModal v-model:open="open" :title="c?.full_name ?? '…'" drawer wide>
    <UiSkeleton v-if="!c" :lines="8" />
    <div v-else class="stack cd">
      <div class="row">
        <UiChip :tone="toneOf(stage?.kind)">{{ stage?.name ?? '—' }}</UiChip>
        <UiChip v-if="c.score" tone="info">{{ t('hr.score') }} {{ c.score }}</UiChip>
        <UiChip v-if="c.employment_status" :tone="c.employment_status === 'working' ? 'ok' : 'warn'">{{ t(`hr.dec.empSt.${c.employment_status}`) }}</UiChip>
        <span class="muted">{{ [c.vacancy, c.branch_id ? refs.branchName(c.branch_id) : '', t(`hr.src.${c.source}`)].filter(Boolean).join(' · ') }}</span>
      </div>
      <p v-if="!c.full" class="muted">{{ t('hr.card.limited') }}</p>

      <!-- actions -->
      <div v-if="c.full && !c.hired_at" class="row">
        <template v-if="r.edit && stage?.kind === 'work' && stage.code !== 'intern'">
          <UiSelect v-model="moveTo" :options="moveOptions" :label="t('hr.card.stage')" />
          <UiButton size="sm" :disabled="moveTo === c.stage_id" :loading="busy" @click="act('move')">{{ t('hr.card.move') }}</UiButton>
        </template>
        <UiButton v-if="r.edit" size="sm" variant="ghost" icon="edit" @click="startEdit">{{ t('hr.card.edit') }}</UiButton>
        <UiButton v-if="r.edit" size="sm" variant="ghost" icon="cal" @click="startIv">{{ t('hr.card.addIv') }}</UiButton>
        <UiButton v-if="r.decide" size="sm" variant="ghost" @click="startOffer">{{ t('hr.dec.offer') }}</UiButton>
        <UiButton v-if="r.decide && stage?.kind !== 'lost'" size="sm" variant="ghost" @click="panel = 'reject'">{{ t('hr.dec.reject') }}</UiButton>
        <UiButton v-if="r.decide && offerOk && !c.intern_from" size="sm" variant="ghost" @click="startIntern">{{ t('hr.dec.intern') }}</UiButton>
        <UiButton v-if="r.hire && offerOk" size="sm" variant="primary" @click="startHire">{{ t('hr.dec.hire') }}</UiButton>
        <UiButton v-if="r.edit" size="sm" variant="ghost" icon="chat" @click="startMsg('invite')">{{ t('hr.card.msg') }}</UiButton>
      </div>

      <!-- offer state -->
      <div v-if="c.offer" class="box">
        <b>{{ t('hr.dec.offer') }}: {{ c.offer.position }} ({{ c.offer.role }}), {{ t(`hr.dec.payS.${c.offer.pay_scheme}`) }}<template v-if="c.offer.salary"> {{ c.offer.salary }} ₸</template>,
          {{ t('hr.dec.start').toLowerCase() }} {{ dmy(c.offer.start, loc) }}</b>
        <span>{{ t(`hr.dec.offerSt.${c.offer.status ?? 'asked'}`) }}<template v-if="c.offer.owner_note"> · {{ c.offer.owner_note }}</template></span>
        <div v-if="!c.hired_at" class="row">
          <template v-if="r.owner && c.offer.status === 'asked'">
            <UiButton size="sm" variant="primary" :loading="busy" @click="act('approve')">{{ t('hr.dec.approve') }}</UiButton>
            <UiButton size="sm" :loading="busy" @click="act('decline')">{{ t('hr.dec.decline') }}</UiButton>
          </template>
          <UiButton v-if="r.decide && c.offer.status === 'approved'" size="sm" @click="startMsg('offer')">{{ t('hr.card.msgKind.offer') }}</UiButton>
          <UiButton v-if="r.decide && c.offer.status === 'approved'" size="sm" variant="ghost" :loading="busy" @click="act('sent')">{{ t('hr.dec.sent') }}</UiButton>
        </div>
      </div>
      <div v-if="c.lost_reason" class="box"><b>{{ c.lost_reason }}</b><span v-if="c.lost_note">{{ c.lost_note }}</span>
        <UiButton v-if="r.edit" size="sm" variant="ghost" @click="startMsg('reject')">{{ t('hr.card.msgKind.reject') }}</UiButton></div>

      <!-- panels -->
      <div v-if="panel === 'edit'" class="box stack">
        <div class="grid2">
          <UiInput v-model="ed.full_name" :label="t('hr.f.name')" :maxlength="255" />
          <UiInput v-model="ed.phone" :label="t('hr.f.phone')" type="tel" :maxlength="32" />
          <UiInput v-model="ed.email" :label="t('hr.f.email')" type="email" :maxlength="255" />
          <UiInput v-model="ed.district" :label="t('hr.f.district')" :maxlength="255" />
          <UiInput v-model="ed.english_claimed" :label="t('hr.f.engClaimed')" :maxlength="255" />
          <UiInput v-model="ed.english_test" :label="t('hr.f.engTest')" :maxlength="255" />
          <UiInput v-model="ed.languages" :label="t('hr.f.langs')" :maxlength="255" />
          <UiInput v-model="ed.schedule_pref" :label="t('hr.f.schedule')" :maxlength="255" />
          <UiInput v-if="r.pii" v-model="ed.salary_expect" :label="t('hr.f.salary')" :maxlength="255" />
          <UiInput v-model="ed.tags" :label="t('hr.f.tags')" :maxlength="255" />
          <UiField :label="t('hr.f.vacancy')"><UiSelect v-model="ed.vacancy_id" :options="vacOptions" :label="t('hr.f.vacancy')" block /></UiField>
          <UiField :label="t('hr.f.branch')"><UiSelect v-model="ed.branch_id" :options="branch0" :label="t('hr.f.branch')" block /></UiField>
          <UiField :label="t('hr.f.owner')"><UiSelect v-model="ed.owner_id" :options="staff0" :label="t('hr.f.owner')" block /></UiField>
        </div>
        <UiTextarea v-model="ed.certificates" :label="t('hr.f.certs')" :rows="2" :maxlength="5000" />
        <b>{{ t('hr.f.edu') }}</b>
        <div v-for="(e, i) in ed.education" :key="`e${i}`" class="grid3">
          <UiInput v-model="e.place" :label="t('hr.f.place')" :maxlength="255" /><UiInput v-model="e.what" :label="t('hr.f.what')" :maxlength="255" />
          <UiInput v-model="e.years" :label="t('hr.f.years')" :maxlength="64" />
        </div>
        <UiButton size="sm" variant="ghost" icon="plus" @click="ed.education.push({ place: '', what: '', years: '' })">{{ t('hr.f.edu') }}</UiButton>
        <b>{{ t('hr.f.exp') }}</b>
        <div v-for="(e, i) in ed.experience" :key="`x${i}`" class="grid3">
          <UiInput v-model="e.place" :label="t('hr.f.place')" :maxlength="255" /><UiInput v-model="e.role" :label="t('hr.f.role')" :maxlength="255" />
          <UiInput v-model="e.period" :label="t('hr.f.period')" :maxlength="64" />
        </div>
        <UiButton size="sm" variant="ghost" icon="plus" @click="ed.experience.push({ place: '', role: '', period: '', note: '' })">{{ t('hr.f.exp') }}</UiButton>
        <UiCheck v-model="ed.consent" :label="t('hr.f.consent')" />
        <UiButton variant="primary" :loading="busy" @click="saveEdit">{{ t('hr.card.save') }}</UiButton>
      </div>

      <div v-if="panel === 'iv'" class="box stack">
        <div class="grid2">
          <UiField :label="t('hr.card.ivKind.interview')">
            <UiSelect v-model="iv.kind" :options="[{ value: 'interview', label: t('hr.card.ivKind.interview') }, ...(c.teacher_vacancy ? [{ value: 'demo', label: t('hr.card.ivKind.demo') }] : [])]" :label="t('hr.card.ivKind.interview')" block />
          </UiField>
          <UiInput v-model="iv.at" type="datetime-local" :label="t('hr.card.when')" />
          <UiInput :model-value="String(iv.minutes)" @update:model-value="(x: string) => (iv.minutes = Number(x) || 0)" type="number" :min="10" :label="t('hr.card.minutes')" />
          <UiField :label="t('hr.f.branch')"><UiSelect v-model="iv.branch_id" :options="branch0" :label="t('hr.f.branch')" block /></UiField>
          <UiInput v-model="iv.online_url" :label="t('hr.card.online')" :maxlength="255" />
        </div>
        <div class="row">
          <span>{{ t('hr.card.interviewers') }}:</span>
          <span v-for="id in iv.interviewers" :key="id" class="tag">{{ nameOf(id) }} <button type="button" @click="iv.interviewers = iv.interviewers.filter((x) => x !== id)">×</button></span>
          <UiSelect v-model="iv.add" :options="staff0" :label="t('hr.card.interviewers')" @update:model-value="pushIv" />
        </div>
        <p v-if="busyWarn" class="warn">{{ busyWarn }}</p>
        <div class="row">
          <UiButton variant="primary" :loading="busy" :disabled="!iv.at || !iv.interviewers.length" @click="saveIv(!!busyWarn)">{{ t('hr.card.addIv') }}</UiButton>
        </div>
      </div>

      <div v-if="panel === 'reject'" class="box stack">
        <UiField :label="t('hr.dec.reason')"><UiSelect v-model="rej.reason" :options="[{ value: '', label: '—' }, ...reasonOptions]" :label="t('hr.dec.reason')" block /></UiField>
        <UiTextarea v-model="rej.note" :label="t('hr.dec.note')" :rows="2" :maxlength="2000" />
        <UiCheck v-model="rej.reserve" :label="t('hr.dec.reserve')" />
        <UiField v-if="rej.reserve" :label="t('hr.dec.reserveRole')"><UiSelect v-model="rej.reserve_role_id" :options="[{ value: 0, label: '—' }, ...roleOptions]" :label="t('hr.dec.reserveRole')" block /></UiField>
        <UiButton variant="primary" :loading="busy" :disabled="!rej.reason || (rej.reason === 'Другое' && !rej.note.trim())" @click="saveReject">{{ rej.reserve ? t('hr.dec.reserve') : t('hr.dec.reject') }}</UiButton>
      </div>

      <div v-if="panel === 'offer'" class="box stack">
        <div class="grid2">
          <UiField :label="t('hr.dec.role')"><UiSelect v-model="of.role_id" :options="roleOptions" :label="t('hr.dec.role')" block /></UiField>
          <UiField :label="t('hr.f.branch')"><UiSelect v-model="of.branch_id" :options="branchOptions" :label="t('hr.f.branch')" block /></UiField>
          <UiInput v-model="of.position" :label="t('hr.dec.position')" :maxlength="255" />
          <UiField :label="t('hr.dec.pay')"><UiSelect v-model="of.pay_scheme" :options="payOptions" :label="t('hr.dec.pay')" block /></UiField>
          <UiInput v-if="of.pay_scheme !== 'rates'" :model-value="String(of.salary)" @update:model-value="(x: string) => (of.salary = Number(x) || 0)" type="number" :min="0" :label="t('hr.dec.salary')" />
          <UiInput v-model="of.start" type="date" :label="t('hr.dec.start')" />
          <UiInput :model-value="String(of.intern_days)" @update:model-value="(x: string) => (of.intern_days = Number(x) || 0)" type="number" :min="0" :label="t('hr.dec.internDays')" />
          <UiInput v-model="of.probation" :label="t('hr.dec.probation')" :maxlength="255" />
        </div>
        <UiTextarea v-model="of.note" :label="t('hr.dec.note')" :rows="2" :maxlength="2000" />
        <UiButton variant="primary" :loading="busy" :disabled="!of.role_id || !of.branch_id || of.position.trim().length < 2" @click="saveOffer">{{ t('hr.dec.offer') }}</UiButton>
      </div>

      <div v-if="panel === 'intern'" class="box stack">
        <div class="grid2">
          <UiField :label="t('hr.dec.mentor')"><UiSelect v-model="intern.mentor_id" :options="staff0" :label="t('hr.dec.mentor')" block /></UiField>
          <UiInput :model-value="String(intern.days)" @update:model-value="(x: string) => (intern.days = Number(x) || 0)" type="number" :min="1" :label="t('hr.dec.internDays')" />
          <UiInput v-model="intern.start" type="date" :label="t('hr.dec.start')" />
          <UiInput v-model="intern.password" type="password" autocomplete="new-password" :label="t('hr.dec.password')" :maxlength="255" />
        </div>
        <UiButton variant="primary" :loading="busy" :disabled="!intern.mentor_id" @click="saveIntern">{{ t('hr.dec.intern') }}</UiButton>
      </div>

      <div v-if="panel === 'hire'" class="box stack">
        <b>{{ t('hr.dec.hireTitle') }}</b>
        <div class="row"><span>{{ t('hr.dec.roles') }}:</span>
          <UiCheck v-for="o in roleOptions" :key="o.value" :model-value="hi.role_ids.includes(o.value)" :label="o.label" @update:model-value="hi.role_ids = toggle(hi.role_ids, o.value)" /></div>
        <div class="row"><span>{{ t('hr.dec.branches') }}:</span>
          <UiCheck v-for="o in branchOptions" :key="o.value" :model-value="hi.branch_ids.includes(o.value)" :label="o.label" @update:model-value="hi.branch_ids = toggle(hi.branch_ids, o.value)" /></div>
        <div class="grid2">
          <UiInput v-model="hi.position" :label="t('hr.dec.position')" :maxlength="255" />
          <UiInput v-model="hi.start" type="date" :label="t('hr.dec.start')" />
          <UiField :label="t('hr.dec.pay')"><UiSelect v-model="hi.pay_scheme" :options="payOptions" :label="t('hr.dec.pay')" block /></UiField>
          <UiInput v-if="hi.pay_scheme !== 'rates'" :model-value="String(hi.salary)" @update:model-value="(x: string) => (hi.salary = Number(x) || 0)" type="number" :min="0" :label="t('hr.dec.salary')" />
          <UiField :label="t('hr.dec.face')"><UiSelect v-model="hi.face" :options="faceOptions" :label="t('hr.dec.face')" block /></UiField>
          <UiInput v-if="!c.user_id" v-model="hi.password" type="password" autocomplete="new-password" :label="t('hr.dec.password')" :maxlength="255" />
        </div>
        <b>{{ t('hr.dec.hireData') }}</b>
        <div class="grid2">
          <UiInput v-model="hi.doc" :label="t('hr.dec.doc')" :maxlength="500" autocomplete="off" />
          <UiInput v-model="hi.iin" :label="t('hr.dec.iin')" :maxlength="12" inputmode="numeric" autocomplete="off" />
          <UiInput v-model="hi.address" :label="t('hr.dec.address')" :maxlength="500" autocomplete="off" />
          <UiInput v-model="hi.iban" label="IBAN" :maxlength="34" autocomplete="off" />
        </div>
        <b>{{ t('hr.terms.title') }}</b>
        <TermsFields v-model:contract="ct.contract" v-model:months="ct.months" :list="contracts" :terms="ct.terms" />
        <UiButton variant="primary" :loading="busy" :disabled="!hi.role_ids.length || !hi.branch_ids.length || hi.position.trim().length < 2" @click="saveHire">{{ t('hr.dec.hire') }}</UiButton>
      </div>

      <div v-if="panel === 'msg'" class="box stack">
        <div class="row">
          <UiSelect v-model="msg.kind" :options="(['invite', 'reject', 'offer'] as const).map((k) => ({ value: k, label: t(`hr.card.msgKind.${k}`) }))" :label="t('hr.card.msg')" @update:model-value="loadMsg" />
          <UiSelect v-model="msg.lang" :options="[{ value: 'ru', label: 'Рус' }, { value: 'kk', label: 'Қаз' }]" :label="t('hr.card.msg')" @update:model-value="loadMsg" />
        </div>
        <UiTextarea v-model="msg.text" :label="t('hr.card.msg')" :rows="4" :maxlength="2000" />
        <div class="row">
          <UiButton size="sm" icon="copy" @click="copy">{{ t('hr.card.copy') }}</UiButton>
          <UiButton v-if="msg.wa" size="sm" variant="ghost" :href="`${msg.wa.split('?')[0]}?text=${encodeURIComponent(msg.text)}`" target="_blank">{{ t('hr.card.wa') }}</UiButton>
        </div>
      </div>

      <!-- data -->
      <dl v-if="c.full" class="dl">
        <template v-if="c.phone"><dt>{{ t('hr.f.phone') }}</dt><dd>{{ c.phone }}</dd></template>
        <template v-if="c.email"><dt>{{ t('hr.f.email') }}</dt><dd>{{ c.email }}</dd></template>
        <template v-if="c.district"><dt>{{ t('hr.f.district') }}</dt><dd>{{ c.district }}</dd></template>
        <template v-if="c.owner"><dt>{{ t('hr.f.owner') }}</dt><dd>{{ c.owner }}</dd></template>
        <template v-if="c.referrer"><dt>{{ t('hr.f.referrer') }}</dt><dd>{{ c.referrer }}</dd></template>
        <template v-if="c.salary_expect"><dt>{{ t('hr.f.salary') }}</dt><dd>{{ c.salary_expect }}</dd></template>
        <template v-if="c.schedule_pref"><dt>{{ t('hr.f.schedule') }}</dt><dd>{{ c.schedule_pref }}</dd></template>
        <dt>{{ t('hr.f.consent') }}</dt><dd>{{ c.consent_at ? dmy(c.consent_at, loc) : '—' }}</dd>
      </dl>
      <dl class="dl">
        <template v-if="c.english_claimed || c.english_test"><dt>English</dt><dd>{{ c.english_claimed ?? '—' }} / {{ c.english_test ?? '—' }}</dd></template>
        <template v-if="c.languages.length"><dt>{{ t('hr.f.langs') }}</dt><dd>{{ c.languages.join(', ') }}</dd></template>
        <template v-if="c.education.length"><dt>{{ t('hr.f.edu') }}</dt><dd><div v-for="(e, i) in c.education" :key="i">{{ e.place }}, {{ e.what }} {{ e.years }}</div></dd></template>
        <template v-if="c.experience.length"><dt>{{ t('hr.f.exp') }}</dt><dd><div v-for="(e, i) in c.experience" :key="i">{{ e.place }}, {{ e.role }} {{ e.period }}</div></dd></template>
        <template v-if="c.certificates"><dt>{{ t('hr.f.certs') }}</dt><dd>{{ c.certificates }}</dd></template>
      </dl>
      <div v-if="c.duplicates.length" class="warnbox"><b>{{ t('hr.card.dups') }}</b>
        <span v-for="d in c.duplicates" :key="`${d.kind}${d.id}`">{{ t(`hr.dupKind.${d.kind}`) }}: {{ d.name }}</span></div>

      <!-- internship -->
      <div v-if="c.intern_from" class="box">
        <b>{{ t('hr.dec.internTill', { d: dmy(c.intern_until!, loc), m: c.mentor ?? '—' }) }}</b>
        <span v-for="p in progress" :key="p.id">{{ p.title }}: {{ p.done }} / {{ p.total }}</span>
        <span v-if="c.intern_result">{{ t('hr.dec.result') }}: {{ c.intern_result }}</span>
        <template v-if="!c.hired_at && (r.edit || c.mentor_id)">
          <UiTextarea v-model="intern.result" :label="t('hr.dec.result')" :rows="2" :maxlength="4000" />
          <UiButton size="sm" :disabled="intern.result.trim().length < 2" :loading="busy" @click="saveResult">{{ t('hr.dec.resultSave') }}</UiButton>
        </template>
      </div>

      <!-- files -->
      <section>
        <div class="row"><b>{{ t('hr.card.files') }}</b><UiButton v-if="r.edit && c.full" size="sm" variant="ghost" icon="attach" @click="fileInput?.click()">{{ t('hr.card.upload') }}</UiButton></div>
        <div v-for="fl in c.files" :key="fl.id" class="row">
          <a :href="fl.url ?? '#'" target="_blank" rel="noopener">{{ fl.name }}</a>
          <button v-if="r.edit && c.full" type="button" class="x" @click="act('drop', fl.id)">×</button>
        </div>
        <input ref="fileInput" type="file" accept=".pdf,.doc,.docx,.jpg,.jpeg,.png,.mp4" hidden @change="upload" />
      </section>

      <!-- interviews -->
      <section v-if="c.interviews.length">
        <b>{{ t('hr.card.interviews') }}</b>
        <div v-for="i in c.interviews" :key="i.id" class="box">
          <div class="row">
            <b>{{ t(`hr.card.ivKind.${i.kind}`) }} · {{ when(i.starts_at) }}</b>
            <UiChip small>{{ t(`hr.card.ivSt.${i.status}`) }}</UiChip>
            <span class="muted">{{ i.interviewers.map((x) => x.name).join(', ') }}</span>
            <a v-if="i.online_url" :href="i.online_url" target="_blank" rel="noopener">online</a>
          </div>
          <div v-if="r.edit && c.full && i.status === 'planned'" class="row">
            <UiButton size="sm" variant="ghost" @click="act('done', i.id)">{{ t('hr.card.done') }}</UiButton>
            <UiButton size="sm" variant="ghost" @click="act('cancel', i.id)">{{ t('hr.card.cancel') }}</UiButton>
          </div>
          <div v-for="s in i.scores" :key="s.user_id" class="score">
            <b>{{ s.user }}: {{ t('hr.card.total', { n: s.total }) }} · {{ t(`hr.card.verdict.${s.verdict}`) }}</b>
            <span v-for="a in s.answers" :key="a.name">{{ a.name }}: {{ a.score ?? '—' }}</span>
            <span v-if="s.comment">{{ s.comment }}</span>
          </div>
          <UiButton v-if="i.status !== 'cancelled' && (amInterviewer(i) || !c.full)" size="sm" @click="openSheet(i)">{{ t('hr.card.fill') }}</UiButton>
          <div v-if="sheetFor === i.id" class="stack sheet">
            <div v-for="a in sheet.answers" :key="a.name" class="crit">
              <span>{{ a.name }}<small v-if="a.weight > 1"> ×{{ a.weight }}</small></span>
              <div class="dots"><button v-for="n in 5" :key="n" type="button" :class="{ on: a.score === n }" @click="a.score = n">{{ n }}</button></div>
            </div>
            <div class="row">
              <button v-for="v in (['yes', 'maybe', 'no'] as const)" :key="v" type="button" class="vbtn" :class="{ on: sheet.verdict === v }" @click="sheet.verdict = v">{{ t(`hr.card.verdict.${v}`) }}</button>
              <b>{{ t('hr.card.total', { n: sheetTotal }) }}</b>
            </div>
            <UiTextarea v-model="sheet.comment" :label="t('hr.card.comment')" :rows="2" :maxlength="4000" />
            <UiButton variant="primary" :loading="busy" @click="saveSheet(i)">{{ t('hr.card.save') }}</UiButton>
          </div>
        </div>
      </section>

      <!-- documents -->
      <section v-if="c.docs.length">
        <b>{{ t('hr.card.docs') }}</b>
        <div v-for="d in c.docs" :key="d.id" class="row">
          <span>{{ meta.doc_kinds[d.kind] }} № {{ d.number }}</span><UiChip small>{{ t(`hr.docs.st.${d.status}`) }}</UiChip>
          <UiButton v-if="r.docs" size="sm" variant="ghost" icon="dl" @click="hiringApi.pdf(d)">PDF</UiButton>
        </div>
        <UiButton v-if="r.hire && c.offer && c.docs.some((d) => d.status === 'waiting' || d.status === 'ready')" size="sm" variant="ghost" @click="startTerms">{{ t('hr.terms.edit') }}</UiButton>
        <div v-if="panel === 'terms'" class="box stack">
          <TermsFields v-model:contract="ct.contract" v-model:months="ct.months" :list="contracts" :terms="ct.terms" />
          <UiButton size="sm" variant="primary" :loading="busy" @click="saveTerms">{{ t('hr.card.save') }}</UiButton>
        </div>
        <div v-if="r.pii && c.hire_data" class="stack">
          <b>{{ t('hr.dec.hireData') }}</b>
          <div class="grid2">
            <UiInput v-model="hd.doc" :label="`${t('hr.dec.doc')}${c.hire_data.doc ? ' ✓' : ''}`" :maxlength="500" autocomplete="off" />
            <UiInput v-model="hd.iin" :label="`${t('hr.dec.iin')}${c.hire_data.iin ? ' ✓' : ''}`" :maxlength="12" inputmode="numeric" autocomplete="off" />
            <UiInput v-model="hd.address" :label="`${t('hr.dec.address')}${c.hire_data.address ? ' ✓' : ''}`" :maxlength="500" autocomplete="off" />
            <UiInput v-model="hd.iban" :label="`IBAN${c.hire_data.iban ? ' ✓' : ''}`" :maxlength="34" autocomplete="off" />
          </div>
          <UiButton size="sm" :loading="busy" :disabled="!hd.doc && !hd.iin && !hd.address && !hd.iban" @click="saveHd">{{ t('hr.card.save') }}</UiButton>
        </div>
      </section>

      <!-- history -->
      <section v-if="c.full">
        <b>{{ t('hr.card.history') }}</b>
        <div v-if="r.edit" class="row">
          <UiInput v-model="note" :label="t('hr.card.comment')" :maxlength="4000" style="flex: 1" />
          <UiButton size="sm" :disabled="!note.trim()" :loading="busy" @click="addComment">{{ t('hr.card.send') }}</UiButton>
        </div>
        <div v-for="e in c.events" :key="e.id" class="ev"><small>{{ when(e.at) }} · {{ e.actor ?? '—' }}</small><span>{{ e.text }}</span></div>
      </section>
      <UiButton v-if="r.edit && c.full" size="sm" variant="ghost" @click="act('archive')">{{ t('hr.card.archive') }}</UiButton>
    </div>
  </UiModal>
</template>

<style scoped>
.cd { gap: 14px }
.row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
.muted { color: var(--muted, #667); font-size: 13px }
.box { display: grid; gap: 6px; padding: 10px 12px; border: 1px solid var(--line, #e3e6ee); border-radius: 10px }
.warnbox { display: grid; gap: 2px; padding: 10px 12px; border-radius: 10px; background: #fff6e5; font-size: 13px }
.warn { color: #a05a00 }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px }
.grid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px }
.dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; margin: 0; font-size: 14px }
.dl dt { color: var(--muted, #667) }
.dl dd { margin: 0 }
.tag { background: var(--surface-2, #f4f6fb); border-radius: 999px; padding: 3px 10px; font-size: 13px }
.tag button, .x { border: 0; background: none; cursor: pointer; font: inherit }
.score { display: grid; gap: 2px; font-size: 13px }
.crit { display: flex; justify-content: space-between; gap: 8px; align-items: center }
.dots { display: flex; gap: 4px }
.dots button, .vbtn { border: 1px solid var(--line, #e3e6ee); background: var(--surface, #fff); border-radius: 8px; min-width: 34px; height: 34px; cursor: pointer; font: inherit }
.vbtn { padding: 0 10px }
.dots button.on, .vbtn.on { background: var(--navy, #1b2a6b); color: #fff; border-color: var(--navy, #1b2a6b) }
.ev { display: grid; gap: 1px; font-size: 13px; padding: 4px 0; border-bottom: 1px solid var(--line, #eef0f5) }
.ev small { color: var(--muted, #667) }
</style>
