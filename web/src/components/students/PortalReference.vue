<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiChip, UiInput, UiPrompt, UiSkeleton } from '@/components/ui'
import { refsApi, type PortalRef, type PortalRefPage } from '@/api/references'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Cabinet → «Справка об обучении»: a preview (not downloadable before it is signed), asking for one, the signed scans. */
const props = defineProps<{ studentId: number }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const page = ref<PortalRefPage | null>(null)
const purpose = ref('')
const busy = ref(false)
const err = ref<string | null>(null)
const reporting = ref<PortalRef | null>(null)

async function load() {
  page.value = await refsApi.portal(props.studentId).catch(() => null)
}
watch(() => props.studentId, () => {
  page.value = null
  purpose.value = t('nv.ref.purposeDef')
  load()
}, { immediate: true })
async function ask() {
  busy.value = true
  err.value = null
  try {
    await refsApi.ask(props.studentId, purpose.value.trim() || t('nv.ref.purposeDef'))
    toast.ok(t('nv.ref.asked'))
    await load()
  } catch (e) {
    err.value = apiErr(e)
  } finally {
    busy.value = false
  }
}
async function report(text: string) {
  if (!reporting.value) return
  await refsApi.report(reporting.value.id, text)
  reporting.value = null
  toast.ok(t('common.saved'))
}
</script>

<template>
  <UiSkeleton v-if="!page" :lines="5" />
  <div v-else class="stack pr">
    <section class="pr-paper" :aria-label="t('nv.ref.preview')">
      <span class="pr-mark">{{ t('nv.ref.noSign') }}</span>
      <h3>СПРАВКА</h3>
      <p><b>{{ page.preview.full_name }}</b></p>
      <p>Филиал «{{ page.preview.branch }}»<template v-if="page.preview.start">, с {{ page.preview.start }}</template></p>
      <p v-if="page.preview.level">Уровень: {{ page.preview.level }}</p>
      <p v-if="page.preview.groups">Группа: {{ page.preview.groups }}</p>
      <p v-if="page.preview.schedule">Дни и время занятий: {{ page.preview.schedule }}</p>
    </section>
    <p v-for="b in page.blocked" :key="b" class="muted">{{ b }}</p>
    <form v-if="page.can_request" class="pr-ask" @submit.prevent="ask">
      <UiInput v-model="purpose" :label="t('nv.ref.purpose')" :maxlength="255" />
      <UiButton type="submit" variant="primary" icon="file" :loading="busy" data-testid="ref-ask">{{ t('nv.ref.ask') }}</UiButton>
    </form>
    <p v-if="err" class="form-err" role="alert">{{ err }}</p>
    <div v-for="r in page.items" :key="r.id" class="list-row">
      <div class="grow"><b>{{ r.number ?? t('nv.ref.title') }}</b><span>{{ r.purpose }} · {{ dmy(r.created_at, loc) }}</span></div>
      <UiChip small :tone="r.status === 'ready' ? 'ok' : 'warn'">{{ t(`nv.ref.st.${r.status}`) }}</UiChip>
      <UiButton v-if="r.ready" size="sm" icon="dl" @click="refsApi.portalScan(r.id)">{{ t('nv.ref.download') }}</UiButton>
      <UiButton size="sm" variant="ghost" icon="alert" :title="t('nv.ref.report')" :aria-label="t('nv.ref.report')" @click="reporting = r" />
    </div>
    <UiPrompt :open="!!reporting" :title="t('nv.ref.report')" :label="t('nv.ref.reportText')" :confirm-label="t('nv.ref.report')" reason required
              @update:open="(v: boolean) => !v && (reporting = null)" @confirm="report" />
  </div>
</template>

<style scoped>
.pr-paper { position: relative; border: 1px dashed var(--line); border-radius: 12px; padding: 14px 16px; font-family: 'Times New Roman', Georgia, serif; overflow: hidden; user-select: none }
.pr-paper p { margin: 0 0 4px }
.pr-paper h3 { margin: 0 0 8px; text-align: center }
.pr-mark { position: absolute; inset: 40% -10% auto; transform: rotate(-12deg); text-align: center; font: 700 18px/1 var(--font-display, sans-serif); color: var(--red); opacity: .35; pointer-events: none }
.pr-ask { display: grid; grid-template-columns: 1fr auto; gap: 10px; align-items: end }
@media (max-width: 520px) { .pr-ask { grid-template-columns: 1fr } }
</style>
