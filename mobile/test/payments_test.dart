import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:one_english/api/api_client.dart';
import 'package:one_english/api/secret_store.dart';
import 'package:one_english/screens/payments.dart';

import 'support/app_harness.dart';
import 'support/fake_backend.dart';

const pay = 'https://pay.kaspi.kz/pay/dqtkmhws';

/// A parent with two children of one branch; [debt] makes the first child owe two lessons.
Future<FakeBackend> openPayments(WidgetTester tester, {String? payUrl, bool debt = false}) async {
  final be = FakeBackend(kind: 'parent')..payUrl = payUrl;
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

  testWidgets('nothing owed: «Оплатить через Kaspi» opens the branch link at once', (tester) async {
    await openPayments(tester, payUrl: pay);
    await tester.tap(find.byKey(const Key('pay-kaspi')));
    await settle(tester);
    expect(opened, [Uri.parse(pay)]);
    await unmount(tester);
  });

  testWidgets('a debt: «Оплатить» offers Kaspi.kz first, and it opens the link', (tester) async {
    await openPayments(tester, payUrl: pay, debt: true);
    expect(find.byKey(const Key('pay-kaspi')), findsNothing); // the debt card carries the button
    expect(find.text('Оплатить'), findsOneWidget);
    await tester.tap(find.byKey(const Key('pay-debt')));
    await settle(tester);
    expect(find.text('Kaspi.kz'), findsOneWidget);
    await tester.tap(find.text('Kaspi.kz'));
    await settle(tester);
    expect(opened, [Uri.parse(pay)]);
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
