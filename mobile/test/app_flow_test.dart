import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:one_english/api/api_client.dart';
import 'package:one_english/api/secret_store.dart';

import 'support/app_harness.dart';
import 'support/fake_backend.dart';

void main() {
  testWidgets('parent signs in with the phone and the six digits of the number and sees the children', (tester) async {
    final be = FakeBackend();
    final h = await pumpApp(tester, be);
    expect(find.text('Вход'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('phone')), '7052000001');
    await tester.pump();
    expect(find.text('705 200 00 01'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('password')), '111111');
    await tester.tap(find.byKey(const Key('sign-in')));
    await settle(tester);
    expect(be.requests.last.url.path, '/api/auth/portal/login');
    expect(be.bodies.last['phone'], '+77052000001');
    expect(find.text('Неверный номер или пароль'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('password')), '234500');
    await tester.tap(find.byKey(const Key('sign-in')));
    await settle(tester);

    // A PIN is offered right after the first sign-in.
    expect(find.text('Придумайте PIN-код'), findsOneWidget);
    await tester.tap(find.text('Не сейчас'));
    await settle(tester);

    expect(find.textContaining('Гульнара'), findsWidgets);
    expect(find.textContaining('Арман'), findsWidgets);
    expect(find.textContaining('Алия'), findsWidgets);
    expect(await h.store.read(ApiClient.refreshKey), 'r1');
    await unmount(tester);
  });

  testWidgets('the first sign-in asks for an own password before the app opens', (tester) async {
    final be = FakeBackend(ownPassword: false);
    final store = MemorySecretStore();
    await store.write(ApiClient.refreshKey, 'r1');
    await pumpApp(tester, be, store: store);
    expect(find.text('Придумайте свой пароль'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('pwd-old')), '234500');
    await tester.enterText(find.byKey(const Key('pwd-new')), 'Kitap2026');
    await tester.enterText(find.byKey(const Key('pwd-again')), 'Kitap2027');
    await tester.tap(find.byKey(const Key('pwd-save')));
    await settle(tester);
    expect(find.text('Пароли не совпадают'), findsOneWidget);
    expect(be.requests.where((r) => r.url.path == '/api/auth/password'), isEmpty);
    await tester.enterText(find.byKey(const Key('pwd-again')), 'Kitap2026');
    await tester.tap(find.byKey(const Key('pwd-save')));
    await settle(tester);
    expect(be.bodies.any((b) => b['new_password'] == 'Kitap2026'), isTrue);
    expect(find.text('Придумайте свой пароль'), findsNothing);
    expect(find.textContaining('Гульнара'), findsWidgets);
    await unmount(tester);
  });

  testWidgets('narrow screen (360×800) renders the login without overflow', (tester) async {
    await pumpApp(tester, FakeBackend(), size: const Size(360, 800));
    expect(find.text('Войти'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await unmount(tester);
  });

  testWidgets('updated rules block the app until accepted', (tester) async {
    final be = FakeBackend(rulesAccepted: '1.0', rulesVersion: '2.0', kind: 'student');
    final store = MemorySecretStore();
    await store.write(ApiClient.refreshKey, 'r1');
    await pumpApp(tester, be, store: store);
    expect(find.text('Правила обновились'), findsOneWidget);
    final accept = find.byKey(const Key('accept-rules'));
    await tester.tap(accept);
    await settle(tester, 5);
    expect(be.requests.where((r) => r.url.path == '/api/consents'), isEmpty);
    await tester.tap(find.byKey(const Key('agree')));
    await tester.pump();
    await tester.tap(accept);
    await settle(tester);
    expect(be.bodies[be.requests.indexWhere((r) => r.url.path == '/api/consents')]['document_id'], 9);
    expect(find.textContaining('Привет, Арман'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('blocked student: banner on home, homework closed', (tester) async {
    final be = FakeBackend(kind: 'student', blocked: true);
    final store = MemorySecretStore();
    await store.write(ApiClient.refreshKey, 'r1');
    await pumpApp(tester, be, store: store);
    expect(find.text('Доступ приостановлен'), findsWidgets);
    await tester.tap(find.byKey(const Key('tab/homework')));
    await settle(tester);
    expect(find.text('К оплате'), findsWidgets);
    expect(be.requests.where((r) => r.url.path.endsWith('/homework')), isEmpty);
    await unmount(tester);
  });
}
