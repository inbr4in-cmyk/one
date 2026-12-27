import type ru from './hire.ru'

/** «Найм» (24.12.2026). */
const kk: typeof ru = {
  hr: {
    tabs: { board: 'Воронка', vacancies: 'Бос орындар', docs: 'Кадр құжаттары', settings: 'Баптаулар' },
    sum: { open: 'Ашық бос орындар', new: 'Жаңа өтінімдер', today: 'Бүгінгі сұхбаттар', toSign: 'Қол қоятын құжаттар' },
    add: 'Үміткер', addTitle: 'Жаңа үміткер', allVac: 'Барлық бос орындар', search: 'Аты-жөні, телефон, e-mail', none: 'Үміткерлер жоқ',
    mine: 'Менің сұхбаттарым', hang: 'тұрып қалды', score: 'Баға',
    src: { hh: 'hh.kz', whatsapp: 'WhatsApp', instagram: 'Instagram', site: 'Сайттағы форма', referral: 'Ұсыныс', walk_in: 'Өзі келді', other: 'Басқа', self: 'Өзі' },
    f: {
      name: 'Аты-жөні', phone: 'Телефон', email: 'E-mail', birth: 'Туған күні', district: 'Аудан', langs: 'Тілдер (үтір арқылы)',
      engClaimed: 'Ағылшын (өз сөзі)', engTest: 'Ағылшын (тест)', certs: 'Сертификаттар', salary: 'Күтетін жалақы',
      schedule: 'Қалаған кесте', ready: 'Жұмысқа шығу күні', consent: 'Дербес деректерді өңдеуге келісім', consentSrc: 'Келісім қалай алынды',
      vacancy: 'Бос орын', branch: 'Филиал', source: 'Дереккөз', referrer: 'Кім ұсынды', owner: 'Жауапты', tags: 'Тегтер (үтір арқылы)',
      edu: 'Білімі', exp: 'Жұмыс тәжірибесі', place: 'Қайда', what: 'Мамандығы', years: 'Жылдар', role: 'Лауазым', period: 'Кезең',
    },
    dup: 'Мұндай телефон немесе e-mail бар', dupKind: { candidate: 'үміткер', staff: 'қызметкер', student: 'оқушы' }, saveAnyway: 'Бәрібір сақтау',
    card: {
      stage: 'Кезең', move: 'Ауыстыру', files: 'Файлдар', upload: 'Жүктеу', history: 'Тарих', comment: 'Пікір', send: 'Қосу',
      interviews: 'Сұхбаттар', addIv: 'Тағайындау', ivKind: { interview: 'Сұхбат', demo: 'Сынақ сабақ' }, when: 'Күні мен уақыты',
      minutes: 'Минут', room: 'Кабинет', online: 'Онлайн сілтеме (https://)', interviewers: 'Кім өткізеді', ivSt: { planned: 'тағайындалды', done: 'өтті', cancelled: 'болдырылмады' },
      done: 'Өтті', cancel: 'Болдырмау', fill: 'Сауалнаманы толтыру', verdict: { yes: 'Алу', no: 'Алмау', maybe: 'Күмәндімін' },
      total: 'Қорытынды {n} / 5', busy: 'Бұл уақытта бос емес: {who}. Бәрібір тағайындау керек пе?', msg: 'Үміткерге мәтін', copy: 'Көшіру', wa: 'WhatsApp ашу',
      copied: 'Мәтін көшірілді', msgKind: { invite: 'Шақыру', reject: 'Бас тарту', offer: 'Оффер' },
      edit: 'Өзгерту', save: 'Сақтау', archive: 'Мұрағатқа', unarchive: 'Мұрағаттан', limited: 'Үміткерді сұхбат алушы ретінде көресіз',
      dups: 'Сәйкестіктер', docs: 'Құжаттар',
    },
    dec: {
      reject: 'Бас тарту', reserve: 'Резервке', reason: 'Себебі', note: 'Пікір', reserveRole: 'Қай рөлге резерв',
      offer: 'Оффер', role: 'Рөл', position: 'Лауазым', pay: 'Төлем', payS: { rates: 'Сабақ ставкалары', salary: 'Айлық', both: 'Айлық пен ставкалар' },
      salary: 'Айлық, ₸', start: 'Жұмысқа шығу күні', internDays: 'Тағылымдама, күн', probation: 'Сынақ мерзімі',
      offerSt: { asked: 'супер-админнің келісімінде', approved: 'келісілді', declined: 'келісілмеді', sent: 'үміткерге жіберілді', cancelled: 'тоқтатылды' },
      approve: 'Келісу', decline: 'Келіспеу', sent: 'Үміткерге жіберілді',
      intern: 'Тағылымдама', mentor: 'Тәлімгер', password: 'Кіру құпиясөзі (телефон арқылы)', internTill: '{d} дейін тағылымдамада, тәлімгер {m}',
      result: 'Тағылымдама қорытындысы', resultSave: 'Қорытындыны сақтау', progress: 'Тағылымдамашының оқуы',
      hire: 'Қабылдау', hireTitle: 'Жұмысқа қабылдау', roles: 'Рөлдер', branches: 'Филиалдар', face: 'Face ID', faceSkip: 'Өткізіп жіберу (әкімшіге тапсырма)',
      hireData: 'Бұйрыққа деректер', doc: 'Жеке куәлік', iin: 'ЖСН', address: 'Мекенжай', hired: 'Қабылданды: {s}',
      empSt: { onboarding: 'Рәсімделуде', working: 'Жұмыс істейді' },
    },
    vac: {
      add: 'Бос орын', title: 'Атауы', role: 'Рөл', branches: 'Филиалдар', headcount: 'Қанша адам', needBy: 'Қай күнге керек',
      employment: 'Жұмыспен қамту', schedule: 'Кесте', salaryText: 'Хабарландырудағы жалақы', req: 'Талаптар', duties: 'Міндеттер',
      cond: 'Шарттар', adRu: 'Хабарландыру (орыс)', adKk: 'Хабарландыру (қаз)', owner: 'Іріктеуді жүргізеді', interviewers: 'Сұхбат алушылар',
      form: 'Сауалнама', mentor: 'Тәлімгер', internDays: 'Тағылымдама, күн', hh: 'hh.kz-те жариялау', hhUrl: 'hh.kz сілтемесі',
      status: 'Күйі', st: { draft: 'Жоба', open: 'Ашық', paused: 'Үзіліс', closed: 'Жабық' }, days: '{n} күн ашық', none: 'Бос орындар жоқ',
      reserve: 'Резервтен: {n}',
    },
    docs: {
      kind: 'Түрі', st: { waiting: 'Деректер күтуде', ready: 'Дайын', signed: 'Қол қойылды', void: 'Жойылды' }, pdf: 'PDF', scan: 'Скан', uploadScan: 'Скан жүктеу',
      void: 'Жою', voidReason: 'Себебі', need: 'Жетіспейді:', none: 'Құжаттар жоқ', tpl: 'Құжат үлгілері', tplNone: 'үлгі жүктелмеген',
      tplNow: 'нұсқа {v}, {n}', tplUpload: '.docx жүктеу', tplOk: 'Үлгі жүктелді', fields: 'Үлгі өрістері',
      byPos: 'Лауазымдар бойынша еңбек шарттары', posTitle: 'Жаңа бланктің лауазымы', addPos: 'Бланк қосу', off: 'Өшіру',
      employer: 'Жұмыс берушінің деректемелері', empDoc: 'Директордың жеке куәлігі: нөмірі, кім және қашан берген', empReg: 'ЖК тіркеу талоны: нөмірі, күні',
    },
    terms: {
      title: 'Шарт талаптары', edit: 'Шарт талаптары', contract: 'Шарт бланкі', common: 'Жалпы бланк', probation: 'Сынақ мерзімі, ай',
      work_mode: 'Режим', full: 'Толық жұмыс күні', part: 'Толық емес жұмыс күні', term_until: 'Мерзімді шарт, дейін',
      work_time: 'Жұмыс сағаттары', week_hours: 'Аптасына сағат', pay_amount: 'Төлем сомасы, ₸', trial_rate: 'Сынақ сабағының мөлшерлемесі, ₸',
      equipment_comp: 'Техника өтемақысы, айына ₸', employee_name_en: 'Аты латынша, паспорттағыдай', employee_country: 'Азаматтығы (орысша, кімнің)',
      employee_country_en: 'Азаматтығы ағылшынша', permit_until: 'Жұмысқа рұқсат, дейін', permit_no: 'Рұқсаттың нөмірі мен күні',
    },
    hh: {
      title: 'hh.kz', clientId: 'Client ID', secret: 'Client Secret', secretSet: 'сақталған', redirect: 'dev.hh.kz үшін Redirect URI',
      connect: 'hh.kz қосу', reconnect: 'Қайта қосу', disconnect: 'Ажырату', connected: 'Қосылған: {n}',
      notConnected: 'Қосылмаған', lastPoll: 'Өтініштер тексерілді', sync: 'Өтініштерді тексеру', added: 'Жаңа өтініштер: {n}',
      link: 'hh.kz-тағы вакансия', none: '— байланыспаған —', load: 'hh.kz вакансияларын жүктеу',
      invite: '«Сұхбат белгіленді» кезінде hh.kz-та шақыру', reject: '«Бас тарту» кезінде hh.kz-қа бас тарту жіберу',
      inviteText: 'Шақыру мәтіні', rejectText: 'Бас тарту мәтіні', ok: 'hh.kz қосылды', denied: 'Қосу тоқтатылды', error: 'hh.kz қосылмады',
    },
    set: {
      reasons: 'Бас тарту себептері (әр жолда біреу)', byAdmin: 'Филиал әкімшісі жұмысқа қабылдап, құжаттарды жүргізе алады', retention: 'Бас тартылғандардың деректерін сақтау, күн (0 = әрқашан)',
      hireFields: 'Тек қабылдауда сұралатын деректер (әр жолда біреу)', fmt: 'нөмір пішімі', saved: 'Сақталды',
      msgs: 'Үміткерге мәтіндер',
    },
  },
}
export default kk
