/** Sidebar / bottom-nav items. Each one is shown only when the user holds `perm`. */
export interface NavItem {
  key: string
  path: string
  icon: string
  /** `module.action` from /auth/me permissions (any of a list); omitted = every staff member */
  perm?: string | string[]
  group: 'main' | 'settings'
  /** Key in GET /api/counters; `soft` = not urgent, not red */
  counter?: 'inbox' | 'chats' | 'crm' | 'tasks'
  soft?: boolean
  /** Built page; the rest render the "in development" stub */
  page?: () => Promise<unknown>
  /** Route pattern when it differs from `path` (optional params) */
  route?: string
  /** i18n key under `nav.` when it differs from `key` */
  label?: string
  /** Folded under this heading of the menu (owner, 27.11.2026) */
  section?: Section
  /** Not in the menu: opened from inside the page of this menu item (complaints live inside «Задачи») */
  under?: string
  /** Hidden from the menu of people whose every role is sales: they work in CRM only (owner, 17.12.2026) */
  notForSales?: boolean
}

/** Menu headings that open and fold; a heading is shown when the user may open at least one of its items. */
export type Section = 'student' | 'money' | 'marketing'
export const SECTIONS: Record<Section, { icon: string }> = {
  student: { icon: 'graduation' },
  money: { icon: 'finance' },
  marketing: { icon: 'zap' }, // owner 18.12.2026: Реклама, План, Контент-план
}

/** Pages about lessons and students: staff without schedule or students (targetologist, videographer) do not need them. */
const SCHOOL = ['schedule.view', 'students.view']

