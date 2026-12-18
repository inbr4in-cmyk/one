<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiIcon } from '@/components/ui'
import type { LearningMapData, MapCert } from '@/api/school'
import { download } from '@/api/http'
import { dayLabel } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** The student's way through the courses as a road: passed stops, the one he is at now with how far he is, the stops
 *  ahead with the dates he is expected to reach them (owner, 04.12.2026). */
const props = defineProps<{ data: LearningMapData; portal?: boolean }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const when = (d: string | null) => (d ? dayLabel(`${d}T12:00:00`, loc.value, { month: 'long', year: 'numeric' }) : '')
const current = computed(() => props.data.levels.find((x) => x.state === 'current') ?? null)
const pct = (done: number, all: number) => (all ? Math.min(100, Math.round((done / all) * 100)) : 0)
const busy = ref(0)
async function pdf(c: MapCert) {
  busy.value = c.id
  try {
    await download(props.portal ? `/portal/certificates/${c.id}/pdf` : `/certificates/${c.id}/pdf`, `Certificate_${c.id}.pdf`)
  } finally {
    busy.value = 0
  }
}
const stage = computed(() => (current.value ? props.data.levels.indexOf(current.value) + 1 : 0))
</script>

<template>
  <div class="lm">
    <div v-if="current" class="lm-top">
      <div class="lm-ring" :style="{ '--p': data.percent }" role="img" :aria-label="t('nv.sch.map.whole', { p: data.percent })"><b>{{ data.percent }}%</b></div>
      <div class="lm-now">
        <span>{{ t('nv.sch.map.stage', { n: stage, all: data.levels.length }) }}</span>
        <b>{{ current.name }}</b>
        <span v-if="data.finish_on">{{ t('nv.sch.map.finishAll', { d: when(data.finish_on) }) }}</span>
      </div>
    </div>
    <ol class="lm-road">
      <li v-for="(x, i) in data.levels" :key="x.id" :class="x.state" :style="{ '--c': x.color }">
        <div class="lm-dot" aria-hidden="true"><UiIcon v-if="x.state === 'done'" name="check" :size="16" /><span v-else>{{ i + 1 }}</span></div>
        <div class="lm-stop">
          <div class="lm-h">
            <b>{{ x.name }}</b>
            <span v-if="x.state === 'done'" class="lm-tag ok">{{ t('nv.sch.map.done') }}<template v-if="x.ended_on"> · {{ x.ended_on.split('-').reverse().join('.') }}</template></span>
            <span v-else-if="x.state === 'current'" class="lm-tag now">{{ t('nv.sch.map.now') }}</span>
          </div>
          <template v-if="x.state === 'current'">
            <div class="lm-bar" role="progressbar" :aria-valuenow="pct(x.lessons_done, x.lessons)" aria-valuemin="0" aria-valuemax="100"><i :style="{ width: `${pct(x.lessons_done, x.lessons)}%` }" /></div>
            <span class="lm-sub">{{ t('nv.sch.map.lessons', { done: x.lessons_done, all: x.lessons }) }}<template v-if="x.group"> · {{ x.group }}</template></span>
            <span v-if="x.finish_on" class="lm-sub">{{ t('nv.sch.map.finish', { d: when(x.finish_on) }) }}</span>
          </template>
          <span v-else-if="x.state === 'next'" class="lm-sub">{{ t('nv.sch.map.lessonsAll', { n: x.lessons }) }}<template v-if="x.finish_on"> · {{ t('nv.sch.map.until', { d: when(x.finish_on) }) }}</template></span>
          <div v-if="x.certificate" class="lm-cert" data-testid="map-cert">
            <a :href="x.certificate.verify_url" target="_blank" rel="noopener" class="lm-qr" :aria-label="t('nv.sch.map.check')"><img :src="x.certificate.qr" alt="QR" width="76" height="76" /></a>
            <div class="lm-cert-b">
              <b><UiIcon name="certificate" :size="16" />{{ x.certificate.issue_date ? t('nv.sch.map.certFrom', { d: x.certificate.issue_date }) : t('nv.sch.map.cert') }}<template v-if="x.certificate.level_code"> · {{ x.certificate.level_code }}</template></b>
              <span v-if="x.certificate.test_date" class="lm-sub">{{ t('nv.sch.map.certTest', { d: x.certificate.test_date, s: x.certificate.score ?? '—', m: x.certificate.max_score ?? '—' }) }}</span>
              <div><UiButton size="sm" icon="dl" :loading="busy === x.certificate.id" @click="pdf(x.certificate)">{{ t('nv.sch.map.pdf') }}</UiButton></div>
            </div>
          </div>
        </div>
      </li>
      <li class="lm-end" :class="{ next: true }">
        <div class="lm-dot flag" aria-hidden="true"><UiIcon name="flag" :size="16" /></div>
        <div class="lm-stop"><div class="lm-h"><b>{{ t('nv.sch.map.goal') }}</b></div><span v-if="data.finish_on" class="lm-sub">{{ when(data.finish_on) }}</span></div>
      </li>
    </ol>
  </div>
