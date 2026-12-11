import '../api/models.dart';

final _re = RegExp(r'''(https?://|www\.|t\.me/|wa\.me/|instagram\.com/)[^\s<>"'«»]+''', caseSensitive: false);
final _tail = RegExp(r'[.,;:!?)\]}]+$');
final _glued = RegExp(r'[\w@.\-/]');

/// Plain text cut into runs; web addresses get an http(s) href, the rest stays text.
List<DocRun> linkRuns(String s) {
  final out = <DocRun>[];
  var last = 0;
  for (final m in _re.allMatches(s)) {
    final at = m.start;
    if (at < last) continue;
    if (at > 0 && _glued.hasMatch(s[at - 1])) continue;
    final raw = m[0]!.replaceFirst(_tail, '');
    final href = raw.toLowerCase().startsWith('http://') || raw.toLowerCase().startsWith('https://') ? raw : 'https://$raw';
    final u = Uri.tryParse(href);
    if (u == null || !(u.scheme == 'http' || u.scheme == 'https') || !u.host.contains('.')) continue;
    if (at > last) out.add(DocRun(s.substring(last, at)));
    out.add(DocRun(raw, href: href));
    last = at + raw.length;
  }
  if (last < s.length) out.add(DocRun(s.substring(last)));
  return out;
}
