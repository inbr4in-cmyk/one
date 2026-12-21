<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import UiButton from '@/components/ui/UiButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiPhoneInput from '@/components/ui/UiPhoneInput.vue'
import { useAuthStore, type LoginStep } from '@/stores/auth'
import { isCompletePhone } from '@/utils/phone'

/** Students and parents (owner, 10.12.2026): the phone and the birth date as ДДММГГГГ, or the own password. No code is sent. */
const emit = defineEmits<{ done: [step: LoginStep] }>()
const auth = useAuthStore()
const { t } = useI18n()

const phone = ref('')
/** a student without his own phone signs in with the login the school gave him (owner, 21.12.2026) */
const byLogin = ref(false)
const login = ref('')
const password = ref('')
const busy = ref(false)
const tried = ref(false)

async function submit() {
  tried.value = true
  const who = byLogin.value ? login.value.trim() : phone.value
  if (!(byLogin.value ? who.length >= 3 : isCompletePhone(who)) || !password.value.trim() || busy.value) return
  busy.value = true
  try {
    emit('done', await auth.loginPortal(who, password.value.trim()))
  } catch {
    password.value = ''
    tried.value = false
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="stack" novalidate @submit.prevent="submit">
    <UiInput v-if="byLogin" v-model="login" :label="t('nv.la.login')" autofocus autocomplete="username" autocapitalize="none" :error="tried && login.trim().length < 3 ? t('login.loginRequired') : null" />
    <UiPhoneInput v-else v-model="phone" :label="t('login.phone')" autofocus :error="tried && !isCompletePhone(phone) ? t('login.phoneInvalid') : null" />
    <UiInput
      v-model="password"
      type="password"
      :label="byLogin ? t('nv.la.password') : t('login.birthPassword')"
      :placeholder="byLogin ? undefined : t('login.birthPlaceholder')"
      :hint="byLogin ? undefined : t('login.birthHint')"
      autocomplete="current-password"
      data-testid="portal-password"
      :error="tried && !password.trim() ? (byLogin ? t('login.passwordRequired') : t('login.birthRequired')) : null"
    />
    <UiButton type="submit" variant="primary" size="lg" block :loading="busy">{{ t('login.submit') }}</UiButton>
    <UiButton variant="ghost" block @click="byLogin = !byLogin; tried = false">{{ byLogin ? t('login.byPhone') : t('login.byLogin') }}</UiButton>
  </form>
</template>