</template>

<style scoped>
.lm { display: grid; gap: 18px }
.lm-top { display: flex; align-items: center; gap: 16px; padding: 16px; border-radius: 16px; color: #fff; background: radial-gradient(120% 160% at 100% 0%, var(--navy-600), var(--navy) 60%) }
.lm-ring { --p: 0; flex: none; width: 72px; height: 72px; border-radius: 50%; display: grid; place-items: center;
  background: radial-gradient(closest-side, var(--navy) 76%, transparent 78%), conic-gradient(var(--red) calc(var(--p) * 1%), rgba(255,255,255,.22) 0) }
.lm-ring b { font-family: var(--font-display); font-size: 15px }
.lm-now { display: grid; gap: 2px; min-width: 0 }
.lm-now span { font-size: 12.5px; opacity: .8 }
.lm-now b { font-family: var(--font-display); font-size: 20px; letter-spacing: -.01em }
.lm-road { list-style: none; margin: 0; padding: 0; display: grid }
.lm-road li { position: relative; display: flex; gap: 14px; padding-bottom: 18px }
.lm-road li:last-child { padding-bottom: 0 }
.lm-road li::before { content: ''; position: absolute; left: 17px; top: 36px; bottom: 0; width: 3px; border-radius: 2px; background: var(--line) }
.lm-road li.done::before { background: var(--ok) }
.lm-road li.current::before { background: linear-gradient(var(--c, var(--navy-600)), var(--line)) }
.lm-road li:last-child::before { display: none }
.lm-dot { flex: none; width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center; font-weight: 700; font-size: 14px; background: var(--surface); border: 2px solid var(--line); color: var(--muted); z-index: 1 }
.done .lm-dot { background: var(--ok); border-color: var(--ok); color: #fff }
.current .lm-dot { background: var(--c, var(--navy-600)); border-color: var(--c, var(--navy-600)); color: #fff; box-shadow: 0 0 0 5px color-mix(in srgb, var(--c, var(--navy-600)) 22%, transparent) }
.lm-dot.flag { border-style: dashed; color: var(--red-ink) }
.lm-stop { flex: 1; min-width: 0; display: grid; gap: 5px; padding: 6px 0 }
.current .lm-stop { padding: 12px 14px; border: 1px solid var(--line); border-radius: 14px; background: var(--surface); box-shadow: var(--shadow) }
.lm-h { display: flex; align-items: center; gap: 8px; flex-wrap: wrap }
.lm-h b { font-size: 15px }
.next .lm-h b { color: var(--muted) }
.lm-tag { font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: 999px }
.lm-tag.ok { background: var(--ok-bg); color: var(--ok) }
.lm-tag.now { background: var(--red-100); color: var(--red-ink) }
.lm-sub { font-size: 12.5px; color: var(--muted) }
.lm-cert { display: flex; gap: 12px; align-items: center; padding: 10px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); margin-top: 4px }
.lm-qr { flex: none; display: block; line-height: 0; background: #fff; border-radius: 8px; padding: 2px }
.lm-qr img { width: 76px; height: 76px }
.lm-cert-b { display: grid; gap: 4px; min-width: 0 }
.lm-cert-b b { display: flex; align-items: center; gap: 6px; font-size: 14px; color: var(--ok) }
.lm-bar { height: 8px; border-radius: 999px; background: var(--navy-100); overflow: hidden }
.lm-bar i { display: block; height: 100%; border-radius: 999px; background: var(--c, var(--navy-600)) }
</style>
