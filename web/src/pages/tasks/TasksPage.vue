<script setup lang="ts">
import { kept } from '@/utils/kept'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { UiButton, UiCard, UiChip, UiEmptyState, UiIcon, UiPager, UiSelect, UiSkeleton, UiTabs } from '@/components/ui'
import TaskDrawer from '@/components/ops/TaskDrawer.vue'
import SupportAskModal from '@/components/ops/SupportAskModal.vue'
import { STATUS_TONE } from '@/components/ops/taskMeta'
import { tasksApi, type Task, type TaskStatus, type TaskKind } from '@/api/tasks'
import { useAuthStore } from '@/stores/auth'
import TasksSwitch from '@/components/layout/TasksSwitch.vue'
import { useBranchStore } from '@/stores/branch'
import { useCountersStore } from '@/stores/counters'
import { useRefsStore } from '@/stores/refs'
import { relativeTime } from '@/utils/format'
import { dayLabel, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

const LIMIT = 30
const { t, locale } = useI18n()
const auth = useAuthStore()
const branch = useBranchStore()
const counters = useCountersStore()
const refs = useRefsStore()
const router = useRouter()
const loc = computed(() => locale.value as Locale)

type Box = 'mine' | 'created' | 'all' | 'support'
const f = kept('tasks.f', () => ({ box: 'mine' as Box, status: '' as TaskStatus | '', kind: '' as TaskKind | '', overdue: false, sort: 'new' as 'new' | 'due', user: '' as number | '', role: '', offset: 0 }))
const rows = ref<Task[]>([])
const total = ref(0)
const loading = ref(true)
const drawer = ref(false)
const askOpen = ref(false)
let seq = 0

const boxes = computed(() => [
  { value: 'mine' as const, label: t('tasks.box.mine') },
  ...(auth.can('tasks.create') ? [{ value: 'created' as const, label: t('tasks.box.created') }] : []),
  ...(auth.can('tasks.view', 'branch') ? [{ value: 'all' as const, label: t('tasks.box.all') }] : []),
  { value: 'support' as const, label: t('nv.sup.tab') },
])
const kindOptions = computed(() => [{ value: '' as const, label: t('nv.tasks.anyKind') }, ...(['leave', 'absence', 'support', 'trial', 'debt', 'freeze', 'kaspi', 'feedback', 'lesson', 'other'] as const).map((k) => ({ value: k, label: t(`nv.tasks.k.${k}`) }))])
const statusOptions = computed(() => [{ value: '' as const, label: f.box === 'all' || f.box === 'support' ? t('tasks.anyStatus') : t('tasks.openOnly') },
  ...(['new', 'in_progress', 'review', 'done', 'cancelled'] as const).map((s) => ({ value: s, label: t(`tasks.status.${s}`) }))])

async function load() {
  const my = ++seq
  loading.value = true
  try {
    const sup = f.box === 'support'
    const page = await tasksApi.list({ box: sup ? 'all' : (f.box as 'mine' | 'created' | 'all'), status: f.status, kind: sup ? 'support' : f.kind ?? '', overdue: f.overdue, sort: f.sort ?? 'new', branch_id: f.box === 'all' || sup ? branch.filterId : null, user_id: f.user || null, role: f.role || '', limit: LIMIT, offset: f.offset })
    if (my !== seq) return
    rows.value = page.items
    total.value = page.total
  } catch {
    if (my === seq) rows.value = []
  } finally {
    if (my === seq) loading.value = false
  }
}
watch(() => [f.box, f.status, f.kind, f.overdue, f.sort, f.user, f.role, branch.filterId], () => (f.offset === 0 ? load() : (f.offset = 0)))
watch(() => f.offset, load)
onMounted(() => {
  load()
  if (others.value) refs.loadStaff()
})
// Owner, 22.12.2026: whoever sees other people's tasks filters them by role and by employee
const others = computed(() => auth.can('tasks.view', 'branch'))
const roleOptions = computed(() => {
  const m = new Map<string, string>()
  for (const x of refs.staff) for (const c of x.roles) if (!m.has(c)) m.set(c, x.role_names?.[c] ?? c)
  return [{ value: '', label: t('nv.tasks.anyRole') }, ...[...m].sort((a, b) => a[1].localeCompare(b[1])).map(([value, label]) => ({ value, label }))]
})
const userOptions = computed(() => [{ value: '' as const, label: t('nv.tasks.anyPerson') },
  ...refs.staff.filter((x) => !f.role || x.roles.includes(f.role)).map((x) => ({ value: x.id, label: x.full_name }))])

const sortOptions = computed(() => [{ value: 'new' as const, label: t('nv.tasks.sortNew') }, { value: 'due' as const, label: t('nv.tasks.sortDue') }])
/** By date: the tasks of one day under one heading («Сегодня», «Вчера», the date). By deadline: one plain list. */
const days = computed(() => {
  const out: { day: string; items: Task[] }[] = []
  for (const x of rows.value) {
    const day = f.sort === 'due' ? '' : dayLabel(x.created_at, loc.value)
    const last = out[out.length - 1]
    if (last && last.day === day) last.items.push(x)
    else out.push({ day, items: [x] })
  }
  return out
})
const dueText = (x: Task) => (x.due_at ? `${dayLabel(x.due_at, loc.value)}, ${hm(x.due_at, loc.value)}` : t('tasks.noDue'))
function created(x: Task) {
  counters.refresh()
  router.push(`/tasks/${x.id}`)
}
</script>

<template>
  <TasksSwitch at="tasks" />
  <div class="ph">
    <div><h1>{{ t('nav.tasks') }}</h1><p>{{ t('tasks.subtitle') }}</p></div>
    <span class="sp" />
    <UiButton icon="plus" data-testid="support-ask" @click="askOpen = true">{{ t('nv.sup.ask') }}</UiButton>
    <UiButton v-if="auth.can('tasks.create')" variant="primary" icon="plus" @click="drawer = true">{{ t('tasks.new') }}</UiButton>
  </div>

  <UiTabs v-model="f.box" :items="boxes" :label="t('nav.tasks')" />
  <div class="toolbar">
    <UiSelect v-model="f.status" :options="statusOptions" :label="t('tasks.statusLabel')" />
    <UiSelect v-model="f.kind" :options="kindOptions" :label="t('nv.tasks.kind')" data-testid="tasks-kind" />
    <UiSelect v-if="others" v-model="f.role" :options="roleOptions" :label="t('nv.tasks.role')" data-testid="tasks-role" />
    <UiSelect v-if="others" v-model="f.user" :options="userOptions" :label="t('nv.tasks.person')" data-testid="tasks-user" />
    <UiSelect v-model="f.sort" :options="sortOptions" :label="t('nv.tasks.sort')" data-testid="tasks-sort" />
    <button type="button" class="tgl" :aria-pressed="f.overdue" @click="f.overdue = !f.overdue"><UiIcon name="clock" :size="16" />{{ t('tasks.overdueOnly') }}</button>
  </div>

  <UiCard flush>
    <div v-if="loading && !rows.length" class="card-pad"><UiSkeleton :lines="5" /></div>
    <div v-else-if="rows.length" class="lr-list task-list">
      <template v-for="d in days" :key="d.day">
        <div v-if="d.day" class="task-day"><span>{{ d.day }}</span><i>{{ d.items.length }}</i></div>
        <RouterLink v-for="x in d.items" :key="x.id" :to="`/tasks/${x.id}`" class="list-row task-row" :class="{ overdue: x.overdue, done: x.status === 'done' || x.status === 'cancelled' }">
          <span class="prio" :class="x.priority" :title="t(`tasks.priority.${x.priority}`)" />
          <div class="grow">
            <b>{{ x.title }}</b>
            <span>
              {{ x.assignees.map((a) => a.full_name).join(', ') }}
              <template v-if="f.box === 'mine' && x.creator_name"> · {{ t('tasks.from', { name: x.creator_name }) }}</template>
              <template v-if="x.kind && x.kind !== 'other'"> · {{ t(`nv.tasks.k.${x.kind}`) }}</template>
              <template v-if="x.comments"> · <UiIcon name="chat" :size="14" /> {{ x.comments }}</template>
              <template v-if="x.recurrence"> · {{ t(`tasks.${x.recurrence}`) }}</template>
            </span>
          </div>
          <div class="task-side">
            <UiChip :tone="STATUS_TONE[x.status]" small>{{ t(`tasks.status.${x.status}`) }}</UiChip>
            <span class="due num" :class="{ redc: x.overdue }"><UiIcon :name="x.overdue ? 'alert' : 'clock'" :size="14" />{{ x.overdue ? t('tasks.overdue', { when: relativeTime(x.due_at!, loc) }) : dueText(x) }}</span>
          </div>
        </RouterLink>
      </template>
    </div>
    <UiEmptyState v-else icon="task" :title="f.overdue ? t('tasks.noOverdue') : t('tasks.empty')" />
    <UiPager v-model="f.offset" :total="total" :limit="LIMIT" />
  </UiCard>

  <TaskDrawer v-model:open="drawer" @saved="created" />
  <SupportAskModal v-model:open="askOpen" @saved="created" />
</template>
