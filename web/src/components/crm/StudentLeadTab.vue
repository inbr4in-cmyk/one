<script setup lang="ts">
import CallRecord from '@/components/crm/CallRecord.vue'
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiIcon, UiSkeleton } from '@/components/ui'
import { crmApi, type Pipeline, type StudentLeads } from '@/api/crm'
import { useSourceLabel } from '@/composables/useSourceLabel'
import { dmy, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'
import LeadDrawer from '@/components/crm/LeadDrawer.vue'

/** «Лид» in the student's card (owner, 11.12.2026): where the student came from and everything done with the lead.
 *  Staff with the CRM only. */
const props = defineProps<{ studentId: number }>()
const { t, te, locale } = useI18n()
const loc = locale as unknown as { value: Locale }
const srcLabel = useSourceLabel()
const data = ref<StudentLeads | null>(null)
const pipelines = ref<Pipeline[]>([])
const openId = ref<number | null>(null)
const ICONS: Record<string, string> = { call: 'call', note: 'note', meeting: 'users', stage: 'arrow', sale: 'wallet', trial: 'cal', message: 'chat', created: 'zap', test: 'tests' }

async function load() {
  data.value = await crmApi.studentLeads(props.studentId).catch(() => ({ items: [], hidden: 0 }))
}
async function open(id: number) {
  if (!pipelines.value.length) pipelines.value = await crmApi.pipelines().catch(() => [])
  openId.value = id
}
onMounted(load)
</script>

<template>
  <div class="sl" data-testid="student-lead">
    <UiCard v-if="!data"><UiSkeleton :lines="5" /></UiCard>
    <UiCard v-else-if="!data.items.length">
      <UiEmptyState icon="users" :title="data.hidden ? t('nv.sl.hidden') : t('nv.sl.none')" />
    </UiCard>
    <UiCard v-for="it in data?.items ?? []" :key="it.lead.id">
      <div class="sl-head">
        <div>
          <h3>{{ it.lead.full_name }}</h3>
          <UiChip v-if="it.stage_name" tone="info" small>{{ it.stage_name }}</UiChip>
        </div>
        <UiButton size="sm" icon="users" data-testid="student-lead-open" @click="open(it.lead.id)">{{ t('nv.sl.open') }}</UiButton>
      </div>
      <dl class="sl-facts">
        <div><dt>{{ t('nv.sl.source') }}</dt><dd>{{ srcLabel(it.lead.source) }}</dd></div>
        <div><dt>{{ t('nv.sl.created') }}</dt><dd>{{ dmy(it.lead.created_at, loc.value) }} {{ hm(it.lead.created_at, loc.value) }}</dd></div>
        <div v-if="it.lead.assignee_name"><dt>{{ t('nv.sl.manager') }}</dt><dd>{{ it.lead.assignee_name }}</dd></div>
        <div v-if="it.lead.owner_name"><dt>{{ t('nv.sl.owner') }}</dt><dd>{{ it.lead.owner_name }}</dd></div>
        <div v-if="it.lead.trial_at"><dt>{{ t('nv.sl.trial') }}</dt><dd>{{ dmy(it.lead.trial_at, loc.value) }} {{ hm(it.lead.trial_at, loc.value) }}<template v-if="it.lead.trial_teacher"> · {{ it.lead.trial_teacher }}</template></dd></div>
        <div v-if="it.lead.lost_reason"><dt>{{ t('nv.sl.lost') }}</dt><dd>{{ it.lead.lost_reason }}</dd></div>
      </dl>
      <h4>{{ t('nv.sl.history') }}</h4>
      <p v-if="!it.events.length" class="muted">{{ t('nv.sl.empty') }}</p>
      <ul v-else class="sl-events">
        <li v-for="e in it.events" :key="e.id">
          <UiIcon :name="ICONS[e.kind] ?? 'note'" :size="16" />
          <div>{{ e.text ?? (te(`crm.event.${e.kind}`) ? t(`crm.event.${e.kind}`) : e.kind) }}<span>{{ e.actor_name ?? t('nv.byClient') }} · {{ dmy(e.at, loc.value) }} {{ hm(e.at, loc.value) }}</span><CallRecord v-if="e.meta?.binotel && Number(e.meta?.billsec) > 0" :ext="String(e.meta.binotel)" /></div>
        </li>
      </ul>
    </UiCard>
    <LeadDrawer :lead-id="openId" :pipelines="pipelines" @close="openId = null" @changed="load" @removed="() => { openId = null; load() }" />
  </div>
</template>

<style scoped>
.sl { display: grid; gap: 14px; max-width: 820px }
.sl-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap }
.sl-head h3 { margin: 0 0 6px; font-size: 17px }
.sl-facts { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px 18px; margin: 14px 0 }
.sl-facts dt { font-size: 12px; color: var(--muted) }
.sl-facts dd { margin: 2px 0 0; font-weight: 600 }
h4 { margin: 4px 0 8px; font-size: 14px }
.sl-events { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px }
.sl-events li { display: flex; gap: 10px; align-items: flex-start }
.sl-events li > div { white-space: pre-wrap; word-break: break-word }
.sl-events span { display: block; font-size: 12px; color: var(--muted); margin-top: 2px }
</style>
