<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiCheck, UiChip, UiEmptyState, UiInput, UiModal, UiSkeleton, UiTextarea } from '@/components/ui'
import { smmApi, type Competitor, type Competitors } from '@/api/content'
import { useToastStore } from '@/stores/toast'
import type { Locale } from '@/i18n'
import { dmy, isoDate, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import { safeUrl } from '@/utils/url'

/** «Конкуренты» (ТЗ SMM v5 п. 15.2): the director and the SMM note what competitors did, every Monday. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const data = ref<Competitors | null>(null)
const who = ref('')
const day = ref('')

async function load() {
  try {
    data.value = await smmApi.competitors({ competitor: who.value || undefined, date_from: day.value || undefined, date_to: day.value || undefined })
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
onMounted(load)

const cur = ref<Competitor | 'new' | null>(null)
const f = reactive({ report_date: '', competitor: '', news: '', takeaway: '', source: '', trend: '', unconfirmed: false })
const busy = ref(false)
function open(c: Competitor | 'new') {
  cur.value = c
  const x = c === 'new' ? null : c
  Object.assign(f, {
    report_date: x?.report_date ?? isoDate(schoolNow()), competitor: x?.competitor ?? '', news: x?.news ?? '', takeaway: x?.takeaway ?? '',
    source: x?.source ?? '', trend: x?.trend ?? '', unconfirmed: x?.unconfirmed ?? false,
  })
}
async function save() {
  if (!cur.value) return
  const body = { ...f, takeaway: f.takeaway || null, source: f.source || null, trend: f.trend || null }
  busy.value = true
  try {
    if (cur.value === 'new') await smmApi.addCompetitor(body)
    else await smmApi.editCompetitor(cur.value.id, body)
    cur.value = null
    toast.ok(t('common.saved'))
    load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
async function remove() {
  if (!cur.value || cur.value === 'new' || !window.confirm(t('nv.smm.delAsk'))) return
  try {
    await smmApi.removeCompetitor(cur.value.id)
    cur.value = null
    load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
/** «Источник» may hold a link and words around it. */
const link = (s: string | null) => safeUrl((s ?? '').match(/https?:\/\/\S+/)?.[0] ?? null)
</script>

<template>
  <div class="toolbar flt">
    <select v-model="who" class="inp" :aria-label="t('nv.smm.competitor')" @change="load">
      <option value="">{{ t('nv.smm.allComp') }}</option>
      <option v-for="n in data?.names ?? []" :key="n" :value="n">{{ n }}</option>
    </select>
    <select v-model="day" class="inp" :aria-label="t('nv.smm.date')" @change="load">
      <option value="">{{ t('nv.smm.allDates') }}</option>
      <option v-for="d in data?.dates ?? []" :key="d" :value="d">{{ dmy(d, loc) }}</option>
    </select>
    <span class="sp" />
    <UiButton v-if="data?.can_edit" variant="primary" icon="plus" data-testid="comp-add" @click="open('new')">{{ t('nv.smm.addComp') }}</UiButton>
  </div>
  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <UiCard v-else-if="!data.rows.length"><UiEmptyState icon="search" :title="t('nv.smm.noComp')" /></UiCard>
  <div v-else class="list">
    <UiCard v-for="c in data.rows" :key="c.id" class="cmp" data-testid="comp-row">
      <div class="h">
        <b>{{ c.competitor }}</b>
        <span class="muted sm">{{ dmy(c.report_date, loc) }}</span>
        <UiChip v-if="c.unconfirmed" tone="warn" small>{{ t('nv.smm.unconfirmed') }}</UiChip>
        <UiChip v-if="c.trend" small>{{ c.trend }}</UiChip>
        <span class="sp" />
        <UiButton v-if="data.can_edit" size="sm" variant="ghost" icon="edit" :aria-label="t('common.edit')" @click="open(c)" />
      </div>
      <p class="m0 txt">{{ c.news }}</p>
      <p v-if="c.takeaway" class="m0 txt tk"><b>{{ t('nv.smm.takeaway') }}:</b> {{ c.takeaway }}</p>
      <p v-if="c.source" class="m0 sm">
        <a v-if="link(c.source)" :href="link(c.source)!" target="_blank" rel="noopener noreferrer">{{ c.source }}</a>
        <span v-else class="muted">{{ c.source }}</span>
      </p>
    </UiCard>
  </div>

  <UiModal :open="cur !== null" :title="cur === 'new' ? t('nv.smm.addComp') : t('common.edit')" @update:open="(v: boolean) => !v && (cur = null)">
    <div class="stack">
      <div class="grid2">
        <UiInput v-model="f.report_date" type="date" :label="t('nv.smm.date')" />
        <UiInput v-model="f.competitor" :label="t('nv.smm.competitor')" :maxlength="255" />
      </div>
      <UiTextarea v-model="f.news" :label="t('nv.smm.news')" :rows="4" :maxlength="5000" />
      <UiTextarea v-model="f.takeaway" :label="t('nv.smm.takeaway')" :rows="2" :maxlength="3000" />
      <UiInput v-model="f.source" :label="t('nv.smm.source2')" :maxlength="1000" />
      <UiInput v-model="f.trend" :label="t('nv.smm.trend')" :maxlength="255" />
      <UiCheck v-model="f.unconfirmed" :label="t('nv.smm.unconfirmed')" />
    </div>
    <template #footer="{ close }">
      <UiButton v-if="cur !== 'new'" variant="ghost" icon="delete" @click="remove">{{ t('common.remove') }}</UiButton>
      <span class="sp" />
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :loading="busy" :disabled="f.competitor.length < 2 || f.news.length < 2" data-testid="comp-save" @click="save">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.flt { gap: 8px; align-items: center; flex-wrap: wrap }
.flt .inp { width: auto; max-width: 100% }
.list { display: grid; gap: 12px }
.h { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px }
.txt { white-space: pre-wrap; line-height: 1.45 }
.tk { margin-top: 6px }
.sm { font-size: 12.5px; margin-top: 6px; word-break: break-all }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px }
.m0 { margin: 0 }
</style>
