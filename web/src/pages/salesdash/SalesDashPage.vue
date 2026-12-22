<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiInput, UiModal, UiSkeleton, UiTextarea } from '@/components/ui'
import MdTable from '@/components/methodist/MdTable.vue'
import { salesDashApi, type SalesDash } from '@/api/salesdash'
import type { MdCard, MdRow } from '@/api/methodist'
import { tasksApi } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { isoDate, schoolIso, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'

/** A sales manager's dashboard (owner, 18.12.2026): only his own tasks, like the branch admin's task block.
 *  `teacher` (owner, 22.12.2026): + his students with 3+ absences this month and this month's feedback to parents. */
const props = defineProps<{ teacher?: boolean }>()
const { t } = useI18n()
const router = useRouter()
const toast = useToastStore()
const data = ref<SalesDash | null>(null)
const loading = ref(false)
const pick = ref('overdue')
const busy = ref(false)
const taskRow = ref<MdRow | null>(null)
const tf = reactive({ due: '', result: '' })
const EMPTY = { title: '', cols: [], rows: [] }

async function load() {
  loading.value = true
  try {
    data.value = await (props.teacher ? salesDashApi.teacher() : salesDashApi.get())
    if (!data.value.lists[pick.value]?.rows.length) pick.value = ['overdue', 'today', 'absent', 'feedback', 'nodate', 'later', 'done'].find((k) => data.value!.lists[k]?.rows.length) ?? 'overdue'
  } catch {
    data.value ??= { cards: [], lists: {}, counts: {} }
  } finally {
    loading.value = false
  }
}
onMounted(load)
const tone = (c: MdCard['color']) => ({ green: 'ok', yellow: 'warn', red: 'red' })[c]
const list = computed(() => data.value?.lists[pick.value] ?? EMPTY)
function onRow(r: MdRow) {
  if (r._task) {
    tf.due = isoDate(schoolNow())
    tf.result = ''
    taskRow.value = r
  } else if (r._open) router.push(String(r._open))
}
const taskOpen = computed({ get: () => !!taskRow.value, set: (v) => { if (!v) taskRow.value = null } })
async function run(fn: () => Promise<unknown>) {
  busy.value = true
  try {
    await fn()
    taskRow.value = null
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
const moveTask = () => run(async () => {
  const id = taskRow.value!._id!
  await tasksApi.patch(id, { due_at: schoolIso(tf.due, '18:00') })
  if (tf.result.trim()) await tasksApi.comment(id, tf.result.trim())
})
const closeTask = () => run(() => tasksApi.patch(taskRow.value!._id!, { status: 'done', result: tf.result.trim() }))
</script>

<template>
  <div class="toolbar">
    <h1 class="h-display m0">{{ t('nv.sd.title') }}</h1>
    <span class="sp" />
    <UiButton icon="history" :loading="loading" @click="load">{{ t('nv.md.refresh') }}</UiButton>
  </div>
  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <template v-else>
    <div class="md-cards" :class="{ dim: loading }" data-testid="sd-cards">
      <button v-for="c in data.cards" :key="c.key" type="button" class="md-card" :class="[tone(c.color), { on: pick === c.list }]" :data-testid="`sd-card-${c.key}`" @click="pick = c.list">
        <span class="md-ct">{{ c.title }}</span>
        <b class="md-cv num">{{ c.value }}</b>
        <span class="md-cs">{{ c.sub }}</span>
      </button>
    </div>
    <UiCard :title="list.title">
      <p v-if="!list.rows.length" class="muted m0">{{ t('nv.sd.empty') }}</p>
      <MdTable v-else :list="list" :limit="50" @row="onRow" />
    </UiCard>
  </template>

  <UiModal v-model:open="taskOpen" :title="taskRow ? String(taskRow.title ?? '') : ''">
    <div class="stack">
      <UiInput v-model="tf.due" type="date" :label="t('nv.adm.newDue')" />
      <UiTextarea v-model="tf.result" :label="t('nv.adm.taskComment')" :maxlength="4000" />
      <div class="row-end">
        <UiButton variant="ghost" @click="router.push(String(taskRow?._open ?? taskRow?._link))">{{ t('nv.adm.openTask') }}</UiButton>
        <UiButton :loading="busy" :disabled="!tf.due" @click="moveTask">{{ t('nv.adm.move') }}</UiButton>
        <UiButton variant="primary" :loading="busy" :disabled="!tf.result.trim()" @click="closeTask">{{ t('nv.adm.close') }}</UiButton>
      </div>
    </div>
  </UiModal>
</template>

<style scoped>
.md-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 10px; margin: 14px 0 16px }
.md-cards.dim { opacity: .6 }
.md-card { display: grid; gap: 2px; text-align: left; background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--ok);
  border-radius: 12px; padding: 12px 14px; cursor: pointer; font: inherit; color: var(--ink) }
.md-card:hover, .md-card.on { background: var(--navy-50) }
.md-card.warn { border-left-color: var(--warn) }
.md-card.red { border-left-color: var(--red) }
.md-card.red .md-cv { color: var(--red) }
.md-ct { font-size: 12.5px; color: var(--muted); font-weight: 600 }
.md-cv { font-size: 26px; font-family: var(--font-display) }
.md-cs { font-size: 12px; color: var(--muted) }
.row-end { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap }
@media (max-width: 560px) { .md-cards { grid-template-columns: 1fr 1fr } }
</style>
