<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { stageRenamed } from '@/utils/stages'
import { useRoute } from 'vue-router'
import { UiAvatar, UiButton, UiChip, UiEmptyState, UiIcon, UiSegmented, UiSkeleton } from '@/components/ui'
import InboxThread from '@/components/inbox/InboxThread.vue'
import LinkStudentModal from '@/components/crm/LinkStudentModal.vue'
import { inboxApi, type Channel, type Conversation, type InboxMessage } from '@/api/inbox'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { useRealtime } from '@/composables/useRealtime'
import { relativeTime } from '@/utils/format'
import { formatPhone } from '@/utils/phone'
import type { Locale } from '@/i18n'

const { t, te, locale } = useI18n()
const route = useRoute()
const auth = useAuthStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const canReply = computed(() => auth.can('inbox.reply'))

const list = ref<Conversation[]>([])
const listLoading = ref(true)
const channel = ref<'' | Channel>('')
const unreadOnly = ref(false)
const mine = ref(false)
const q = ref('')
const conv = ref<Conversation | null>(null)
const linkOpen = ref(false)
const linking = ref(false)

const id = computed(() => (route.params.id ? Number(route.params.id) : null))
const totalUnread = computed(() => list.value.reduce((a, c) => a + c.unread, 0))
const chanOptions = computed(() => [
  { value: '' as const, label: t('inbox.all') },
  { value: 'instagram' as const, label: 'Instagram' },
  { value: 'whatsapp' as const, label: 'WhatsApp' },
])
const ch = (c: Conversation) => (c.channel === 'instagram' ? 'ig' : 'wa')
const nameOf = (c: Conversation) => c.student?.full_name ?? c.lead?.full_name ?? c.contact.name ?? (c.contact.username ? `@${c.contact.username}` : c.contact.phone ? formatPhone(c.contact.phone) : t('inbox.unknown'))
const stageLabel = (c: Conversation) => (c.lead?.stage_code && te(`crm.stage.${c.lead.stage_code}`) && !stageRenamed(c.lead.stage_code, c.lead.stage) ? t(`crm.stage.${c.lead.stage_code}`) : c.lead?.stage ?? '')

async function loadList() {
  try {
    list.value = await inboxApi.list({ channel: channel.value, unread: unreadOnly.value, mine: mine.value, q: q.value.trim() || undefined })
  } catch {
    /* toast */
  } finally {
    listLoading.value = false
  }
}
let qTimer: ReturnType<typeof setTimeout> | undefined
watch(q, () => {
  clearTimeout(qTimer)
  qTimer = setTimeout(loadList, 300)
})
watch([channel, unreadOnly, mine], loadList)

function onConv(c: Conversation | null) {
  conv.value = c
  const row = c && list.value.find((x) => x.id === c.id)
  if (row) row.unread = 0
}
function onMessage(m: InboxMessage, cid: number) {
  const row = list.value.find((x) => x.id === cid)
  if (row) {
    row.last_preview = m.text ?? (m.kind === 'audio' ? t('nv.voice.short') : m.kind === 'image' ? t('nv.voice.photo') : t('chats.file'))
    row.last_message_at = m.at
  }
}
onMounted(loadList)

async function linkStudent(studentId: number) {
  const c = conv.value
  if (!c) return
  linking.value = true
  try {
    conv.value = await inboxApi.linkStudent(c.id, studentId)
    toast.ok(t('nv.link.done'))
    linkOpen.value = false
    loadList()
  } finally {
    linking.value = false
  }
}

// Realtime: a new DM refreshes the list (the open dialog pulls its own messages).
let rtTimer: ReturnType<typeof setTimeout> | undefined
useRealtime('inbox.message', () => {
  clearTimeout(rtTimer)
  rtTimer = setTimeout(loadList, 300)
})
useRealtime('realtime.open', (e) => e.reconnect && loadList())
onBeforeUnmount(() => clearTimeout(rtTimer))
</script>