export const NAV: NavItem[] = [
  { key: 'dashboard', path: '/dashboard', icon: 'dash', perm: ['dashboard.view', 'branchdash.view', 'methodist.view', 'ads.view'], group: 'main', page: () => import('@/pages/dashboard/DashboardGate.vue') },
  { key: 'crm', path: '/crm', icon: 'crm', perm: 'crm.view', group: 'main', counter: 'crm', page: () => import('@/pages/crm/CrmPage.vue') },
  {
    key: 'inbox', path: '/inbox', route: '/inbox/:id(\\d+)?', icon: 'inbox', perm: 'inbox.view', group: 'main', counter: 'inbox', notForSales: true,
    page: () => import('@/pages/inbox/InboxPage.vue'),
  },
  {
    key: 'chats', path: '/chats', route: '/chats/:id(\\d+)?', icon: 'chat', perm: 'chats.use', group: 'main', counter: 'chats', soft: true,
    page: () => import('@/pages/chats/ChatsPage.vue'),
  },
  { key: 'schedule', path: '/schedule', icon: 'cal', perm: 'schedule.view', group: 'main', page: () => import('@/pages/schedule/SchedulePage.vue') },
  { key: 'groups', path: '/groups', icon: 'groups', perm: 'schedule.view', group: 'main', section: 'student', page: () => import('@/pages/groups/GroupsPage.vue') },
  { key: 'students', path: '/students', icon: 'users', perm: 'students.view', group: 'main', section: 'student', page: () => import('@/pages/students/StudentsPage.vue') },
  {
    key: 'attendance', path: '/attendance', icon: 'check', perm: 'attendance.view', group: 'main', section: 'student',
    page: () => import('@/pages/attendance/AttendancePage.vue'),
  },
  { key: 'coins', path: '/coins', icon: 'coin', perm: ['coins.view', 'shop.view'], group: 'main', section: 'student', page: () => import('@/pages/coins/CoinsPage.vue') },
  { key: 'roadmap', path: '/roadmap', perm: SCHOOL, icon: 'trend', group: 'main', section: 'student', page: () => import('@/pages/RoadmapPage.vue') },

  { key: 'materials', path: '/materials', perm: SCHOOL, icon: 'notebook', group: 'main', section: 'student', page: () => import('@/pages/materials/MaterialsPage.vue') },
  { key: 'finance', path: '/finance', icon: 'trend', perm: 'finance.view', group: 'main', section: 'money', page: () => import('@/pages/finance/FinancePage.vue') },
  { key: 'payroll', path: '/payroll', icon: 'salary', perm: 'payroll.view', group: 'main', section: 'money', page: () => import('@/pages/payroll/PayrollPage.vue') },
  { key: 'payments', path: '/payments', icon: 'wallet', perm: 'payments.view', group: 'main', section: 'money', page: () => import('@/pages/payments/PaymentsPage.vue') },
  { key: 'birthdays', path: '/birthdays', icon: 'gift', perm: 'students.view', group: 'main', section: 'student', page: () => import('@/pages/birthdays/BirthdaysPage.vue') },
  { key: 'debtors', path: '/debtors', icon: 'debt', perm: 'payments.view', group: 'main', section: 'money', page: () => import('@/pages/debtors/DebtorsPage.vue') },
  { key: 'books', path: '/books', route: '/books/:tab(transfers|report)?', icon: 'book', perm: 'books.view', group: 'main', section: 'money', page: () => import('@/pages/books/BooksPage.vue') },
  { key: 'ads', path: '/ads', icon: 'trend', perm: ['finance.view', 'ads.view'], group: 'main', section: 'marketing', page: () => import('@/pages/ads/AdsPage.vue') },
  { key: 'plan', path: '/plan', icon: 'trend', perm: 'crm.view', group: 'main', section: 'marketing', page: () => import('@/pages/plan/PlanPage.vue') },
  { key: 'content', path: '/content-plan', icon: 'calendar-add', perm: 'content.view', group: 'main', section: 'marketing', page: () => import('@/pages/content/ContentPlanPage.vue') },
  { key: 'reports', path: '/reports', icon: 'kpi', perm: 'students.archive', group: 'main', page: () => import('@/pages/reports/ReportsPage.vue') },
  { key: 'news', path: '/news', icon: 'bell', group: 'main', page: () => import('@/pages/NewsPage.vue') },
  { key: 'about', path: '/about', icon: 'globe', group: 'main', page: () => import('@/pages/AboutPage.vue') },
  { key: 'tasks', path: '/tasks', icon: 'task', perm: 'tasks.view', group: 'main', counter: 'tasks', soft: true, page: () => import('@/pages/tasks/TasksPage.vue') },
  { key: 'complaints', path: '/complaints', icon: 'flag', perm: 'complaints.view', group: 'main', under: 'tasks', route: '/complaints/:id(\\d+)?', page: () => import('@/pages/complaints/ComplaintsPage.vue') },
  { key: 'contracts', path: '/contracts', icon: 'file', perm: 'contracts.view', group: 'main', section: 'student', page: () => import('@/pages/contracts/ContractsPage.vue') },
  { key: 'references', path: '/references', icon: 'file', perm: 'docs.issue', group: 'main', under: 'tasks', page: () => import('@/pages/references/ReferencesPage.vue') },
  { key: 'reviews', path: '/reviews', icon: 'flag', perm: 'complaints.view', group: 'main', under: 'tasks', route: '/reviews/:id(\\d+)?', page: () => import('@/pages/complaints/ReviewsPage.vue') },
  // owner's ТЗ «Найм» 24.12.2026: an interviewer without «Найм» sees only his own candidates (the page asks the server)
  { key: 'interviews', path: '/interviews', icon: 'teachers', group: 'main', under: 'tasks', page: () => import('@/pages/hiring/HiringPage.vue') },
  { key: 'hiring', path: '/hiring', icon: 'teachers', perm: ['hiring.view', 'hiring.docs'], group: 'main', page: () => import('@/pages/hiring/HiringPage.vue') },
  { key: 'training', path: '/training', icon: 'learning-base', perm: 'training.view', group: 'main', page: () => import('@/pages/training/TrainingPage.vue') },
  { key: 'tests', path: '/tests', icon: 'tests', perm: 'tests.view', group: 'main', page: () => import('@/pages/tests/TestsPage.vue') },
  { key: 'quiz', path: '/quiz', perm: SCHOOL, icon: 'trophy', group: 'main', page: () => import('@/pages/quiz/QuizPage.vue') },
  { key: 'forms', path: '/forms', icon: 'star', perm: 'students.archive', group: 'main', page: () => import('@/pages/forms/FormsPage.vue') },
  { key: 'roles', path: '/settings/roles', icon: 'key', perm: 'roles.view', group: 'settings', page: () => import('@/pages/settings/RolesPage.vue') },
  { key: 'staff', path: '/settings/staff', icon: 'teachers', perm: 'staff.view', group: 'settings', page: () => import('@/pages/settings/StaffPage.vue') },
  { key: 'dictionaries', path: '/settings/dictionaries', icon: 'book', perm: ['settings.edit', 'finance.edit', 'branches.edit'], group: 'settings', page: () => import('@/pages/settings/DictionariesPage.vue') },
  { key: 'settingsPage', path: '/settings/general', icon: 'gear', perm: 'settings.view', group: 'settings', page: () => import('@/pages/settings/SettingsPage.vue') },
  {
    key: 'documents', path: '/settings/documents', icon: 'file', perm: ['settings.view', 'students.view'], group: 'settings',
    page: () => import('@/pages/settings/DocumentsPage.vue'),
  },
  {
    key: 'security', path: '/settings/security', icon: 'shield', group: 'settings',
    page: () => import('@/pages/SecurityPage.vue'),
  },
  { key: 'audit', path: '/settings/audit', icon: 'log', perm: 'audit.view', group: 'settings', page: () => import('@/pages/settings/AuditPage.vue') },
  // owner 22.12.2026: staff ask Claude about the programme (their own rights only)
  { key: 'assistant', path: '/assistant', icon: 'idea', perm: 'assistant.use', group: 'settings', page: () => import('@/pages/assistant/AssistantPage.vue') },
  // owner 18.12.2026: the night bot, at the very bottom of the menu, only the administrator
  { key: 'bot', path: '/bot', icon: 'chat', perm: 'bot.view', group: 'settings', page: () => import('@/pages/bot/BotPage.vue') },
]

