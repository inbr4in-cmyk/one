from app.modules.assessment.router import router as tests_router
from app.modules.assessment.forms import router as forms_router
from app.modules.assessment.survey import router as survey_router
from app.modules.assessment.sessions import router as test_sessions_router
from app.modules.academics.router import router as academics_router
from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.chats.router import router as chats_router
from app.modules.crm.router import router as crm_router
from app.modules.crm.tasks import router as crm_tasks_router
from app.modules.crm.calls import router as crm_calls_router
from app.modules.finance.payments import router as payments_router
from app.modules.finance.payroll import router as payroll_router
from app.modules.finance.router import router as finance_router
from app.modules.imports.router import router as old_crm_import_router
from app.modules.inbox.router import router as inbox_router
from app.modules.org.router import router as org_router
from app.modules.portal.router import router as portal_router
from app.modules.search import router as search_router
from app.modules.students.importer import router as import_router
from app.modules.students.router import router as students_router
from app.modules.work.router import router as tasks_router
from app.modules.work.support import router as support_router
from app.modules.work.trial_level import router as trial_level_router
from app.modules.plan import router as plan_router
from app.modules.content_plan import router as content_plan_router
from app.modules.methodist import router as methodist_router
from app.modules.branchdash import router as branchdash_router
from app.modules.salesdash import router as salesdash_router
from app.modules.diagnostics import router as diagnostics_router
from app.modules.bot import router as bot_router
from app.modules.smm import router as smm_router
from app.modules.certificates import router as certificates_router
from app.modules.references import router as references_router
from app.modules.contracts import router as contracts_router
from app.modules.vocab import router as vocab_router
from app.modules.work.debt import router as debt_router
from app.modules.work.freeze_req import router as freeze_req_router
from app.modules.work.kaspi_pay import router as kaspi_pay_router
from app.modules.work.lesson_change import router as lesson_change_router
from app.modules.finance.statements import router as statements_router
from app.modules.work.staff import router as staff_router
from app.modules.work.profile import router as profile_router
from app.modules.work.staff_tests import router as staff_tests_router
from app.modules.store.router import router as store_router
from app.modules.compliance.router import router as compliance_router

from app.modules.finance.reports import router as reports_router
from app.modules.finance.ads import router as ads_router
from app.modules.games.words import router as games_router
from app.modules.library import router as library_router
from app.modules.school import router as school_router
from app.modules.games.quiz import router as quiz_router
from app.modules.ai_access import router as ai_router

ROUTERS = [ai_router, library_router, school_router, games_router, quiz_router, reports_router, ads_router, auth_router, admin_router, org_router, students_router, academics_router, payments_router, crm_tasks_router, crm_calls_router, crm_router, inbox_router, tests_router, survey_router, forms_router, test_sessions_router, chats_router,
           finance_router, statements_router, plan_router, content_plan_router, methodist_router, branchdash_router, salesdash_router, diagnostics_router, bot_router, smm_router, certificates_router, references_router, contracts_router, vocab_router, payroll_router, support_router, trial_level_router, debt_router, freeze_req_router, kaspi_pay_router, lesson_change_router, tasks_router, staff_tests_router, staff_router, profile_router, store_router, compliance_router,
           portal_router, search_router, import_router, old_crm_import_router]
