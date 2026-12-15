import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:one_english/api/api_client.dart';
import 'package:one_english/api/secret_store.dart';
import 'package:one_english/screens/payments.dart';

import 'support/app_harness.dart';
import 'support/fake_backend.dart';

const pay = 'https://pay.kaspi.kz/pay/dqtkmhws';

/// A parent with two children of one branch; [debt] makes the first child owe two lessons.
Future<FakeBackend> openPayments(WidgetTester tester, {String? payUrl, bool debt = false, void Function(FakeBackend)? before}) async {
  final be = FakeBackend(kind: 'parent')..payUrl = payUrl;
  before?.call(be);
  for (final id in [3, 4]) {
    final owes = debt && id == 3;
    be.overrides['GET /portal/students/$id/payments'] = (_) => {
          'lessons_left': owes ? -2 : 5,
          'money_balance': 0,
          'debt_lessons': owes ? 2 : 0,
          'lesson_price': 3000,
          'blocked': false,
          'items': <Object>[],
        };
  }
  final store = MemorySecretStore();
  await store.write(ApiClient.refreshKey, 'r1');
  await pumpApp(tester, be, store: store);
  await tester.tap(find.byKey(const Key('tab/payments')));
  await settle(tester);
  return be;
}

void main() {
  final opened = <Uri>[];
  setUp(() {
    opened.clear();
    openPayLink = (u) async {
      opened.add(u);
      return true;
    };
  });

  testWidgets('nothing owed: the child, then the amount with the warning; the branch is told before Kaspi opens', (tester) async {
    final be = await openPayments(tester, payUrl: pay);
    final started = <Map<String, dynamic>>[];
    (int, int)? pending;
    be.overrides['POST /portal/students/4/kaspi-pay'] = (r) {
      started.add(be.bodies.last);
      pending = (77, be.bodies.last['amount'] as int);
      return {'pay_url': pay, 'request': {'id': 77, 'amount': pending!.$2, 'state': 'opened'}};
    };
    be.overrides['GET /portal/students/4/kaspi-pay'] = (_) => {'pending': pending == null ? null : {'id': pending!.$1, 'amount': pending!.$2}};
    final answers = <Object?>[];
    be.overrides['POST /portal/kaspi-pay/77/answer'] = (_) {
      answers.add(be.bodies.last['paid']);
      pending = null;
      return {'request': {'id': 77, 'state': 'paid'}};
    };

    await tester.tap(find.byKey(const Key('pay-kaspi')));
    await settle(tester);
    expect(find.text('За кого оплата?'), findsOneWidget); // two children: whose payment it is comes first
    await tester.tap(find.text('Алия').last);
    await settle(tester);
    expect(find.text('Важно: после оплаты вернитесь в приложение'), findsOneWidget);
    await tester.tap(find.byKey(const Key('kaspi-go')));
    await settle(tester);
    expect(find.text('Введите сумму от 100 ₸'), findsOneWidget);
    expect(opened, isEmpty);
    await tester.enterText(find.byKey(const Key('kaspi-amount')), '30000');
    await tester.tap(find.byKey(const Key('kaspi-go')));
    await settle(tester);
    expect(started, [{'amount': 30000}]);
    expect(opened, [Uri.parse(pay)]);

    // back from Kaspi: «Вы оплатили?»
    expect(find.byKey(const Key('kaspi-pending-77')), findsOneWidget);
    expect(find.textContaining('Вы оплатили 30'), findsOneWidget);
    await tester.tap(find.byKey(const Key('kaspi-yes-77')));
    await settle(tester);
    expect(answers, [true]);
    expect(find.byKey(const Key('kaspi-pending-77')), findsNothing);
    expect(find.text('Спасибо! Филиал проверит поступление и отметит оплату.'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('a debt: «Оплатить» → Kaspi.kz asks the amount (the debt filled in), then opens the link', (tester) async {
    final be = await openPayments(tester, payUrl: pay, debt: true);
    be.overrides['POST /portal/students/3/kaspi-pay'] = (_) => {'pay_url': pay, 'request': {'id': 5, 'amount': 6000, 'state': 'opened'}};
    expect(find.byKey(const Key('pay-kaspi')), findsNothing); // the debt card carries the button
    expect(find.text('Оплатить'), findsOneWidget);
    await tester.tap(find.byKey(const Key('pay-debt')));
    await settle(tester);
    expect(find.text('Kaspi.kz'), findsOneWidget);
    await tester.tap(find.text('Kaspi.kz'));
    await settle(tester);
    expect(opened, isEmpty); // not before the amount and the warning
    expect(tester.widget<TextField>(find.byKey(const Key('kaspi-amount'))).controller!.text, '6000');
    await tester.tap(find.byKey(const Key('kaspi-go')));
    await settle(tester);
    expect(be.bodies.where((b) => b['amount'] == 6000), hasLength(1));
    expect(opened, [Uri.parse(pay)]);
    await unmount(tester);
  });

  testWidgets('a pending Kaspi payment answered «Нет» goes away', (tester) async {
    var asked = true;
    final be = await openPayments(tester, payUrl: pay, before: (be) {
      be.overrides['GET /portal/students/3/kaspi-pay'] = (_) => {'pending': asked ? {'id': 9, 'amount': 15000} : null};
      be.overrides['POST /portal/kaspi-pay/9/answer'] = (_) {
        asked = false;
        return {'request': {'id': 9, 'state': 'not_paid'}};
      };
    });
    expect(find.byKey(const Key('kaspi-pending-9')), findsOneWidget);
    await tester.tap(find.byKey(const Key('kaspi-no-9')));
    await settle(tester);
    expect(be.bodies.where((b) => b['paid'] == false), hasLength(1));
    expect(find.byKey(const Key('kaspi-pending-9')), findsNothing);
    await unmount(tester);
  });

  testWidgets('no link set for the branch: no Kaspi, the old way to pay stays', (tester) async {
    await openPayments(tester, debt: true);
    expect(find.byKey(const Key('pay-kaspi')), findsNothing);
    expect(find.text('Как оплатить'), findsOneWidget);
    await tester.tap(find.byKey(const Key('pay-debt')));
    await settle(tester);
    expect(find.text('Kaspi.kz'), findsNothing);
    expect(find.text('Написать менеджеру'), findsOneWidget);
    expect(opened, isEmpty);
    await unmount(tester);
  });
}
