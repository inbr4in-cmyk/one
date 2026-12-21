import { createRouter, createWebHashHistory, createWebHistory, type RouteMeta, type RouteRecordRaw } from 'vue-router'
import { allowed, DETAIL_ROUTES, NAV, visibleNav } from './nav'
import { useAuthStore } from '@/stores/auth'
import { t } from '@/i18n'

declare module 'vue-router' {
  interface RouteMeta {
    public?: boolean
    /** i18n key for the page title */
    title?: string
    icon?: string
    perm?: string | string[]
    /** Student / parent cabinet route */
    portal?: boolean
    /** Nav item highlighted for a detail page */
    parent?: string
    /** Full-height page without bottom padding (inbox, chats) */
    flush?: boolean
  }
}

const StubPage = () => import('@/pages/StubPage.vue')

const moduleRoutes: RouteRecordRaw[] = NAV.map((item) => ({
  path: (item.route ?? item.path).slice(1),
  name: item.key,
  component: item.page ?? StubPage,
  meta: { title: `nav.${item.key}`, icon: item.icon, perm: item.perm, flush: item.key === 'inbox' || item.key === 'chats' },
}))

const detailRoutes: RouteRecordRaw[] = DETAIL_ROUTES.map((d) => ({
  path: d.path.slice(1),
  name: d.name,
  component: d.page,
  meta: { title: d.title ?? `nav.${d.parent}`, perm: d.perm, parent: d.parent },
}))

const portal = (path: string, name: string, title: string, page: () => Promise<unknown>, extra: RouteMeta = {}): RouteRecordRaw =>
  ({ path, name, component: page, meta: { portal: true, title, ...extra } })

const portalRoutes: RouteRecordRaw[] = [
  portal('', 'portal-home', 'portal.nav.home', () => import('@/pages/portal/PortalHome.vue')),
  portal('schedule', 'portal-schedule', 'portal.nav.schedule', () => import('@/pages/portal/PortalSchedule.vue')),
  portal('homework', 'portal-homework', 'portal.nav.homework', () => import('@/pages/portal/PortalHomework.vue')),
  portal('homework/:hid(\\d+)/words/:tid(\\d+)', 'portal-words', 'portal.nav.homework', () => import('@/pages/portal/PortalWords.vue')),
  portal('progress', 'portal-progress', 'portal.nav.progress', () => import('@/pages/portal/PortalProgress.vue')),
  portal('payments', 'portal-payments', 'portal.nav.payments', () => import('@/pages/portal/PortalPayments.vue')),
  portal('games', 'portal-games', 'nv.gm.title', () => import('@/pages/portal/PortalGames.vue')),
  portal('quiz/:id(\\d+)', 'portal-quiz', 'nv.qz.playTitle', () => import('@/pages/portal/PortalQuiz.vue')),
  portal('coins', 'portal-coins', 'portal.nav.coins', () => import('@/pages/portal/PortalCoins.vue')),
  { path: 'shop', redirect: '/portal/coins' },
  { path: 'children/:id(\\d+)', redirect: (to) => ({ path: '/portal', query: { child: String(to.params.id) } }) },
  portal('chats/:id(\\d+)?', 'portal-chats', 'portal.nav.chats', () => import('@/pages/chats/ChatsPage.vue'), { flush: true }),
  portal('feedback', 'portal-feedback', 'nav.feedback', () => import('@/pages/FeedbackPage.vue')),
  portal('roadmap', 'portal-roadmap', 'nav.roadmap', () => import('@/pages/RoadmapPage.vue')),
  portal('map', 'portal-map', 'nv.sch.map.title', () => import('@/pages/portal/PortalMap.vue')),
  portal('news', 'portal-news', 'nav.news', () => import('@/pages/NewsPage.vue')),
  portal('about', 'portal-about', 'nav.about', () => import('@/pages/AboutPage.vue')),
  portal('rules', 'portal-rules', 'nav.rules', () => import('@/pages/RulesPage.vue')),
  portal('teachers/:id(\\d+)', 'portal-teacher', 'nv.profile.title', () => import('@/pages/staff/ProfilePage.vue')),
  portal('freeze', 'portal-freeze', 'nv.fz.title', () => import('@/pages/portal/PortalFreeze.vue')),
  portal('feedback-teacher', 'portal-teacher-notes', 'nv.tn.title', () => import('@/pages/portal/PortalTeacherNotes.vue')),
  portal('profile', 'portal-profile', 'portal.nav.profile', () => import('@/pages/portal/PortalProfile.vue')),
]

