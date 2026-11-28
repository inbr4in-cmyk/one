import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../api/models.dart';
import '../api/oe_api.dart';
import '../l10n/l10n.dart';
import '../state/session.dart';
import '../ui/icons.dart';
import '../ui/theme.dart';
import '../ui/widgets.dart';
import 'shell.dart';

int _n(Object? v) => v is num ? v.toInt() : 0;
List<String> _strings(Object? v) => v is List ? v.map((e) => '$e').toList() : const [];
String _mmss(int s) => '${(s ~/ 60).toString().padLeft(2, '0')}:${(s % 60).toString().padLeft(2, '0')}';

const _games = ['scramble', 'pairs', 'search', 'daily'];
const _tags = {'scramble': 'Ab', 'pairs': '⇄', 'search': '▦', 'daily': '?'};
const _tints = {
  'scramble': Color(0xFF2F6FED),
  'pairs': Color(0xFF1FA85A),
  'search': Color(0xFF9A55E8),
  'daily': Color(0xFFF2A516),
};

String _title(BuildContext c, String g) => switch (g) {
      'scramble' => c.t.gmScramble,
      'pairs' => c.t.gmPairs,
      'search' => c.t.gmSearch,
      _ => c.t.gmDaily,
    };

String _about(BuildContext c, String g) => switch (g) {
      'scramble' => c.t.gmScrambleD,
      'pairs' => c.t.gmPairsD,
      'search' => c.t.gmSearchD,
      _ => c.t.gmDailyD,
    };

class _Balance extends StatelessWidget {
  const _Balance(this.coins);
  final int coins;

  @override
  Widget build(BuildContext context) {
    final oe = context.oe;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(color: oe.coin100, borderRadius: BorderRadius.circular(999)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        const Coin(size: 16),
        const SizedBox(width: 6),
        Text('$coins', style: TextStyle(fontWeight: FontWeight.w700, color: oe.ink)),
      ]),
    );
  }
}

/// English word games and the class quiz (owner, 28.11.2026). The words, the checks and the coins are the server's;
/// the app shows a round and sends every answer.
class GamesScreen extends StatelessWidget {
  const GamesScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    final c = s.child;
    return Column(children: [
      TabHeader(context.t.navGames, actions: [if (!s.isParent) avatarAction(context)]),
      const ChildSwitcher(),
      if (c == null)
        const Expanded(child: NoChild())
      else
        Expanded(
          child: Loader<Json>(
            key: ValueKey('games-${c.id}'),
            load: () => context.read<OeApi>().gamesHub(c.id),
            builder: (context, hub, reload) => _Hub(child: c, hub: hub, reload: reload),
          ),
        ),
    ]);
  }
}

class _Hub extends StatefulWidget {
  const _Hub({required this.child, required this.hub, required this.reload});
  final Child child;
  final Json hub;
  final Future<void> Function() reload;

  @override
  State<_Hub> createState() => _HubState();
}

class _HubState extends State<_Hub> {
  final _code = TextEditingController();
  bool _joining = false;

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _play(String game) async {
    await context.push('/games/play/$game');
    if (mounted) await widget.reload();
  }

