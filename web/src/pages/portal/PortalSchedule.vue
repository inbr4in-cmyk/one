<script setup lang="ts">
import { nowMs } from '@/utils/clock'
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiChip, UiEmptyState, UiSkeleton } from '@/components/ui'
import { portalApi, type PortalLesson } from '@/api/portal'
import { usePortalStore } from '@/stores/portal'
import { addDays, dayLabel, hm, isoDate, weekStart, schoolNow, toSchool } from '@/utils/dates'
import type { Locale } from '@/i18n'

const DAYS = 14
const { t, locale } = useI18n()
const portal = usePortalStore()
const loc = computed(() => locale.value as Locale)
const start = ref(weekStart(schoolNow()))
const lessons = ref<PortalLesson[] | null>(null)

watch([() => portal.child?.id, start], async ([id]) => {
  lessons.value = null
  if (!id) return
  const p = { start: isoDate(start.value), days: DAYS }
  // the Speaking Club of the branch is open to everyone: shown beside the student's own lessons
  const [own, clubs] = await Promise.all([portalApi.schedule(id, p).catch(() => []), portalApi.clubs(id, p).catch(() => [])])
  const mine = new Set(own.map((l) => l.id))
  lessons.value = [...own, ...clubs.filter((c) => !mine.has(c.id))].sort((a, b) => a.starts_at.localeCompare(b.starts_at))
}, { immediate: true })

const days = computed(() => {
  const m = new Map<string, PortalLesson[]>()
  for (const l of lessons.value ?? []) {
    const k = isoDate(toSchool(l.starts_at))
    m.set(k, [...(m.get(k) ?? []), l])
  }
  return [...m]
})
const today = isoDate(schoolNow())
const range = computed(() => `${dayLabel(start.value, loc.value, { day: 'numeric', month: 'short' })} — ${dayLabel(addDays(start.value, DAYS - 1), loc.value, { day: 'numeric', month: 'short' })}`)
const isPast = (l: PortalLesson) => new Date(l.ends_at).getTime() < nowMs()
</script>

<template>
  <div class="ph"><div><h1>{{ t('portal.nav.schedule') }}</h1><p>{{ range }}</p></div></div>
  <div class="toolbar">
    <div class="period">
      <button type="button" class="btn sm tgl" :aria-label="t('common.prev')" @click="start = addDays(start, -DAYS)"><svg class="ico flip-ico" aria-hidden="true"><use href="#i-arrow" /></svg></button>
      <button type="button" class="btn sm tgl" @click="start = weekStart(schoolNow())">{{ t('portal.thisWeek') }}</button>
      <button type="button" class="btn sm tgl" :aria-label="t('common.next')" @click="start = addDays(start, DAYS)"><svg class="ico" aria-hidden="true"><use href="#i-arrow" /></svg></button>
    </div>
  </div>
  <UiCard>
    <UiSkeleton v-if="!lessons" :lines="6" />
    <UiEmptyState v-else-if="!days.length" icon="cal" :title="t('portal.noLessonsRange')" />
    <template v-for="[d, list] in days" :key="d">
      <div class="p-day">{{ d === today ? t('portal.today') : dayLabel(`${d}T12:00:00`, loc, { weekday: 'long', day: 'numeric', month: 'long' }) }}</div>
      <div v-for="l in list" :key="l.id" class="p-lesson" :class="{ cancelled: l.status === 'cancelled', club: l.club }" :style="isPast(l) && l.status !== 'cancelled' ? 'opacity:.72' : undefined">
        <div class="p-when"><b>{{ hm(l.starts_at, loc) }}</b><span>{{ hm(l.ends_at, loc) }}</span></div>
        <div class="grow">
          <b>{{ l.group || t('portal.individual') }}</b>
          <span>{{ [l.teacher, l.room].filter(Boolean).join(' · ') }}<template v-if="l.topic"> · {{ l.topic }}</template></span>
          <span v-if="l.cancel_reason" class="redc" style="display: block">{{ l.cancel_reason }}</span>
        </div>
        <UiChip v-if="l.club" tone="info" small>{{ t('nv.sch.club') }}</UiChip>
        <UiChip v-if="l.status === 'cancelled'" tone="red" small>{{ t('portal.cancelled') }}</UiChip>
        <UiChip v-else-if="l.status === 'done'" tone="ok" small>{{ t('portal.held') }}</UiChip>
      </div>
    </template>
  </UiCard>
</template>
