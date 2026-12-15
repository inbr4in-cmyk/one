import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// The red number on the app icon, like in WhatsApp (owner, 15.12.2026): unread notifications and chat messages.
/// A push brings the number from the server; the app corrects it whenever the counters change (something was read).
/// iPhone only: Android shows the dot from the notifications themselves.
class AppBadge {
  static const _channel = MethodChannel('oe/badge');
  static int? _last;

  static Future<void> set(int n) async {
    if (kIsWeb || !Platform.isIOS || n < 0 || n == _last) return;
    _last = n;
    try {
      await _channel.invokeMethod<void>('set', n);
    } catch (_) {
      _last = null; // not there (tests, an old build): try again next time
    }
  }
}
