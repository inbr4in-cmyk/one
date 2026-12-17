<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { resetKept } from '@/utils/kept'
import UiIcon from '@/components/ui/UiIcon.vue'
import { useAuthStore } from '@/stores/auth'
import { useCountersStore } from '@/stores/counters'
import { useUiStore } from '@/stores/ui'
import { visibleNav } from '@/router/nav'

const auth = useAuthStore()
const counters = useCountersStore()
const ui = useUiStore()
const { t } = useI18n()
const route = useRoute()
const activeKey = computed(() => (route.meta.parent as string | undefined) ?? (route.name as string | undefined))
const items = computed(() => visibleNav(auth.can, auth.user?.roles ?? []).filter((i) => i.group === 'main').slice(0, 4))
</script>

<template>
  <nav class="bnav" :aria-label="t('nav.menu')">
    <RouterLink v-for="it in items" :key="it.key" :to="it.path" @click="resetKept()" :class="{ on: activeKey === it.key }">
      <UiIcon :name="it.icon" :size="24" /><span class="t">{{ t(`nav.${it.key}`) }}</span>
      <span v-if="counters.get(it.counter) && !it.soft" class="cnt">{{ counters.get(it.counter) }}</span>
    </RouterLink>
    <button type="button" aria-controls="sidebar" :aria-expanded="ui.sidebarOpen" @click="ui.sidebarOpen = true">
      <UiIcon name="menu" :size="24" /><span class="t">{{ t('common.more') }}</span>
    </button>
  </nav>
</template>
