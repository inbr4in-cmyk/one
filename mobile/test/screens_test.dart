import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:one_english/api/api_client.dart';
import 'package:one_english/api/secret_store.dart';

import 'support/app_harness.dart';
import 'package:one_english/util/speak.dart';

import 'support/fake_backend.dart';

Future<(FakeBackend, Harness)> signedIn(WidgetTester tester, String kind) async {
  final be = FakeBackend(kind: kind);
  final due = DateTime.now().toUtc().add(const Duration(days: 2)).toIso8601String();
  be.overrides['GET /portal/students/3/homework'] = (_) => [
        {'id': 1, 'title': 'Unit 5 — Past Simple', 'body': 'Упражнения 3–5', 'due_at': due, 'status': 'assigned'}
      ];
  be.overrides['GET /chats'] = (_) => [
        {
          'id': 7,
          'kind': 'group',
          'title': 'PI-3',
          'group_id': 10,
          'unread': 2,
          'members': 9,
          'last_message': {'text': 'Не забудьте тетради', 'sender_name': 'Айгерим Нурланова', 'at': DateTime.now().toUtc().toIso8601String()}
        }
      ];
  final store = MemorySecretStore();
  await store.write(ApiClient.refreshKey, 'r1');
  final h = await pumpApp(tester, be, store: store);
  return (be, h);
}

