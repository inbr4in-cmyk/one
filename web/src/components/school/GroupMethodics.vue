<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiChip, UiSegmented, UiSkeleton } from '@/components/ui'
import { academicsApi, type Methodics } from '@/api/academics'
import { useAuthStore } from '@/stores/auth'
import { dayLabel, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Методика» of a group: the held lessons with the plan lesson picked and the teacher's description;
 * a lesson not by the plan is marked and its description tells why (owner, 05.12.2026). */
const props = defineProps<{ groupId: number }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const auth = useAuthStore()
const data = ref<Methodics | null>(null)
const only = ref<'all' | 'off'>('all')
const all = ref(false)
watch(() => props.groupId, async (id) => {
  data.value = null
  data.value = await academicsApi.methodics(id).catch(() => ({ total: 0, done: 0, off_plan: 0, items: [] }))
}, { immediate: true })
const filters = computed(() => [{ value: 'all' as const, label: t('nv.dec5.all') }, { value: 'off' as const, label: t('nv.dec5.offN', { n: data.value?.off_plan ?? 0 }) }])
const rows = computed(() => (data.value?.items ?? []).filter((x) => only.value === 'all' || x.off_plan))
const shown = computed(() => (all.value ? rows.value : rows.value.slice(0, 8)))
</script>

<template>
  <UiCard :title="t('nv.dec5.methodics')" icon="level">
    <template v-if="data?.total" #actions><b class="num">{{ data.done }} / {{ data.total }}</b></template>
    <UiSkeleton v-if="!data" :lines="3" />
    <template v-else>
      <div v-if="data.total" class="gm-bar" role="progressbar" :aria-valuenow="data.done" :aria-valuemax="data.total"><i :style="{ width: `${Math.round((data.done / data.total) * 100)}%` }" /></div>
      <UiSegmented v-if="data.off_plan" v-model="only" :options="filters" :label="t('nv.dec5.methodics')" size="sm" style="margin-bottom: 8px" />
      <component :is="auth.can('attendance.view') ? 'RouterLink' : 'div'" v-for="x in shown" :key="x.lesson_id" :to="`/attendance/${x.lesson_id}`" class="list-row gm-row" :class="{ off: x.off_plan }">
        <div class="grow">
          <b>{{ x.plan_title ?? (data.total ? t('nv.dec5.noPick') : x.note || t('nv.dec4.held')) }}</b>
          <span class="num">{{ dayLabel(x.at, loc) }} · {{ hm(x.at, loc) }} · {{ x.teacher }}<template v-if="x.plan_no"> · {{ t('nv.plan.lessonNo', { n: x.plan_no }) }}</template></span>
          <p v-if="x.note && (x.plan_title || data.total)" class="gm-note">{{ x.note }}</p>
          <p v-if="x.off_plan && x.expected" class="gm-exp">{{ t('nv.dec5.expected', { x: x.expected }) }}</p>
        </div>
        <UiChip v-if="x.off_plan" tone="red" small>{{ t('nv.dec5.off') }}</UiChip>
      </component>
      <p v-if="!rows.length" class="muted m0">{{ t('nv.dec5.none') }}</p>
      <button v-if="rows.length > 8" type="button" class="linkbtn" @click="all = !all">{{ all ? t('common.hide') : t('nv.dec5.more', { n: rows.length - 8 }) }}</button>
    </template>
  </UiCard>
</template>

<style scoped>
.gm-bar { height: 6px; border-radius: 6px; background: var(--navy-50); overflow: hidden; margin-bottom: 12px }
.gm-bar i { display: block; height: 100%; background: var(--navy); border-radius: 6px }
.gm-row { align-items: flex-start; color: inherit; text-decoration: none }
.gm-row.off { border-left: 3px solid var(--red); padding-left: 10px }
.gm-note { margin: 4px 0 0; font-size: 13.5px; color: var(--ink); overflow-wrap: anywhere; white-space: pre-line }
.gm-exp { margin: 2px 0 0; font-size: 12.5px; color: var(--muted) }
</style>