/** Detail pages: not in the menu, highlighted under their parent item. */
export const DETAIL_ROUTES: { name: string; path: string; parent?: string; perm?: string; title?: string; page: () => Promise<unknown> }[] = [
  { name: 'quiz-game', path: '/quiz/games/:id(\\d+)', parent: 'quiz', page: () => import('@/pages/quiz/QuizHostPage.vue') },
  { name: 'student', path: '/students/:id(\\d+)', parent: 'students', perm: 'students.view', page: () => import('@/pages/students/StudentPage.vue') },
  { name: 'import', path: '/students/import', parent: 'students', perm: 'students.create', page: () => import('@/pages/students/ImportPage.vue') },
  {
    name: 'old-crm-import', path: '/settings/import', parent: 'settingsPage', perm: 'import.run', title: 'oldCrm.title',
    page: () => import('@/pages/settings/OldCrmImportPage.vue'),
  },
  { name: 'group', path: '/groups/:id(\\d+)', parent: 'groups', perm: 'schedule.view', page: () => import('@/pages/groups/GroupPage.vue') },
  { name: 'lesson-attendance', path: '/attendance/:lessonId(\\d+)', parent: 'attendance', perm: 'attendance.view', page: () => import('@/pages/attendance/AttendanceSheetPage.vue') },
  { name: 'test-session', path: '/tests/sessions/:id(\\d+)', parent: 'tests', perm: 'tests.view', title: 'nv.gt.test', page: () => import('@/pages/tests/TestSessionPage.vue') },
  { name: 'test-attempt', path: '/tests/attempts/:id(\\d+)', parent: 'tests', perm: 'tests.review', title: 'nv.gt.test', page: () => import('@/pages/tests/AttemptPage.vue') },
  { name: 'dashboard-students', path: '/dashboard/students/:status(left|frozen|waiting)', parent: 'dashboard', perm: 'dashboard.view', title: 'nv.dd.goneTitle', page: () => import('@/pages/dashboard/GoneStudentsPage.vue') },
  { name: 'task', path: '/tasks/:id(\\d+)', parent: 'tasks', perm: 'tasks.view', page: () => import('@/pages/tasks/TaskPage.vue') },
  { name: 'staff-test-new', path: '/training/tests/new', parent: 'training', perm: 'training.edit', title: 'training.st.newTitle', page: () => import('@/pages/training/StaffTestEditPage.vue') },
  { name: 'staff-test-edit', path: '/training/tests/:id(\\d+)/edit', parent: 'training', perm: 'training.edit', title: 'training.st.editTitle', page: () => import('@/pages/training/StaffTestEditPage.vue') },
  { name: 'staff-test-run', path: '/training/tests/:id(\\d+)/run', parent: 'training', perm: 'training.view', title: 'training.st.editTitle', page: () => import('@/pages/training/StaffTestRunPage.vue') },
  { name: 'staff-test-results', path: '/training/tests/:id(\\d+)/results', parent: 'training', perm: 'training.view', title: 'training.st.results', page: () => import('@/pages/training/StaffTestResultsPage.vue') },
  { name: 'course', path: '/training/:id(\\d+)', parent: 'training', perm: 'training.view', page: () => import('@/pages/training/CoursePage.vue') },
  { name: 'payroll-person', path: '/payroll/staff/:id(\\d+)', parent: 'payroll', perm: 'payroll.view', page: () => import('@/pages/payroll/PayrollPersonPage.vue') },
  { name: 'staff-profile', path: '/staff/:id(\\d+)', title: 'nv.profile.title', page: () => import('@/pages/staff/ProfilePage.vue') },
  { name: 'feedback', path: '/feedback', title: 'nav.feedback', page: () => import('@/pages/FeedbackPage.vue') },
  { name: 'rules', path: '/rules', title: 'nav.rules', page: () => import('@/pages/RulesPage.vue') },
]

export function allowed(perm: string | string[] | undefined, can: (perm: string) => boolean): boolean {
  if (!perm) return true
  return Array.isArray(perm) ? perm.some(can) : can(perm)
}

export function visibleNav(can: (perm: string) => boolean, roles: string[] = []): NavItem[] {
  const salesOnly = roles.length > 0 && roles.every((r) => r === 'sales')
  return NAV.filter((i) => !i.under && allowed(i.perm, can) && !(salesOnly && i.notForSales))
}
