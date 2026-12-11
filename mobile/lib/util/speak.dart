import 'package:flutter_tts/flutter_tts.dart';

/// English words aloud with the device's own voice (owner, 11.12.2026). A device without an English voice stays silent.
class Speaker {
  Speaker._();
  static FlutterTts? _tts;
  static bool off = false; // tests switch the voice off

  static Future<void> say(String text, {bool slow = false}) async {
    if (off) return;
    try {
      final tts = _tts ??= FlutterTts();
      await tts.stop();
      await tts.setLanguage('en-GB');
      await tts.setSpeechRate(slow ? 0.25 : 0.45);
      await tts.speak(text.replaceAll(RegExp(r'\(.*?\)'), ' '));
    } catch (_) {
      // no voice on this device
    }
  }
}
