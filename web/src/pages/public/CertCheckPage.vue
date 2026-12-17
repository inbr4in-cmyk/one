<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import BrandLogo from '@/components/layout/BrandLogo.vue'
import { UiIcon, UiSegmented, UiSkeleton } from '@/components/ui'
import { certApi, type CertCheck } from '@/api/certificates'
import { useUiStore } from '@/stores/ui'
import type { Locale } from '@/i18n'

/** The page behind the QR on a certificate: is it real (no scores, no contacts). */
const { t } = useI18n()
const route = useRoute()
const ui = useUiStore()
const c = ref<CertCheck | null>(null)
const missing = ref(false)
const langs = computed<{ value: Locale; label: string }[]>(() => [{ value: 'ru', label: t('lang.ru') }, { value: 'kk', label: t('lang.kk') }])
onMounted(async () => {
  try {
    c.value = await certApi.check(String(route.params.token ?? ''))
  } catch {
    missing.value = true
  }
})
</script>

<template>
  <div class="pt">
    <header class="pt-top">
      <BrandLogo :size="34" :tagline="false" />
      <span class="sp" />
      <UiSegmented v-model="ui.locale" :options="langs" :label="t('user.language')" size="sm" />
    </header>
    <main class="pt-main">
      <section v-if="missing" class="card pt-card pt-center">
        <UiIcon name="certificate" :size="40" class="pt-big-ico" />
        <h1>{{ t('nv.cert.notFound') }}</h1>
      </section>
      <section v-else-if="!c" class="card pt-card"><UiSkeleton :lines="5" /></section>
      <section v-else class="card pt-card" data-testid="cert-check">
        <div class="cc-state" :class="c.valid ? 'ok' : 'bad'">
          <UiIcon :name="c.valid ? 'ok' : 'x'" :size="24" />
          <b>{{ c.valid ? t('nv.cert.valid') : t('nv.cert.invalid') }}</b>
        </div>
        <h1>{{ c.student_name }}</h1>
        <p class="cc-level"><span class="cc-code">{{ c.level_code }}</span>{{ c.level_name }}</p>
        <dl class="cc-dl">
          <div><dt>{{ t('nv.cert.testDate') }}</dt><dd>{{ c.test_date }}</dd></div>
          <div><dt>{{ t('nv.cert.issueDate') }}</dt><dd>{{ c.issue_date }}</dd></div>
          <div v-if="c.branch_name"><dt>{{ t('nv.cert.branch') }}</dt><dd>{{ c.school }} · {{ c.branch_name }}</dd></div>
        </dl>
      </section>
    </main>
  </div>
</template>

<style scoped>
.cc-state { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 12px; font-size: 15px }
.cc-state.ok { background: color-mix(in srgb, var(--ok) 14%, transparent); color: var(--ok) }
.cc-state.bad { background: color-mix(in srgb, var(--red) 14%, transparent); color: var(--red-ink) }
.cc-level { display: flex; align-items: center; gap: 10px; margin: 0; font-weight: 600 }
.cc-code { background: var(--red); color: #fff; border-radius: 999px; padding: 2px 12px; font-size: 13px }
.cc-dl { display: grid; gap: 8px; margin: 0 }
.cc-dl div { display: flex; justify-content: space-between; gap: 12px; border-top: 1px solid var(--line); padding-top: 8px }
.cc-dl dt { color: var(--muted) }
.cc-dl dd { margin: 0; font-weight: 600; text-align: right }
</style>
