import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'screens_test.dart' show signedIn;
import 'support/app_harness.dart';

void main() {
  testWidgets('student plays «Найди пару» to the reward', (tester) async {
    final (be, _) = await signedIn(tester, 'student');
    be.overrides['GET /portal/games/3'] = (_) => {
          'coins': 7, 'earned_today': 1, 'per_day': 5, 'daily_done': false,
          'reward': {'scramble': 1, 'pairs': 1, 'search': 1, 'daily': 2}
        };
    final found = <String>[];
    Map<String, dynamic> round() => {
          'id': 9, 'game': 'pairs', 'total': 2, 'correct': found.length, 'finished': false,
          'left': ['cat', 'dog'], 'right': ['собака', 'кошка'], 'found': [...found], 'mistakes': 0
        };
    be.overrides['POST /portal/games/3/rounds'] = (_) => round();
    be.overrides['POST /portal/games/rounds/9/check'] = (r) {
      final b = (jsonDecode(r.body) as Map).cast<String, dynamic>();
      final ok = (b['en'] == 'cat' && b['ru'] == 'кошка') || (b['en'] == 'dog' && b['ru'] == 'собака');
      if (ok) found.add(b['en'] as String);
      return {...round(), 'ok': ok};
    };
    be.overrides['POST /portal/games/rounds/9/finish'] = (_) => {
          'won': true, 'coins': 1, 'correct': 2, 'total': 2, 'seconds': 12, 'earned_today': 2, 'per_day': 5, 'balance': 8, 'answers': ['cat', 'dog']
        };
    // games are opened from «Коины»: the home tile, then «Заработать коины»
    GoRouter.of(tester.element(find.byKey(const Key('tab/home')))).push('/coins');
    await settle(tester);
    await tester.tap(find.byKey(const Key('earn-coins')));
    await settle(tester);
    expect(find.text('1 из 5 коинов'), findsOneWidget);
    expect(find.text('Слово дня'), findsOneWidget);
    await tester.tap(find.byKey(const Key('game-pairs')));
    await settle(tester);
    await tester.tap(find.text('cat'));
    await tester.tap(find.text('собака')); // a wrong pair first
    await settle(tester, 40);
    expect(found, isEmpty);
    for (final (en, ru) in [('cat', 'кошка'), ('dog', 'собака')]) {
      await tester.tap(find.text(en));
      await tester.pump();
      await tester.tap(find.text(ru));
      await settle(tester, 40);
    }
    expect(find.text('Отлично!'), findsOneWidget);
    expect(find.text('+1'), findsOneWidget);
    expect(find.text('2/5'), findsOneWidget);
    await unmount(tester);
  });

  testWidgets('student joins the class quiz by code and answers', (tester) async {
    final (be, _) = await signedIn(tester, 'student');
    be.overrides['GET /portal/games/3'] = (_) => {
          'coins': 0, 'earned_today': 0, 'per_day': 5, 'daily_done': true,
          'reward': {'scramble': 1, 'pairs': 1, 'search': 1, 'daily': 2}
        };
    String? code;
    int? choice;
    be.overrides['POST /portal/quiz/join'] = (r) {
      code = (jsonDecode(r.body) as Map)['code'] as String?;
      return {'game_id': 4};
    };
    be.overrides['GET /portal/quiz/games/4'] = (_) => {
          'id': 4, 'title': 'Past Simple', 'status': 'question', 'q_index': 0, 'total': 10, 'left_ms': 15000, 'players': 6,
          'score': 0, 'right': 0, 'place': 1, 'choice': choice, 'points': null,
          'question': {'text': 'Yesterday I ___ to the cinema.', 'options': ['go', 'went', 'gone', 'goes'], 'seconds': 20, 'correct': null}
        };
    be.overrides['POST /portal/quiz/games/4/answer'] = (r) {
      choice = (jsonDecode(r.body) as Map)['choice'] as int?;
      return {'accepted': true};
    };
    // games are opened from «Коины»: the home tile, then «Заработать коины»
    GoRouter.of(tester.element(find.byKey(const Key('tab/home')))).push('/coins');
    await settle(tester);
    await tester.tap(find.byKey(const Key('earn-coins')));
    await settle(tester);
    await tester.ensureVisible(find.byKey(const Key('quiz-code')));
    await tester.enterText(find.byKey(const Key('quiz-code')), '123456');
    await tester.tap(find.text('Войти'));
    await settle(tester);
    expect(code, '123456');
    expect(find.text('Yesterday I ___ to the cinema.'), findsOneWidget);
    await tester.tap(find.byKey(const Key('quiz-opt-1')));
    await settle(tester);
    expect(choice, 1);
    expect(find.text('Ответ принят'), findsOneWidget);
    await unmount(tester);
  });
}