  Future<void> _join() async {
    final code = _code.text.trim();
    if (code.length < 4 || _joining) return;
    setState(() => _joining = true);
    try {
      final id = await context.read<OeApi>().quizJoin(widget.child.id, code);
      if (!mounted) return;
      _code.clear();
      await context.push('/games/quiz/$id');
    } catch (e) {
      if (mounted) toastError(context, e);
    } finally {
      if (mounted) setState(() => _joining = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final hub = widget.hub;
    final earned = _n(hub['earned_today']);
    final perDay = _n(hub['per_day']);
    final reward = (hub['reward'] as Map?)?.cast<String, dynamic>() ?? const <String, dynamic>{};
    return RefreshIndicator(
      onRefresh: widget.reload,
      child: ListView(padding: const EdgeInsets.fromLTRB(16, 4, 16, 24), children: [
        Container(
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(
            gradient: LinearGradient(colors: [oe.hero, oe.hero2], begin: Alignment.topLeft, end: Alignment.bottomRight),
            borderRadius: BorderRadius.circular(18),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(child: Text(t.gmToday, style: TextStyle(color: oe.onHero2, fontSize: 13))),
              _Balance(_n(hub['coins'])),
            ]),
            const SizedBox(height: 6),
            Text('$earned ${t.qzOf} $perDay ${t.gmCoinsOf}', style: display(20, color: OeColors.white)),
            const SizedBox(height: 10),
            ClipRRect(
              borderRadius: BorderRadius.circular(3),
              child: LinearProgressIndicator(
                value: perDay > 0 ? (earned / perDay).clamp(0, 1).toDouble() : 0,
                minHeight: 6,
                backgroundColor: const Color(0x38FFFFFF),
                valueColor: const AlwaysStoppedAnimation(Color(0xFFF2A516)),
              ),
            ),
          ]),
        ),
        const SizedBox(height: 12),
        for (final g in _games) ...[
          OeCard(
            key: Key('game-$g'),
            padding: const EdgeInsets.all(14),
            onTap: () => _play(g),
            child: Row(children: [
              Container(
                width: 52,
                height: 52,
                alignment: Alignment.center,
                decoration: BoxDecoration(color: _tints[g], borderRadius: BorderRadius.circular(14)),
                child: Text(_tags[g]!, style: const TextStyle(color: OeColors.white, fontWeight: FontWeight.w800, fontSize: 20)),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(_title(context, g), style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: oe.ink)),
                  const SizedBox(height: 2),
                  Text(_about(context, g), style: TextStyle(color: oe.muted, fontSize: 13)),
                ]),
              ),
              if (g == 'daily' && hub['daily_done'] == true)
                OeIcon('check', color: oe.ok, size: 20)
              else
                Text('+${_n(reward[g])}', style: TextStyle(fontWeight: FontWeight.w700, color: oe.coin)),
            ]),
          ),
          const SizedBox(height: 10),
        ],
        const SizedBox(height: 8),
        OeCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(t.qzJoinTitle, style: TextStyle(fontWeight: FontWeight.w700, color: oe.ink)),
            const SizedBox(height: 10),
            Row(children: [
              Expanded(
                child: TextField(
                  key: const Key('quiz-code'),
                  controller: _code,
                  keyboardType: TextInputType.number,
                  maxLength: 8,
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700, letterSpacing: 4),
                  decoration: InputDecoration(counterText: '', hintText: t.qzCode, isDense: true),
                  onSubmitted: (_) => _join(),
                ),
              ),
              const SizedBox(width: 8),
              OeButton(t.qzJoin, kind: BtnKind.red, expand: false, loading: _joining, onPressed: _join),
            ]),
          ]),
        ),
      ]),
    );
  }
}

// ---------------------------------------------------------------- a round

class GamePlayScreen extends StatefulWidget {
  const GamePlayScreen({super.key, required this.game});
  final String game;

  @override
  State<GamePlayScreen> createState() => _GamePlayState();
}

class _GamePlayState extends State<GamePlayScreen> {
  Json? _round;
  Json? _result;
  Object? _error;
  bool _busy = false;
  final _watch = Stopwatch();
  Timer? _tick;

  // «Собери слово», «Слово дня»
  int _idx = 0;
  List<int> _picked = [];
  bool? _shown; // the last check: right or wrong, while it is on the screen
  String? _answer;

  // «Найди пару»
  String? _en, _ru;
  final _foundRu = <String>{};
  (String, String)? _wrong;

  // «Поиск слов»
  (int, int)? _from;
  final _foundCells = <String>{};
  Set<String> _bad = {};

