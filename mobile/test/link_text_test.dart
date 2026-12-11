import 'package:flutter_test/flutter_test.dart';
import 'package:one_english/util/link_text.dart';

void main() {
  test('addresses in a news text become links, the rest stays text', () {
    final r = linkRuns('Запись: https://forms.gle/abc?x=1. Канал t.me/oneenglish, сайт www.1eng.kz!\nПочта a@www.mail.kz javascript:alert(1)');
    final links = [for (final x in r) if (x.href != null) x.href];
    expect(links, ['https://forms.gle/abc?x=1', 'https://t.me/oneenglish', 'https://www.1eng.kz']);
    expect(r.map((x) => x.text).join(), contains('javascript:alert(1)'));
    expect(r.map((x) => x.text).join().length, 'Запись: https://forms.gle/abc?x=1. Канал t.me/oneenglish, сайт www.1eng.kz!\nПочта a@www.mail.kz javascript:alert(1)'.length);
    expect(linkRuns('просто текст').single.href, isNull);
    expect(linkRuns(''), isEmpty);
  });
}
