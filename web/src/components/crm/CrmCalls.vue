<script setup lang="ts">
import CallRecord from '@/components/crm/CallRecord.vue'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiEmptyState, UiIcon, UiInput, UiPager, UiSegmented, UiSkeleton } from '@/components/ui'
import { callsApi, type CallsPage } from '@/api/crm'
import { addDays, dmy, hm, isoDate, schoolNow } from '@/utils/dates'
import { formatPhone } from '@/utils/phone'
import type { Locale } from '@/i18n'

/** Calls of the Binotel telephony (owner, 30.11.2026): every incoming call, answered or missed, and the outgoing ones. */
const emit = defineEmits<{ open: [number] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const now = schoolNow()
const f = reactive({ from: isoDate(addDays(now, -6)), to: isoDate(now) })
const kind = ref<'all' | 'missed' | 'answered' | 'waiting' | 'outgoing'>('all')
const q = ref('')
const offset = ref(0)
const LIMIT = 50
const data = ref<CallsPage | null>(null)
const loading = ref(true)
const kinds = computed(() => [
  { value: 'all' as const, label: `${t('nv.calls.all')} · ${data.value?.stats.all ?? 0}` },
  { value: 'missed' as const, label: `${t('nv.calls.missed')} · ${data.value?.stats.missed ?? 0}` },
  { value: 'waiting' as const, label: `${t('nv.calls.waiting')} · ${data.value?.stats.waiting ?? 0}` },
  { value: 'answered' as const, label: `${t('nv.calls.answered')} · ${data.value?.stats.answered ?? 0}` },
  { value: 'outgoing' as const, label: `${t('nv.calls.outgoing')} · ${data.value?.stats.outgoing ?? 0}` },
])
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`

async function load(quiet = false) {
  if (!quiet) loading.value = true
  try {
    data.value = await callsApi.list({ date_from: f.from, date_to: f.to, kind: kind.value, q: q.value.trim() || null, limit: LIMIT, offset: offset.value })
  } catch {
    if (!quiet) data.value = null
  } finally {
    loading.value = false
  }
}
let typing: ReturnType<typeof setTimeout> | null = null
watch(() => [f.from, f.to, kind.value], () => { offset.value = 0; load() })
watch(q, () => { if (typing) clearTimeout(typing); typing = setTimeout(() => { offset.value = 0; load() }, 350) })
watch(offset, () => load())
// new calls come by themselves: the telephony is read every minute
let poll: ReturnType<typeof setInterval> | null = null
onMounted(() => { load(); poll = setInterval(() => offset.value === 0 && load(true), 60000) })
onBeforeUnmount(() => { if (poll) clearInterval(poll); if (typing) clearTimeout(typing) })
</script>

<template>
  <div class="toolbar">
    <UiInput v-model="f.from" type="date" :max="f.to" class="tb-date" :aria-label="t('payments.from')" />
    <span class="muted">—</span>
    <UiInput v-model="f.to" type="date" :min="f.from" class="tb-date" :aria-label="t('payments.to')" />
    <UiSegmented v-model="kind" :options="kinds" :label="t('nv.calls.title')" />
    <UiInput v-model="q" type="search" icon="search" :placeholder="t('nv.calls.search')" class="tb-search" />
  </div>
  <div v-if="loading" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <UiEmptyState v-else-if="!data || !data.items.length" icon="phone" :title="t('nv.calls.none')" />
  <div v-else class="card" data-testid="calls">
    <div class="scroll-x">
      <table class="cl">
        <thead><tr><th>{{ t('nv.calls.when') }}</th><th>{{ t('nv.calls.result') }}</th><th>{{ t('nv.calls.phone') }}</th><th>{{ t('nv.calls.who') }}</th><th>{{ t('nv.calls.employee') }}</th><th>{{ t('nv.calls.back') }}</th><th class="r">{{ t('nv.calls.wait') }}</th><th class="r">{{ t('nv.calls.talk') }}</th><th>{{ t('nv.calls.record') }}</th></tr></thead>
        <tbody>
          <tr v-for="c in data.items" :key="c.id" :class="{ miss: c.called_back === false }">
            <td class="num nw">{{ dmy(c.started_at, loc) }} {{ hm(c.started_at, loc) }}</td>
            <td><span class="cl-st" :class="c.status === 'answered' ? 'ok' : c.status === 'out' ? 'out' : 'bad'"><UiIcon :name="c.answered ? 'call' : 'refusal'" :size="14" />{{ t(`nv.calls.st.${c.status}`) }}</span></td>
            <td class="num nw"><a v-if="c.phone && !c.phone.includes('*')" :href="`tel:${c.phone}`">{{ formatPhone(c.phone) }}</a><template v-else>{{ c.phone ?? t('nv.calls.hidden') }}</template></td>
            <td>
              <button v-if="c.lead" type="button" class="linkbtn" @click="emit('open', c.lead.id)">{{ c.lead.name }}</button>
              <RouterLink v-else-if="c.student" :to="`/students/${c.student.id}`">{{ c.student.name }}</RouterLink>
              <span v-else class="muted">—</span>
              <small v-if="c.lead || c.student" class="cl-tag">{{ t(c.lead ? 'nv.calls.lead' : 'nv.calls.student') }}</small>
            </td>
            <td>{{ c.employee ?? (c.internal ? `№ ${c.internal}` : '—') }}</td>
            <td><span v-if="c.called_back === true" class="cl-cb ok"><UiIcon name="ok" :size="14" />{{ t('nv.calls.backYes') }}</span><b v-else-if="c.called_back === false" class="cl-cb bad">{{ t('nv.calls.backNo') }}</b><span v-else class="muted">—</span></td>
            <td class="r num">{{ c.incoming ? mmss(c.waitsec) : '—' }}</td>
            <td class="r num">{{ c.answered ? mmss(c.billsec) : '—' }}</td>
            <td><CallRecord v-if="c.has_record" :call-id="c.id" /></td>
          </tr>
        </tbody>
      </table>
    </div>
    <UiPager v-model="offset" :total="data.total" :limit="LIMIT" />
  </div>
</template>

<style scoped>
.cl { min-width: 900px }
tr.miss td { background: color-mix(in srgb, var(--red-100) 35%, transparent) }
.nw { white-space: nowrap }
.cl-st { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap }
.cl-st.ok { background: var(--ok-bg); color: var(--ok) }
.cl-st.out { background: var(--info-bg); color: var(--info) }
.cl-st.bad { background: var(--red-100); color: var(--red-ink) }
.cl-tag { margin-left: 8px; color: var(--muted); font-size: 12px }
.cl-cb { display: inline-flex; align-items: center; gap: 4px; font-size: 13px; white-space: nowrap }
.cl-cb.ok { color: var(--ok) }
.cl-cb.bad { color: var(--red-ink) }
</style>