  int get _studentId => context.read<Session>().child!.id;
  OeApi get _api => context.read<OeApi>();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _start());
  }

  @override
  void dispose() {
    _tick?.cancel();
    super.dispose();
  }

  Future<void> _start() async {
    setState(() {
      _error = null;
      _round = null;
      _result = null;
      _idx = 0;
      _picked = [];
      _shown = null;
      _answer = null;
      _en = _ru = null;
      _foundRu.clear();
      _wrong = null;
      _from = null;
      _foundCells.clear();
      _bad = {};
    });
    try {
      final r = await _api.gameStart(_studentId, widget.game);
      if (!mounted) return;
      final items = (r['items'] as List?) ?? const [];
      final open = items.indexWhere((x) => (x as Map)['done'] == null);
      setState(() {
        _round = r;
        _idx = open < 0 ? 0 : open;
      });
      _watch
        ..reset()
        ..start();
      _tick?.cancel();
      _tick = Timer.periodic(const Duration(seconds: 1), (_) => mounted ? setState(() {}) : null);
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  Future<void> _finish() async {
    final r = _round;
    if (r == null) return;
    _tick?.cancel();
    _watch.stop();
    try {
      final out = await _api.gameFinish(_n(r['id']));
      if (mounted) setState(() => _result = out);
      if (mounted) unawaited(context.read<Session>().reloadPortal());
    } catch (e) {
      if (mounted) toastError(context, e);
    }
  }

  Future<Json?> _check(Json body) async {
    if (_busy || _round == null) return null;
    setState(() => _busy = true);
    try {
      final out = await _api.gameCheck(_n(_round!['id']), body);
      if (mounted) setState(() => _round = out);
      return out;
    } catch (e) {
      if (mounted) toastError(context, e);
      return null;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Map<String, dynamic>? get _item {
    final items = (_round?['items'] as List?) ?? const [];
    return _idx < items.length ? (items[_idx] as Map).cast<String, dynamic>() : null;
  }

  Future<void> _checkWord() async {
    final it = _item;
    if (it == null) return;
    final letters = _strings(it['letters']);
    if (_picked.length != letters.length) return;
    final out = await _check({'i': _idx, 'answer': _picked.map((i) => letters[i]).join()});
    if (out == null || !mounted) return;
    final now = ((out['items'] as List)[_idx] as Map).cast<String, dynamic>();
    final ok = out['ok'] == true;
    setState(() {
      _shown = ok;
      _answer = now['done'] == null ? null : now['answer'] as String?;
    });
    await Future<void>.delayed(Duration(milliseconds: ok ? 700 : (now['done'] == null ? 900 : 1600)));
    if (!mounted) return;
    setState(() {
      _shown = null;
      _answer = null;
      _picked = [];
    });
    if (now['done'] == null) return; // «Слово дня»: one more try
    if (_idx + 1 < _n(out['total'])) {
      setState(() => _idx++);
    } else {
      await _finish();
    }
  }

  Future<void> _pair(bool english, String v) async {
    if (_busy || _wrong != null) return;
    setState(() {
      if (english) {
        _en = _en == v ? null : v;
      } else {
        _ru = _ru == v ? null : v;
      }
    });
    final en = _en, ru = _ru;
    if (en == null || ru == null) return;
    final out = await _check({'en': en, 'ru': ru});
    if (out == null || !mounted) return;
    if (out['ok'] == true) {
      setState(() {
        _foundRu.add(ru);
        _en = _ru = null;
      });
      if (_n(out['correct']) == _n(out['total'])) {
        await Future<void>.delayed(const Duration(milliseconds: 500));
        if (mounted) await _finish();
      }
    } else {
      setState(() => _wrong = (en, ru));
      await Future<void>.delayed(const Duration(milliseconds: 600));
      if (mounted) {
        setState(() {
          _wrong = null;
          _en = _ru = null;
        });
      }
    }
  }

  Future<void> _cell(int r, int c) async {
    if (_busy) return;
    final from = _from;
    if (from == null || (r != from.$1 && c != from.$2) || (r == from.$1 && c == from.$2)) {
      setState(() => _from = (r, c));
      return;
    }
    final cells = <List<int>>[];
    if (r == from.$1) {
      for (var x = (c < from.$2 ? c : from.$2); x <= (c > from.$2 ? c : from.$2); x++) {
        cells.add([r, x]);
      }
    } else {
      for (var y = (r < from.$1 ? r : from.$1); y <= (r > from.$1 ? r : from.$1); y++) {
        cells.add([y, c]);
      }
    }
    setState(() => _from = null);
    final out = await _check({'cells': cells});
    if (out == null || !mounted) return;
    final keys = cells.map((p) => '${p[0]}:${p[1]}').toSet();
    if (out['ok'] == true) {
      setState(() => _foundCells.addAll(keys));
      if (_n(out['correct']) == _n(out['total'])) {
        await Future<void>.delayed(const Duration(milliseconds: 500));
        if (mounted) await _finish();
      }
    } else {
      setState(() => _bad = keys);
      await Future<void>.delayed(const Duration(milliseconds: 500));
      if (mounted) setState(() => _bad = {});
    }
  }

  @override
  Widget build(BuildContext context) {
    final oe = context.oe;
    final res = _result;
    if (res != null) return _Reward(result: res, canRepeat: widget.game != 'daily', onAgain: _start);
    final r = _round;
    return Scaffold(
      backgroundColor: oe.paper,
      appBar: NavBar(title: _title(context, widget.game)),
      body: SafeArea(
        child: _error != null
            ? ErrorState(error: _error!, onRetry: _start)
            : r == null
                ? const Padding(padding: EdgeInsets.all(16), child: Skeleton(lines: 5))
                : ReadableWidth(
                    child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: switch (widget.game) {
                      'pairs' => _pairs(context, r),
                      'search' => _search(context, r),
                      _ => _scramble(context, r),
                    }),
                  ),
      ),
    );
  }

  Widget _prompt(BuildContext context, String cap, String word) {
    final oe = context.oe;
    return OeCard(
      padding: const EdgeInsets.symmetric(vertical: 22, horizontal: 16),
      child: Column(children: [
        Text(cap.toUpperCase(), style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, letterSpacing: .7, color: oe.red)),
        const SizedBox(height: 6),
        Text(word, textAlign: TextAlign.center, style: display(26, color: oe.brandInk, weight: FontWeight.w700)),
      ]),
    );
  }

  List<Widget> _scramble(BuildContext context, Json r) {
    final t = context.t;
    final oe = context.oe;
    final total = _n(r['total']);
    final items = (r['items'] as List?) ?? const [];
    if (r['finished'] == true && items.isNotEmpty) {
      final it = (items.first as Map).cast<String, dynamic>();
      return [_prompt(context, t.gmDaily, '${it['answer'] ?? ''}\n${it['ru'] ?? ''}')];
    }
    final it = _item;
    if (it == null) return const [];
    final letters = _strings(it['letters']);
    final daily = widget.game == 'daily';
    final shown = _shown;
    final (bg, fg) = shown == null ? (oe.surface, oe.brandInk) : (shown ? (oe.ok100, oe.ok) : (oe.red100, oe.red));
    return [
      if (!daily) ...[
        ClipRRect(
          borderRadius: BorderRadius.circular(3),
          child: LinearProgressIndicator(
              value: total > 0 ? _idx / total : 0, minHeight: 6, backgroundColor: oe.line, valueColor: AlwaysStoppedAnimation(oe.red)),
        ),
        const SizedBox(height: 14),
      ],
      _prompt(context, daily ? '${t.gmTries}: ${_n(r['tries_left'])}' : '${t.gmTranslate} · ${_idx + 1} ${t.qzOf} $total', '${it['ru']}'),
      const SizedBox(height: 18),
      Wrap(alignment: WrapAlignment.center, spacing: 6, runSpacing: 6, children: [
        for (var k = 0; k < letters.length; k++)
          GestureDetector(
            onTap: shown != null || k >= _picked.length ? null : () => setState(() => _picked = [..._picked]..removeAt(k)),
            child: Container(
              width: 34,
              height: 44,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: k < _picked.length ? bg : Colors.transparent,
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: k < _picked.length ? fg : oe.line, width: 2),
              ),
              child: Text(k < _picked.length ? letters[_picked[k]].toUpperCase() : '',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: fg)),
            ),
          ),
      ]),
      if (shown == false && _answer != null) ...[
        const SizedBox(height: 10),
        Text(_answer!.toUpperCase(),
            textAlign: TextAlign.center, style: TextStyle(fontWeight: FontWeight.w800, letterSpacing: 2, color: oe.ok)),
      ],
      const SizedBox(height: 22),
      Wrap(alignment: WrapAlignment.center, spacing: 10, runSpacing: 10, children: [
        for (var i = 0; i < letters.length; i++)
          Opacity(
            opacity: _picked.contains(i) ? .3 : 1,
            child: Material(
              color: oe.surface,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: BorderSide(color: oe.line)),
              child: InkWell(
                key: Key('tile-$i'),
                borderRadius: BorderRadius.circular(14),
                onTap: shown != null || _picked.contains(i) ? null : () => setState(() => _picked = [..._picked, i]),
                child: SizedBox(
                  width: 52,
                  height: 56,
                  child: Center(
                      child: Text(letters[i].toUpperCase(),
                          style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800, color: oe.brandInk))),
                ),
              ),
            ),
          ),
      ]),
      const SizedBox(height: 22),
      OeButton(t.gmCheck,
          kind: BtnKind.red, loading: _busy, onPressed: _picked.length == letters.length && shown == null ? _checkWord : null),
    ];
  }

  Widget _meta(BuildContext context, String left, String right) {
    final st = TextStyle(color: context.oe.muted, fontSize: 14);
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Row(children: [Expanded(child: Text(left, style: st)), Text(right, style: st.copyWith(fontWeight: FontWeight.w700))]),
    );
  }

  List<Widget> _pairs(BuildContext context, Json r) {
    final t = context.t;
    final oe = context.oe;
    final found = _strings(r['found']).toSet();
    Widget tile(String w, bool english) {
      final done = english ? found.contains(w) : _foundRu.contains(w);
      final sel = english ? _en == w : _ru == w;
      final bad = _wrong != null && (english ? _wrong!.$1 == w : _wrong!.$2 == w);
      final (bg, fg, line) = done
          ? (oe.ok100, oe.ok, oe.ok)
          : bad
              ? (oe.red100, oe.red, oe.red)
              : sel
                  ? (oe.navy100, oe.brandInk, oe.primary)
                  : (oe.surface, english ? oe.ink : oe.muted, oe.line);
      return Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: Material(
          color: bg,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: BorderSide(color: line, width: 1.5)),
          child: InkWell(
            borderRadius: BorderRadius.circular(14),
            onTap: done ? null : () => _pair(english, w),
            child: Container(
              constraints: const BoxConstraints(minHeight: 54),
              alignment: Alignment.center,
              padding: const EdgeInsets.all(8),
              child: Text(w,
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 16, fontWeight: english ? FontWeight.w700 : FontWeight.w500, color: fg)),
            ),
          ),
        ),
      );
    }

    return [
      _meta(context, '${t.gmFound} ${_n(r['correct'])} ${t.qzOf} ${_n(r['total'])}', _mmss(_watch.elapsed.inSeconds)),
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: Column(children: [for (final w in _strings(r['left'])) tile(w, true)])),
        const SizedBox(width: 10),
        Expanded(child: Column(children: [for (final w in _strings(r['right'])) tile(w, false)])),
      ]),
    ];
  }

  List<Widget> _search(BuildContext context, Json r) {
    final t = context.t;
    final oe = context.oe;
    final grid = _strings(r['grid']);
    final found = _strings(r['found']).toSet();
    final size = grid.length;
    return [
      _meta(context, '${t.gmTopic}: ${r['topic'] ?? ''}', '${t.gmFound} ${_n(r['correct'])} ${t.qzOf} ${_n(r['total'])}'),
      Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: OeCard(
            padding: const EdgeInsets.all(10),
            child: GridView.count(
              crossAxisCount: size == 0 ? 1 : size,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 5,
              crossAxisSpacing: 5,
              children: [
                for (var y = 0; y < size; y++)
                  for (var x = 0; x < grid[y].length; x++)
                    Builder(builder: (context) {
                      final k = '$y:$x';
                      final sel = _from != null && _from!.$1 == y && _from!.$2 == x;
                      final (bg, fg) = sel
                          ? (oe.primary, oe.onPrimary)
                          : _bad.contains(k)
                              ? (oe.red100, oe.red)
                              : _foundCells.contains(k)
                                  ? (oe.ok100, oe.ok)
                                  : (oe.navy50, oe.brandInk);
                      return GestureDetector(
                        key: Key('cell-$y-$x'),
                        onTap: () => _cell(y, x),
                        child: Container(
                          alignment: Alignment.center,
                          decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(9)),
                          child: Text(grid[y][x].toUpperCase(), style: TextStyle(fontSize: 17, fontWeight: FontWeight.w800, color: fg)),
                        ),
                      );
                    }),
              ],
            ),
          ),
        ),
      ),
      const SizedBox(height: 14),
      Wrap(alignment: WrapAlignment.center, spacing: 8, runSpacing: 8, children: [
        for (final w in _strings(r['words']))
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            decoration: BoxDecoration(
              color: found.contains(w) ? oe.ok100 : oe.surface,
              borderRadius: BorderRadius.circular(999),
              border: Border.all(color: found.contains(w) ? Colors.transparent : oe.line),
            ),
            child: Text(w,
                style: TextStyle(
                    fontWeight: FontWeight.w600,
                    color: found.contains(w) ? oe.ok : oe.ink,
                    decoration: found.contains(w) ? TextDecoration.lineThrough : null)),
          ),
      ]),
      const SizedBox(height: 12),
      Text(t.gmSearchHow, textAlign: TextAlign.center, style: TextStyle(color: oe.muted, fontSize: 13)),
    ];
  }
}

