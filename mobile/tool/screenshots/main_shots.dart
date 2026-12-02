// App Store screenshots: the offline demo app driven through a fixed list of screens.
//
// Run on a simulator with tool/screenshots/take.sh — it watches for the `SHOT <name>` lines printed here and
// captures the simulator screen each time. Nothing here talks to the network (same in-memory backend as the demo).
import 'package:flutter/material.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:one_english/api/oe_api.dart';
import 'package:one_english/api/secret_store.dart';
import 'package:one_english/app.dart';
import 'package:one_english/demo/demo_backend.dart';
import 'package:one_english/router.dart';
import 'package:one_english/state/counters.dart';
import 'package:one_english/state/lock.dart';
import 'package:one_english/state/realtime.dart';
import 'package:one_english/state/session.dart';
import 'package:one_english/state/settings.dart';

const _locale = String.fromEnvironment('SHOT_LOCALE', defaultValue: 'ru');

/// (role, route, file name) in App Store order.
const _shots = [
  ('parent', '/home', '01-parent-home'),
  ('parent', '/schedule', '02-schedule'),
  ('parent', '/chats/7', '04-chat'),
  ('parent', '/payments', '06-payments'),
  ('student', '/homework', '03-homework'),
  ('student', '/coins', '05-coins'),
  ('student', '/progress', '07-progress'),
];

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await initializeDateFormatting();
  // ignore: invalid_use_of_visible_for_testing_member
  SharedPreferences.setMockInitialValues({'locale': _locale, 'theme': 'light', 'chatRules': true});
  final settings = Settings(await SharedPreferences.getInstance());
  final backend = DemoBackend();
  final secrets = MemorySecretStore();
  final api = OeApi(DemoApiClient(secrets: secrets, backend: backend));
  final lock = LockController(secrets, settings);
  final session = Session(api: api, settings: settings, lock: lock);
  final realtime = Realtime(api);
  final counters = Counters(api, session, realtime);
  session.onSignedIn.add(() async => counters.start());
  session.onSigningOut.add(() async => counters.stop());
  final router = buildRouter(session, lock);

  runApp(OeApp(
    api: api,
    settings: settings,
    session: session,
    lock: lock,
    realtime: realtime,
    counters: counters,
    router: router,
  ));
  await session.boot();

  String? role;
  for (final (who, route, name) in _shots) {
    if (who != role) {
      if (role != null) await session.signOut();
      final phone = backend.phoneOf(who);
      await session.requestCode(phone);
      await session.verifyCode(phone, DemoBackend.code);
      session.pinOffered();
      settings.chatRulesSeen = true; // one-time chat rules sheet would cover the chat
      if (session.needsRules) await session.acceptRules();
      role = who;
    }
    router.go(route);
    await Future<void>.delayed(const Duration(seconds: 4)); // data loaded, animations done
    debugPrint('SHOT $name');
    await Future<void>.delayed(const Duration(seconds: 3)); // the watcher takes the screenshot
  }
  debugPrint('SHOTS DONE');
}