void main() {
  testWidgets('student submits a homework answer', (tester) async {
    final (be, _) = await signedIn(tester, 'student');
    Object? sent;
    be.overrides['POST /portal/homework/1/submit'] = (r) {
      sent = r.body;
      return {'ok': true};
    };
    await tester.tap(find.byKey(const Key('tab/homework')));
    await settle(tester);
    expect(find.text('Unit 5 — Past Simple'), findsOneWidget);
    await tester.tap(find.text('Unit 5 — Past Simple'));
    await settle(tester);
    await tester.enterText(find.byKey(const Key('hw-answer')), 'I went to school yesterday.');
    await tester.pump();
    await tester.ensureVisible(find.byKey(const Key('hw-submit')));
    await tester.tap(find.byKey(const Key('hw-submit')));
    await settle(tester);
    expect(sent, contains('"student_id":3'));
    expect(sent, contains('I went to school yesterday.'));
    expect(find.text('Задание отправлено на проверку'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('words of a homework: cards, then the check taken once', (tester) async {
    Speaker.off = true;
    final (be, _) = await signedIn(tester, 'student');
    final due = DateTime.now().toUtc().add(const Duration(days: 2)).toIso8601String();
    final topic = {'id': 5, 'level': 'Elementary', 'num': 1, 'title': 'Days of the week', 'count': 2};
    be.overrides['GET /portal/students/3/homework'] = (_) => [
          {'id': 1, 'title': 'Unit 5', 'due_at': due, 'status': 'assigned', 'vocab': [{...topic, 'done': false, 'started': false}]}
        ];
    be.overrides['GET /portal/students/3/homework/1/vocab/5'] = (_) => {
          ...topic,
          'done': false,
          'started': false,
          'questions': 2,
          'review': null,
          'words': [
            {'en': 'Monday', 'ipa': '/ˈmʌndeɪ/', 'ru': 'понедельник', 'kk': 'дүйсенбі'},
            {'en': 'Friday', 'ipa': '/ˈfraɪdeɪ/', 'ru': 'пятница', 'kk': 'жұма'}
          ]
        };
    be.overrides['POST /portal/homework/1/vocab/5/start'] = (_) => {
          'questions': [
            {'kind': 'en2tr', 'en': 'Monday', 'ipa': '/ˈmʌndeɪ/', 'options': [{'ru': 'пятница', 'kk': 'жұма'}, {'ru': 'понедельник', 'kk': 'дүйсенбі'}]},
            {'kind': 'audio', 'say': 'Friday', 'options': [{'en': 'Friday'}, {'en': 'Monday'}]}
          ]
        };
    Object? sent;
    be.overrides['POST /portal/homework/1/vocab/5/finish'] = (r) {
      sent = r.body;
      return {'score': 2, 'total': 2, 'coins': false, 'review': [{'en': 'Monday', 'ru': 'понедельник', 'ok': true}, {'en': 'Friday', 'ru': 'пятница', 'ok': true}]};
    };
    await tester.tap(find.byKey(const Key('tab/homework')));
    await settle(tester);
    await tester.tap(find.text('Unit 5'));
    await settle(tester);
    expect(find.text('Слова: Days of the week'), findsOneWidget);
    expect(find.text('Не сдано'), findsOneWidget);
    await tester.tap(find.byKey(const Key('hw-words-5')));
    await settle(tester);
    expect(find.text('Monday'), findsOneWidget);
    expect(find.text('/ˈmʌndeɪ/'), findsOneWidget);
    expect(find.text('понедельник'), findsNothing);
    await tester.tap(find.byKey(const Key('word-show')));
    await tester.pump();
    expect(find.text('понедельник'), findsOneWidget);
    await tester.tap(find.byKey(const Key('word-know')));
    await tester.pump();
    expect(find.text('Friday'), findsOneWidget);
    await tester.tap(find.text('Проверка'));
    await settle(tester);
    await tester.tap(find.byKey(const Key('words-start')));
    await settle(tester);
    await tester.tap(find.text('понедельник'));
    await tester.pump();
    await tester.tap(find.byKey(const Key('word-next')));
    await settle(tester);
    expect(find.text('Послушайте и выберите слово'), findsOneWidget);
    await tester.tap(find.byKey(const Key('word-opt-0')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('word-next')));
    await settle(tester);
    expect(sent, contains('"answers":[1,0]'));
    expect(find.text('2 / 2'), findsOneWidget);
    expect(find.byKey(const Key('words-start')), findsNothing);
    await unmount(tester);
  });

  testWidgets('chat list shows the group chat with unread count', (tester) async {
    await signedIn(tester, 'student');
    await tester.tap(find.byKey(const Key('tab/chats')));
    await settle(tester);
    expect(find.text('PI-3'), findsOneWidget);
    expect(find.textContaining('Не забудьте тетради'), findsOneWidget);
    expect(find.text('2'), findsWidgets);
    await unmount(tester);
  });

  testWidgets('student: a phone number blocks sending without dropping the keyboard', (tester) async {
    final (be, _) = await signedIn(tester, 'student');
    be.overrides['GET /chats/7/messages'] = (_) => [];
    be.overrides['GET /chats/7/pinned'] = (_) => [];
    be.overrides['POST /chats/7/read'] = (_) => {'ok': true};
    Object? sent;
    be.overrides['POST /chats/7/messages'] = (r) {
      sent = r.body;
      return {'id': 99, 'chat_id': 7, 'sender_id': 1, 'sender_name': 'Арман Ахметов', 'kind': 'text', 'text': 'Добрый вечер', 'at': DateTime.now().toUtc().toIso8601String()};
    };
    await tester.tap(find.byKey(const Key('tab/chats')));
    await settle(tester);
    await tester.tap(find.text('PI-3'));
    await settle(tester);
    if (find.text('Понятно').evaluate().isNotEmpty) {
      await tester.tap(find.text('Понятно'));
      await settle(tester, 10);
    }
    final composer = find.byKey(const Key('composer'));
    await tester.tap(composer);
    await tester.enterText(composer, 'Мой номер +7 701 234 56 78');
    await tester.pump();
    expect(find.text('Номер телефона в сообщении'), findsOneWidget);
    // The field kept its state and focus when the warning appeared above it.
    final editable = tester.widget<EditableText>(find.descendant(of: composer, matching: find.byType(EditableText)));
    expect(editable.focusNode.hasFocus, isTrue);
    expect(editable.controller.text, 'Мой номер +7 701 234 56 78');
    await tester.tap(find.byKey(const Key('send')));
    await tester.pump();
    expect(sent, isNull);
    await tester.tap(find.text('Убрать номер'));
    await tester.pump();
    expect(find.text('Мой номер'), findsOneWidget);
    expect(find.text('Номер телефона в сообщении'), findsNothing);
    await tester.tap(find.byKey(const Key('send')));
    await settle(tester, 10);
    expect(sent, contains('Мой номер'));
    await unmount(tester);
  });

  testWidgets('server rejection of a message is shown; staff position tags the sender', (tester) async {
    final (be, _) = await signedIn(tester, 'student');
    final at = DateTime.now().toUtc().toIso8601String();
    be.overrides['GET /chats/7/messages'] = (_) => [
          {'id': 5, 'chat_id': 7, 'sender_id': 60, 'sender_name': 'Динара Сапарова', 'sender_kind': 'staff', 'sender_position': 'Менеджер', 'kind': 'text', 'text': 'Добрый день', 'at': at}
        ];
    be.overrides['GET /chats/7/pinned'] = (_) => [];
    be.overrides['POST /chats/7/read'] = (_) => {'ok': true};
    be.overrides['POST /chats/7/messages'] = (_) => throw const _Reject();
    await tester.tap(find.byKey(const Key('tab/chats')));
    await settle(tester);
    await tester.tap(find.text('PI-3'));
    await settle(tester);
    if (find.text('Понятно').evaluate().isNotEmpty) {
      await tester.tap(find.text('Понятно'));
      await settle(tester, 10);
    }
    expect(find.textContaining('Менеджер'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('composer')), 'пишите мне восемь семь ноль один');
    await tester.pump();
    await tester.tap(find.byKey(const Key('send')));
    await settle(tester, 10);
    expect(find.text('Сообщение не отправлено'), findsOneWidget);
    expect(find.text('Нельзя отправлять номера телефонов'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('composer')), 'хорошо');
    await tester.pump();
    expect(find.text('Сообщение не отправлено'), findsNothing);
    await unmount(tester);
  });

  testWidgets('books: owned and still needed for the level', (tester) async {
    final (be, _) = await signedIn(tester, 'parent');
    be.overrides['GET /students/3/books'] = (_) => {
          'items': [
            {'at': '2026-09-02T10:00:00Z', 'book_id': 1, 'title': 'Family & Friends 2 — Class Book', 'qty': 1, 'price': '6500.00'}
          ],
          'needed': [
            {'id': 2, 'title': 'Family & Friends 2 — Workbook', 'price': 4500}
          ],
        };
    await tester.tap(find.byKey(const Key('tab/profile')));
    await settle(tester);
    await tester.tap(find.text('Учебники'));
    await settle(tester);
    expect(find.text('Нужны для уровня'), findsOneWidget);
    expect(find.text('Family & Friends 2 — Workbook'), findsOneWidget);
    expect(find.text('Уже есть'), findsOneWidget);
    expect(find.text('Family & Friends 2 — Class Book'), findsOneWidget);
    expect(find.textContaining('6'), findsWidgets);
    await unmount(tester);
  });

  testWidgets("parent's chats are grouped by about_student_id", (tester) async {
    final (be, _) = await signedIn(tester, 'parent');
    final at = DateTime.now().toUtc().toIso8601String();
    be.overrides['GET /chats'] = (_) => [
          {'id': 21, 'kind': 'direct', 'title': 'Динара Сапарова', 'unread': 0, 'about_student_id': 4,
           'other_user': {'id': 60, 'full_name': 'Динара Сапарова', 'kind': 'staff', 'position': 'Менеджер'},
           'last_message': {'text': 'Про Алию', 'at': at}},
          {'id': 22, 'kind': 'direct', 'title': 'Офис', 'unread': 0,
           'other_user': {'id': 61, 'full_name': 'Офис', 'kind': 'staff'}, 'last_message': {'text': 'Общее', 'at': at}},
        ];
    await tester.tap(find.byKey(const Key('tab/chats')));
    await settle(tester);
    final alia = tester.getTopLeft(find.text('АЛИЯ · PI-3')).dy;
    final school = tester.getTopLeft(find.text('ФИЛИАЛ САМАЛ')).dy;
    final aboutAlia = tester.getTopLeft(find.text('Про Алию')).dy;
    final general = tester.getTopLeft(find.text('Общее')).dy;
    expect(alia < aboutAlia && aboutAlia < school && school < general, isTrue);
    expect(find.textContaining('АРМАН ·'), findsNothing);
    await unmount(tester);
  });

  testWidgets('parent switches the app to Kazakh in the profile', (tester) async {
    await signedIn(tester, 'parent');
    await tester.tap(find.byKey(const Key('tab/profile')));
    await settle(tester);
    // the language switch sits below the fold on a phone: bring it above the tab bar
    await tester.drag(find.byType(Scrollable).first, const Offset(0, -400));
    await settle(tester);
    await tester.tap(find.text('Қаз'));
    await settle(tester);
    expect(find.text('Басты'), findsWidgets);
    expect(find.text('Тіл'), findsOneWidget);
    await unmount(tester);
  });
  testWidgets('a message author can be blocked from the message menu and unblocked in the profile', (tester) async {
    final (be, _) = await signedIn(tester, 'parent');
    final at = DateTime.now().toUtc().toIso8601String();
    final blocked = <Map<String, Object?>>[];
    be.overrides['GET /chats/7/messages'] = (_) => [
          {'id': 5, 'chat_id': 7, 'sender_id': 60, 'sender_name': 'Динара Сапарова', 'sender_kind': 'staff', 'kind': 'text', 'text': 'Грубое сообщение', 'at': at},
          {'id': 6, 'chat_id': 7, 'sender_id': 61, 'sender_name': 'Айгерим Нурланова', 'sender_kind': 'staff', 'kind': 'text', 'text': 'Не забудьте тетради', 'at': at},
        ];
    be.overrides['GET /chats/7/pinned'] = (_) => [];
    be.overrides['POST /chats/7/read'] = (_) => {'ok': true};
    String? sent;
    be.overrides['POST /chats/blocks'] = (r) {
      sent = r.body;
      blocked.add({'id': 60, 'full_name': 'Динара Сапарова', 'kind': 'staff', 'position': 'Менеджер', 'at': at});
      return blocked.last;
    };
    be.overrides['GET /chats/blocks'] = (_) => blocked;
    be.overrides['DELETE /chats/blocks/60'] = (_) {
      blocked.clear();
      return null;
    };

    await tester.tap(find.byKey(const Key('tab/chats')));
    await settle(tester);
    await tester.tap(find.text('PI-3'));
    await settle(tester);
    if (find.text('Понятно').evaluate().isNotEmpty) {
      await tester.tap(find.text('Понятно'));
      await settle(tester, 10);
    }
    await tester.longPress(find.text('Грубое сообщение'));
    await settle(tester, 10);
    await tester.tap(find.text('Заблокировать автора'));
    await settle(tester, 10);
    expect(find.text('Заблокировать Динара Сапарова?'), findsOneWidget);
    await tester.tap(find.text('Заблокировать'));
    await settle(tester, 10);
    expect(sent, contains('"user_id":60'));
    expect(find.text('Грубое сообщение'), findsNothing);
    expect(find.text('Не забудьте тетради'), findsOneWidget);

    // Profile → «Заблокированные» → unblock
    GoRouter.of(tester.element(find.text('Не забудьте тетради'))).pop();
    await settle(tester);
    await tester.tap(find.byKey(const Key('tab/profile')));
    await settle(tester);
    await tester.scrollUntilVisible(find.text('Заблокированные'), 200, scrollable: find.byType(Scrollable).first);
    await tester.ensureVisible(find.text('Заблокированные'));
    await settle(tester);
    await tester.tap(find.text('Заблокированные'));
    await settle(tester);
    expect(find.text('Динара Сапарова'), findsOneWidget);
    await tester.tap(find.text('Разблокировать'));
    await settle(tester);
    expect(blocked, isEmpty);
    expect(find.text('Вы никого не заблокировали'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('profile opens the map of courses, the news and the about page', (tester) async {
    final (be, _) = await signedIn(tester, 'parent');
    be.overrides['GET /portal/students/3/map'] = (_) => {
          'percent': 40,
          'finish_on': '2027-08-20',
          'levels': [
            {'id': 1, 'name': 'Beginner', 'lessons': 36, 'lessons_done': 36, 'state': 'done'},
            {'id': 2, 'name': 'Elementary', 'color': '#1A6FD1', 'lessons': 48, 'lessons_done': 12, 'state': 'current', 'finish_on': '2027-03-10', 'group': 'EL-5'},
            {'id': 3, 'name': 'Pre-Intermediate', 'lessons': 48, 'lessons_done': 0, 'state': 'next', 'finish_on': '2027-08-20'},
          ],
        };
    be.overrides['GET /news'] = (_) => {
          'items': [
            {'id': 9, 'kind': 'announcement', 'title': 'Каникулы', 'body': 'Школа закрыта 16 декабря', 'published_at': '2026-12-04T10:00:00Z', 'files': [
              {'key': 'a.jpg', 'name': 'афиша.jpg', 'kind': 'image', 'url': '/api/files/a.jpg'},
              {'key': 'b.pdf', 'name': 'График.pdf', 'kind': 'file', 'url': '/api/files/b.pdf'},
            ]}
          ]
        };
    be.overrides['GET /about'] = (_) => {
          'socials': [{'kind': 'telegram', 'url': 'https://t.me/+oCiVflyEzFowMjBi'}],
          'docs': [
            {
              'id': 1,
              'title': 'О школе',
              'blocks': [
                {'t': 'h', 'level': 1, 'text': 'One English'},
                {'t': 'h', 'level': 2, 'text': 'Контакты'},
                {'t': 'p', 'runs': [{'text': 'Телефоны:', 'b': true}, {'text': ' +7 747 333 35 36'}]},
                {'t': 'list', 'ordered': false, 'items': [[{'text': 'Instagram: '}, {'text': '@1eng.kz', 'href': 'https://instagram.com/1eng.kz/'}]]},
                {'t': 'table', 'rows': [[[{'text': 'Филиал'}], [{'text': 'Адрес'}]], [[{'text': 'Север'}], [{'text': 'ул. Рыскулова 72/8'}]]]},
              ],
            }
          ]
        };
    await tester.tap(find.byKey(const Key('tab/profile')));
    await settle(tester);
    await tester.tap(find.text('Карта обучения'));
    await settle(tester);
    expect(find.text('Этап 2 из 3'), findsOneWidget);
    expect(find.text('Сейчас здесь'), findsOneWidget);
    expect(find.text('Уроков: 12 из 48 · EL-5'), findsOneWidget);
    expect(find.text('Пройден'), findsOneWidget);
    expect(find.text('Финиш'), findsOneWidget);
    GoRouter.of(tester.element(find.text('Финиш'))).pop();
    await settle(tester);
    // the news and the about page live under «О школе» together with the social networks
    await tester.scrollUntilVisible(find.text('О школе'), 100, scrollable: find.byType(Scrollable).first);
    await tester.ensureVisible(find.text('О школе'));
    await settle(tester);
    await tester.tap(find.text('О школе'));
    await settle(tester);
    expect(find.text('МЫ В СОЦСЕТЯХ'), findsOneWidget);
    expect(find.text('Telegram'), findsOneWidget);
    await tester.tap(find.text('Новости и объявления'));
    await settle(tester);
    expect(find.text('Каникулы'), findsOneWidget);
    expect(find.text('Объявление'), findsOneWidget);
    expect(find.byKey(const Key('news/pic/9')), findsOneWidget);
    expect(find.text('График.pdf'), findsOneWidget);
    GoRouter.of(tester.element(find.text('Каникулы'))).pop();
    await settle(tester);
    await tester.tap(find.text('Информация о школе'));
    await settle(tester);
    expect(find.text('One English'), findsOneWidget);
    expect(find.text('Контакты'), findsOneWidget);
    expect(find.text('Телефоны'), findsOneWidget);
    expect(find.text('Север'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('the week shows the Speaking Club of the branch beside the own lessons', (tester) async {
    final (be, _) = await signedIn(tester, 'student');
    final at = DateTime.now().toUtc().add(const Duration(hours: 2));
    be.overrides['GET /portal/students/3/clubs'] = (_) => [
          {
            'id': 501,
            'starts_at': at.toIso8601String(),
            'ends_at': at.add(const Duration(hours: 1)).toIso8601String(),
            'group': 'Speaking Club',
            'room': '3',
            'teacher': 'Айгерим Нурланова',
            'status': 'planned',
            'club': true,
          }
        ];
    await tester.tap(find.byKey(const Key('tab/schedule')));
    await settle(tester);
    expect(find.text('Speaking Club'), findsWidgets);
    await unmount(tester);
  });
}

/// Makes the fake backend answer 400 with a reason, as the server does for a student's phone number.
class _Reject implements Exception {
  const _Reject();

}