class _Reward extends StatelessWidget {
  const _Reward({required this.result, required this.canRepeat, required this.onAgain});
  final Json result;
  final bool canRepeat;
  final VoidCallback onAgain;

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final coins = _n(result['coins']);
    final won = result['won'] == true;
    Widget stat(String v, String label) => Expanded(
          child: Container(
            margin: const EdgeInsets.symmetric(horizontal: 4),
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 4),
            decoration: BoxDecoration(color: const Color(0x1AFFFFFF), borderRadius: BorderRadius.circular(14)),
            child: Column(children: [
              FittedBox(child: Text(v, style: display(20, color: OeColors.white))),
              const SizedBox(height: 2),
              Text(label, textAlign: TextAlign.center, style: const TextStyle(color: Color(0xBFFFFFFF), fontSize: 12)),
            ]),
          ),
        );
    return Scaffold(
      body: Container(
        width: double.infinity,
        decoration: BoxDecoration(
            gradient: LinearGradient(colors: [oe.hero2, oe.hero], begin: Alignment.topCenter, end: Alignment.bottomCenter)),
        child: SafeArea(
          child: ReadableWidth(
            child: Padding(
              padding: const EdgeInsets.all(20),
              child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                TweenAnimationBuilder<double>(
                  tween: Tween(begin: context.reduceMotion ? 1 : .3, end: 1),
                  duration: context.motion(500),
                  curve: Curves.elasticOut,
                  builder: (_, v, child) => Transform.scale(scale: v, child: child),
                  child: Container(
                    key: const Key('reward-coin'),
                    width: 112,
                    height: 112,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      shape: BoxShape.circle,
                      color: coins > 0 ? const Color(0xFFF2A516) : const Color(0x24FFFFFF),
                      border: coins > 0 ? Border.all(color: const Color(0xFFE0940E), width: 8) : null,
                    ),
                    child: Text(coins > 0 ? '+$coins' : (won ? '✓' : '…'),
                        style: display(34, color: coins > 0 ? const Color(0xFF7A4A00) : OeColors.white, weight: FontWeight.w800)),
                  ),
                ),
                const SizedBox(height: 20),
                Text(won ? t.gmWon : t.gmLost, style: display(24, color: OeColors.white)),
                if (won && coins == 0) ...[
                  const SizedBox(height: 8),
                  Text(t.gmCap, textAlign: TextAlign.center, style: const TextStyle(color: Color(0xCCFFFFFF))),
                ],
                const SizedBox(height: 20),
                Row(children: [
                  stat('${_n(result['correct'])}/${_n(result['total'])}', t.gmRight),
                  stat(_mmss(_n(result['seconds'])), t.gmTime),
                  stat('${_n(result['earned_today'])}/${_n(result['per_day'])}', t.gmCoinsToday),
                ]),
                const SizedBox(height: 22),
                if (canRepeat) OeButton(t.gmAgain, kind: BtnKind.red, onPressed: onAgain),
                TextButton(
                  onPressed: () => context.canPop() ? context.pop() : context.go('/games'),
                  child: Text(t.gmToList, style: const TextStyle(color: OeColors.white, fontWeight: FontWeight.w600)),
                ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------------------------------------------------------- the class quiz

const _quizTints = [Color(0xFF012169), Color(0xFFC8102E), Color(0xFF1F8F5A), Color(0xFFB9770A)];

class QuizPlayScreen extends StatefulWidget {
  const QuizPlayScreen({super.key, required this.id});
  final int id;

  @override
  State<QuizPlayScreen> createState() => _QuizPlayState();
}

class _QuizPlayState extends State<QuizPlayScreen> {
  Json? _st;
  Object? _error;
  int? _sent;
  DateTime _endsAt = DateTime.now();
  Timer? _poll, _clock;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _load();
      _poll = Timer.periodic(const Duration(seconds: 1), (_) => _load());
      _clock = Timer.periodic(const Duration(milliseconds: 250), (_) => mounted ? setState(() {}) : null);
    });
  }

  @override
  void dispose() {
    _poll?.cancel();
    _clock?.cancel();
    super.dispose();
  }

  Future<void> _load() async {
    final child = context.read<Session>().child;
    if (child == null) return;
    try {
      final s = await context.read<OeApi>().quizState(widget.id, child.id);
      if (!mounted) return;
      setState(() {
        if (_st == null || _n(_st!['q_index']) != _n(s['q_index'])) _sent = null;
        _st = s;
        _error = null;
        _endsAt = DateTime.now().add(Duration(milliseconds: _n(s['left_ms'])));
      });
      if (s['status'] == 'finished') _poll?.cancel();
    } catch (e) {
      if (mounted && _st == null) setState(() => _error = e);
    }
  }

  Future<void> _answer(int i) async {
    final child = context.read<Session>().child;
    if (child == null || _sent != null) return;
    setState(() => _sent = i);
    try {
      await context.read<OeApi>().quizAnswer(widget.id, child.id, i);
    } catch (_) {
      await _load();
    }
  }

  @override
  Widget build(BuildContext context) {
    final oe = context.oe;
    final st = _st;
    return Scaffold(
      backgroundColor: oe.paper,
      appBar: NavBar(title: st == null ? context.t.qzTitle : '${st['title'] ?? context.t.qzTitle}'),
      body: SafeArea(
        child: _error != null
            ? ErrorState(error: _error!, onRetry: _load)
            : st == null
                ? const Padding(padding: EdgeInsets.all(16), child: Skeleton(lines: 5))
                : ReadableWidth(
                    child: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), children: switch (st['status']) {
                      'lobby' => [_banner(context, [
                            Text('${st['title'] ?? ''}', textAlign: TextAlign.center, style: display(22, color: OeColors.white)),
                            const SizedBox(height: 8),
                            Text(context.t.qzYouIn, textAlign: TextAlign.center, style: const TextStyle(color: Color(0xCCFFFFFF))),
                            const SizedBox(height: 12),
                            Text('${context.t.qzPlayers}: ${_n(st['players'])}',
                                style: const TextStyle(color: OeColors.white, fontWeight: FontWeight.w600)),
                          ])],
                      'finished' => _final(context, st),
                      _ => _question(context, st),
                    }),
                  ),
      ),
    );
  }

  Widget _banner(BuildContext context, List<Widget> children) {
    final oe = context.oe;
    return Container(
      padding: const EdgeInsets.symmetric(vertical: 36, horizontal: 20),
      decoration: BoxDecoration(
        gradient: LinearGradient(colors: [oe.hero2, oe.hero], begin: Alignment.topLeft, end: Alignment.bottomRight),
        borderRadius: BorderRadius.circular(22),
      ),
      child: Column(children: children),
    );
  }

  List<Widget> _question(BuildContext context, Json st) {
    final t = context.t;
    final oe = context.oe;
    final q = (st['question'] as Map?)?.cast<String, dynamic>() ?? const <String, dynamic>{};
    final options = _strings(q['options']);
    final reveal = st['status'] == 'reveal';
    final correct = q['correct'] is num ? (q['correct'] as num).toInt() : null;
    final choice = st['choice'] is num ? (st['choice'] as num).toInt() : _sent;
    final left = reveal ? 0 : (_endsAt.difference(DateTime.now()).inMilliseconds / 1000).ceil().clamp(0, 999);
    final points = _n(st['points']);
    return [
      Row(children: [
        Expanded(child: Text('${_n(st['q_index']) + 1} / ${_n(st['total'])}', style: TextStyle(color: oe.muted, fontWeight: FontWeight.w700))),
        if (!reveal)
          Container(
            width: 46,
            height: 46,
            alignment: Alignment.center,
            decoration: BoxDecoration(color: left <= 5 ? oe.red : oe.primary, shape: BoxShape.circle),
            child: Text('$left', style: display(18, color: OeColors.white)),
          ),
        Expanded(
            child: Text('${_n(st['score'])}', textAlign: TextAlign.end, style: TextStyle(color: oe.muted, fontWeight: FontWeight.w700))),
      ]),
      const SizedBox(height: 12),
      OeCard(
        padding: const EdgeInsets.symmetric(vertical: 22, horizontal: 16),
        child: Text('${q['text'] ?? ''}',
            textAlign: TextAlign.center, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: oe.ink)),
      ),
      const SizedBox(height: 14),
      for (var i = 0; i < options.length; i++)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Opacity(
            opacity: reveal ? (i == correct || i == choice ? 1 : .35) : (choice != null && choice != i ? .35 : 1),
            child: Material(
              color: reveal ? (i == correct ? _quizTints[2] : (i == choice ? _quizTints[1] : _quizTints[i % 4])) : _quizTints[i % 4],
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16),
                side: choice == i ? BorderSide(color: oe.ink, width: 3) : BorderSide.none,
              ),
              child: InkWell(
                key: Key('quiz-opt-$i'),
                borderRadius: BorderRadius.circular(16),
                onTap: reveal || choice != null ? null : () => _answer(i),
                child: Container(
                  constraints: const BoxConstraints(minHeight: 64),
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  child: Row(children: [
                    Container(
                      width: 32,
                      height: 32,
                      alignment: Alignment.center,
                      decoration: BoxDecoration(color: const Color(0x38FFFFFF), borderRadius: BorderRadius.circular(9)),
                      child: Text('ABCD'[i], style: const TextStyle(color: OeColors.white, fontWeight: FontWeight.w700)),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                        child: Text(options[i],
                            style: const TextStyle(color: OeColors.white, fontSize: 17, fontWeight: FontWeight.w700))),
                  ]),
                ),
              ),
            ),
          ),
        ),
      if (!reveal && choice != null)
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Text(t.qzSent, textAlign: TextAlign.center, style: TextStyle(color: oe.muted, fontWeight: FontWeight.w600)),
        ),
      if (reveal)
        Container(
          margin: const EdgeInsets.only(top: 6),
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(color: points > 0 ? oe.ok100 : oe.red100, borderRadius: BorderRadius.circular(16)),
          child: Column(children: [
            Text(points > 0 ? '+$points' : (choice == null ? t.qzNoAnswer : t.qzWrong),
                style: display(22, color: points > 0 ? oe.ok : oe.red)),
            const SizedBox(height: 2),
            Text('${t.qzPlace} ${_n(st['place'])} ${t.qzOf} ${_n(st['players'])}', style: TextStyle(color: points > 0 ? oe.ok : oe.red)),
          ]),
        ),
    ];
  }

  List<Widget> _final(BuildContext context, Json st) {
    final t = context.t;
    final place = _n(st['place']);
    final top = (st['top'] as List?) ?? const [];
    final medal = switch (place) {
      1 => const Color(0xFFF2A516),
      2 => const Color(0xFFD5DBE6),
      3 => const Color(0xFFD9A273),
      _ => const Color(0x24FFFFFF),
    };
    return [
      _banner(context, [
        Container(
          width: 96,
          height: 96,
          alignment: Alignment.center,
          decoration: BoxDecoration(color: medal, shape: BoxShape.circle),
          child: Text('$place', style: display(40, color: place <= 3 ? const Color(0xFF3D2A00) : OeColors.white, weight: FontWeight.w800)),
        ),
        const SizedBox(height: 14),
        Text('${t.qzPlace} $place', style: display(22, color: OeColors.white)),
        const SizedBox(height: 6),
        Text('${_n(st['score'])} ${t.qzPoints} · ${t.gmRight} ${_n(st['right'])} ${t.qzOf} ${_n(st['total'])}',
            textAlign: TextAlign.center, style: const TextStyle(color: Color(0xCCFFFFFF))),
        const SizedBox(height: 14),
        for (var i = 0; i < top.length; i++)
          Container(
            margin: const EdgeInsets.only(bottom: 6),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            decoration: BoxDecoration(
              color: (top[i] as Map)['me'] == true ? const Color(0x3DFFFFFF) : const Color(0x1AFFFFFF),
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(children: [
              SizedBox(width: 22, child: Text('${i + 1}', style: const TextStyle(color: Color(0xB3FFFFFF)))),
              Expanded(
                  child: Text('${(top[i] as Map)['name'] ?? ''}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: OeColors.white, fontWeight: FontWeight.w700))),
              Text('${_n((top[i] as Map)['score'])}', style: const TextStyle(color: OeColors.white, fontWeight: FontWeight.w700)),
            ]),
          ),
        const SizedBox(height: 10),
        OeButton(t.gmToList, kind: BtnKind.red, onPressed: () => context.canPop() ? context.pop() : context.go('/games')),
      ]),
    ];
  }
}