<template>
  <div class="card inbox" :class="{ sel: id !== null, 'no-aside': !conv }">
    <div class="ib-list">
      <div class="hd">
        <div class="ib-title">
          <h2 class="h-display">{{ t('nav.inbox') }}</h2>
          <span v-if="totalUnread" class="badge">{{ totalUnread }}</span>
          <span class="sp" />
          <button type="button" class="tgl sm" :aria-pressed="unreadOnly" @click="unreadOnly = !unreadOnly">{{ t('inbox.unread') }}</button>
          <button type="button" class="tgl sm" :aria-pressed="mine" @click="mine = !mine">{{ t('inbox.mine') }}</button>
        </div>
        <label class="search ib-search"><UiIcon name="search" :size="16" /><input v-model="q" type="search" :placeholder="t('inbox.searchPh')" :aria-label="t('top.search')" /></label>
        <UiSegmented v-model="channel" :options="chanOptions" :label="t('inbox.channel')" size="sm" block />
      </div>
      <div class="items" role="list">
        <template v-if="listLoading"><div v-for="i in 5" :key="i" class="dlg"><UiSkeleton circle width="40px" height="40px" /><div class="grow"><UiSkeleton :lines="2" /></div></div></template>
        <RouterLink v-for="c in list" v-else :key="c.id" :to="`/inbox/${c.id}`" class="dlg" :class="{ on: c.id === id, closed: c.status === 'closed' }" role="listitem">
          <UiAvatar :name="nameOf(c)" :channel="ch(c)" />
          <div class="grow">
            <div class="l1"><b>{{ nameOf(c) }}</b><time>{{ c.last_message_at ? relativeTime(c.last_message_at, loc) : '' }}</time></div>
            <div class="l2">
              <p>{{ c.last_preview ?? '' }}</p>
              <span v-if="c.lead?.stage_code === 'new'" class="chip info xs">{{ stageLabel(c) }}</span>
              <span v-if="c.unread" class="badge">{{ c.unread }}</span>
            </div>
          </div>
        </RouterLink>
        <UiEmptyState v-if="!listLoading && !list.length" icon="inbox" :title="t('inbox.empty')" />
      </div>
    </div>

    <InboxThread :id="id" @conv="onConv" @message="onMessage" @changed="loadList" />

    <aside v-if="conv" class="ib-lead">
      <div style="display: flex; gap: 12px; align-items: center">
        <UiAvatar :name="nameOf(conv)" size="lg" />
        <div><b style="font-size: 15px">{{ nameOf(conv) }}</b><div v-if="conv.lead" class="muted" style="font-size: 12.5px">{{ t('crm.leadN', { n: conv.lead.id }) }}</div><div v-else-if="conv.student" class="muted" style="font-size: 12.5px">{{ t('nv.link.student') }}</div></div>
      </div>
      <div style="display: grid; gap: 8px; margin-top: 14px">
        <UiButton v-if="conv.lead && auth.can('crm.view')" variant="primary" block icon="crm" :to="{ path: '/crm', query: { lead: conv.lead.id } }">{{ t('inbox.openLead') }}</UiButton>
        <UiButton v-if="conv.contact.student_id && auth.can('students.view')" block icon="user" :to="{ name: 'student', params: { id: conv.contact.student_id } }">{{ t('crm.openStudent') }}</UiButton>
        <UiButton v-if="!conv.contact.student_id && canReply && auth.can('students.view')" block icon="user" @click="linkOpen = true">{{ t('nv.link.btn') }}</UiButton>
      </div>
      <h4>{{ t('crm.data') }}</h4>
      <dl class="kv">
        <dt>{{ t('crm.sourceLabel') }}</dt>
        <dd style="display: flex; gap: 6px; align-items: center"><span class="srcico" :class="ch(conv)" style="width: 18px; height: 18px"><svg style="width: 12px; height: 12px"><use :href="`#i-${ch(conv)}`" /></svg></span>{{ conv.channel === 'instagram' ? 'Instagram' : 'WhatsApp' }}</dd>
        <template v-if="conv.contact.phone"><dt>{{ t('students.form.phone') }}</dt><dd>{{ formatPhone(conv.contact.phone) }}</dd></template>
        <template v-if="conv.lead"><dt>{{ t('crm.stageLabel') }}</dt><dd>{{ stageLabel(conv) }}</dd></template>
        <dt>{{ t('branch.label') }}</dt><dd>{{ conv.branch_id ? refs.branchName(conv.branch_id) : '—' }}</dd>
        <dt>{{ t('students.col.status') }}</dt><dd><UiChip :tone="conv.status === 'open' ? 'ok' : undefined" small>{{ t(`inbox.status.${conv.status}`) }}</UiChip></dd>
      </dl>
    </aside>
  </div>
  <LinkStudentModal v-model:open="linkOpen" :busy="linking" @confirm="linkStudent" />
</template>