const routes: RouteRecordRaw[] = [
  { path: '/login', name: 'login', component: () => import('@/pages/LoginPage.vue'), meta: { public: true, title: 'login.title' } },
  // Public QR placement test (ТЗ 6): no login, opened from the QR code in a branch.
  { path: '/r/:token', name: 'lesson-survey', component: () => import('@/pages/public/LessonSurveyPage.vue'), meta: { public: true, title: 'nv.sv.title' } },
  { path: '/support', name: 'support', component: () => import('@/pages/public/PrivacyPage.vue'), meta: { public: true } },
  { path: '/privacy', name: 'privacy', component: () => import('@/pages/public/PrivacyPage.vue'), meta: { public: true } },
  { path: '/f/:token', name: 'form', component: () => import('@/pages/public/FormPage.vue'), meta: { public: true, title: 'nv.fm.fill' } },
  { path: '/test/:token', name: 'open-test', component: () => import('@/pages/public/OpenTestPage.vue'), meta: { public: true, title: 'nv.gt.test' } },
  { path: '/diag/:token', name: 'diag', component: () => import('@/pages/public/DiagPage.vue'), meta: { public: true, title: 'nv.dg.title' } },
  { path: '/cert/:token', name: 'cert-check', component: () => import('@/pages/public/CertCheckPage.vue'), meta: { public: true, title: 'nv.cert.check' } },
  { path: '/t/:token', name: 'placement', component: () => import('@/pages/public/PlacementTestPage.vue'), meta: { public: true, title: 'placement.title' } },
  { path: '/2fa', name: 'setup-2fa', component: () => import('@/pages/TwoFactorSetupPage.vue'), meta: { title: 'setup2fa.title' } },
  { path: '/tests/trial/:id(\\d+)', name: 'test-trial', component: () => import('@/pages/tests/TestTrialPage.vue'), meta: { title: 'nv.gt.trialMode' } },
  { path: '/portal/test/:id(\\d+)', name: 'portal-test', component: () => import('@/pages/portal/PortalTest.vue'), meta: { portal: true, title: 'nv.gt.test' } },
  { path: '/portal', component: () => import('@/components/portal/PortalShell.vue'), children: portalRoutes },
  {
    path: '/',
    component: () => import('@/components/layout/AppShell.vue'),
    children: [
      { path: '', name: 'home', component: StubPage },
      ...moduleRoutes,
      ...detailRoutes,
      // Links the server puts into notifications
      { path: 'payroll/my', redirect: { path: '/payroll', query: { tab: 'my' } } },
      { path: 'shop/orders', redirect: '/coins' },
      // owner 17.12.2026: the branch admin's and the methodist's dashboards live inside «Дашборд»
      { path: 'branch-dashboard', redirect: { path: '/dashboard', query: { tab: 'branch' } } },
      { path: 'methodist', redirect: { path: '/dashboard', query: { tab: 'methodist' } } },
      { path: 'crm/leads/:id(\\d+)', redirect: (to) => ({ path: '/crm', query: { lead: String(to.params.id) } }) },
      { path: 'lessons/:id(\\d+)', redirect: (to) => `/attendance/${String(to.params.id)}` },
      { path: ':rest(.*)*', name: 'not-found', component: () => import('@/pages/NotFoundPage.vue'), meta: { title: 'notFound.title' } },
    ],
  },
]

export const router = createRouter({
  // The offline demo is a static page that can sit under any path, so it routes by hash.
  history: import.meta.env.VITE_DEMO === '1' ? createWebHashHistory() : createWebHistory(),
  routes,
  scrollBehavior: (_to, _from, saved) => saved ?? { top: 0 },
})

/** First page the user may open. Security is always allowed, so there is always one. */
export function homePath(): string {
  const auth = useAuthStore()
  if (auth.user && !auth.isStaff) return '/portal'
  return visibleNav(auth.can, auth.user?.roles ?? [])[0]?.path ?? '/settings/security'
}

/** Notification links written for staff screens, mapped onto the cabinet. */
function portalPath(path: string): string {
  const chat = /^\/chats\/(\d+)/.exec(path)
  if (chat) return `/portal/chats/${chat[1]}`
  const staff = /^\/staff\/(\d+)/.exec(path)
  if (staff) return `/portal/teachers/${staff[1]}`
  if (path.startsWith('/complaints') || path.startsWith('/feedback')) return '/portal/feedback'
  if (path.startsWith('/rules')) return '/portal/rules'
  if (path.startsWith('/news')) return '/portal/news'
  if (path.startsWith('/about')) return '/portal/about'
  return '/portal'
}

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  await auth.init()

  if (to.meta.public) {
    return auth.isAuthenticated && to.name === 'login' ? homePath() : true
  }
  if (!auth.isAuthenticated) {
    return { name: 'login', query: to.fullPath !== '/' ? { redirect: to.fullPath } : {} }
  }
  if (auth.mfaSetupRequired) return to.name === 'setup-2fa' ? true : { name: 'setup-2fa' }
  // Students and parents live in their cabinet; staff never act through it.
  if (!auth.isStaff) return to.meta.portal ? true : portalPath(to.path)
  if (to.meta.portal) return homePath()
  if (to.name === 'home') return homePath()
  // Optional 2FA (when the server doesn't require it) is set up from Security → «Настроить».
  if (to.name === 'setup-2fa') return auth.user?.totp_enabled ? homePath() : true
  if (to.name === 'complaints' && to.params.id && !auth.can('complaints.view')) return '/feedback'
  if (!allowed(to.meta.perm, auth.can)) return homePath()
  return true
})

router.afterEach((to) => {
  const title = to.meta.title ? t(to.meta.title) : ''
  document.title = title ? `${title} · One English` : 'One English'
})
