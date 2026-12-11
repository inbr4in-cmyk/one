import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../api/models.dart';
import '../api/oe_api.dart';
import '../l10n/l10n.dart';
import '../state/session.dart';
import '../ui/theme.dart';
import '../ui/widgets.dart';
import '../util/speak.dart';

enum _Tab { learn, list, test }

/// The words of a homework (owner, 11.12.2026): cards with the transcription and the voice, the list, a check taken once.
class WordsScreen extends StatefulWidget {
  const WordsScreen({super.key, required this.homeworkId, required this.topicId});
  final int homeworkId;
  final int topicId;

  @override
  State<WordsScreen> createState() => _WordsScreenState();
}

class _WordsScreenState extends State<WordsScreen> {
  _Tab _tab = _Tab.learn;
  VocabTopic? _topic;
  List<int> _pile = [];
  bool _shown = false;

  List<VocabQuestion>? _qs;
  List<int?> _answers = [];
  int _qi = 0;
  bool _busy = false;
  String? _error;

  void _take(VocabTopic t) {
    if (identical(_topic, t)) return;
    _topic = t;
    _pile = List.generate(t.words.length, (i) => i);
    _shown = false;
  }

  void _step(bool know) {
    setState(() {
      final first = _pile.removeAt(0);
      if (!know) _pile.add(first);
      _shown = false;
    });
    if (_pile.isNotEmpty) Speaker.say(_topic!.words[_pile.first].en);
  }

  String _tr(String? ru, String? kk) {
    final kz = Localizations.localeOf(context).languageCode == 'kk';
    return (kz ? (kk ?? ru) : (ru ?? kk)) ?? '';
  }

  Future<void> _begin(int studentId) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final qs = await context.read<OeApi>().vocabStart(studentId, widget.homeworkId, widget.topicId);
      if (!mounted) return;
      setState(() {
        _qs = qs;
        _answers = List.filled(qs.length, null);
        _qi = 0;
      });
      if (qs.isNotEmpty && qs.first.kind == 'audio') Speaker.say(qs.first.say ?? '');
    } catch (e) {
      if (mounted) setState(() => _error = errorText(context, e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _next(int studentId) async {
    final qs = _qs!;
    if (_qi < qs.length - 1) {
      setState(() => _qi++);
      if (qs[_qi].kind == 'audio') Speaker.say(qs[_qi].say ?? '');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await context.read<OeApi>().vocabFinish(studentId, widget.homeworkId, widget.topicId, _answers);
      if (!mounted) return;
      setState(() {
        _qs = null;
        _topic!
          ..done = true
          ..score = r['score'] as int?
          ..total = r['total'] as int?
          ..review = parseList(r['review'], VocabReview.fromJson);
      });
    } catch (e) {
      if (mounted) setState(() => _error = errorText(context, e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final s = context.watch<Session>();
    final c = s.child;
    return Scaffold(
      appBar: NavBar(backLabel: t.navHomework, title: _topic?.title ?? t.vcTitle),
      body: c == null
          ? const SizedBox()
          : Loader<VocabTopic>(
              key: ValueKey('words-${c.id}-${widget.homeworkId}-${widget.topicId}'),
              load: () => context.read<OeApi>().vocab(c.id, widget.homeworkId, widget.topicId),
              builder: (context, topic, reload) {
                _take(topic);
                return PageList(children: [
                  if (_qs == null) ...[
                    OeSegmented<_Tab>(
                      value: _tab,
                      onChanged: (v) => setState(() => _tab = v),
                      options: [(_Tab.learn, t.vcLearn), (_Tab.list, t.vcList), (_Tab.test, t.vcTest)],
                    ),
                    const SizedBox(height: 12),
                  ],
                  if (_qs != null)
                    _quiz(context, c.id)
                  else if (_tab == _Tab.learn)
                    _learn(context)
                  else if (_tab == _Tab.list)
                    _list(context)
                  else
                    _test(context, c.id, s.isStudent),
                ]);
              },
            ),
    );
  }

  Widget _learn(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final topic = _topic!;
    if (_pile.isEmpty) {
      return OeCard(
        child: Column(children: [
          Text(t.vcAllKnown, style: display(18, color: oe.brandInk)),
          const SizedBox(height: 12),
          OeButton(t.vcRestart, kind: BtnKind.tonal, onPressed: () => setState(() => _pile = List.generate(topic.words.length, (i) => i))),
          const SizedBox(height: 8),
          OeButton(t.vcTest, onPressed: () => setState(() => _tab = _Tab.test)),
        ]),
      );
    }
    final w = topic.words[_pile.first];
    return OeCard(
      key: const Key('word-card'),
      padding: const EdgeInsets.fromLTRB(16, 20, 16, 16),
      child: Column(children: [
        Text('${topic.words.length - _pile.length + 1} / ${topic.words.length}', style: TextStyle(fontSize: 13, color: oe.muted)),
        const SizedBox(height: 10),
        Text(w.en, textAlign: TextAlign.center, style: display(30, color: oe.brandInk, height: 1.2)),
        if (w.ipa != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(w.ipa!, style: TextStyle(fontSize: 19, color: oe.muted))),
        const SizedBox(height: 14),
        Row(children: [
          Expanded(child: OeButton(t.vcListen, key: const Key('word-listen'), kind: BtnKind.red, small: true, onPressed: () => Speaker.say(w.en))),
          const SizedBox(width: 8),
          Expanded(child: OeButton(t.vcSlow, kind: BtnKind.tonal, small: true, onPressed: () => Speaker.say(w.en, slow: true))),
        ]),
        const SizedBox(height: 14),
        if (_shown) ...[
          if (w.ru != null) Text(w.ru!, textAlign: TextAlign.center, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600)),
          if (w.kk != null) Text(w.kk!, textAlign: TextAlign.center, style: TextStyle(fontSize: 16, color: oe.muted)),
          if (w.ex != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(w.ex!, textAlign: TextAlign.center, style: TextStyle(fontSize: 13, color: oe.muted))),
        ] else
          OeButton(t.vcShow, key: const Key('word-show'), kind: BtnKind.ghost, small: true, onPressed: () => setState(() => _shown = true)),
        const SizedBox(height: 16),
        Row(children: [
          Expanded(child: OeButton(t.vcAgain, key: const Key('word-again'), kind: BtnKind.tonal, onPressed: () => _step(false))),
          const SizedBox(width: 10),
          Expanded(child: OeButton(t.vcKnow, key: const Key('word-know'), onPressed: () => _step(true))),
        ]),
      ]),
    );
  }

  Widget _list(BuildContext context) {
    final oe = context.oe;
    return OeCard(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
      child: Column(children: [
        for (final w in _topic!.words)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text.rich(TextSpan(children: [
                    TextSpan(text: w.en, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700)),
                    if (w.ipa != null) TextSpan(text: '  ${w.ipa}', style: TextStyle(fontSize: 13, color: oe.muted)),
                  ])),
                  Text([w.ru, w.kk].whereType<String>().join(' · '), style: TextStyle(fontSize: 13, color: oe.muted)),
                ]),
              ),
              IconButton(icon: Icon(Icons.volume_up_rounded, color: oe.brandInk), tooltip: context.t.vcListen, onPressed: () => Speaker.say(w.en)),
            ]),
          ),
      ]),
    );
  }

  Widget _test(BuildContext context, int studentId, bool student) {
    final t = context.t;
    final oe = context.oe;
    final topic = _topic!;
    if (topic.done) {
      return OeCard(
        key: const Key('words-result'),
        child: Column(children: [
          Text(t.vcResult, style: TextStyle(fontSize: 13, color: oe.muted)),
          Text('${topic.score ?? 0} / ${topic.total ?? 0}', style: display(38, color: oe.brandInk)),
          const SizedBox(height: 8),
          for (final r in topic.review ?? const <VocabReview>[])
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 5),
              child: Row(children: [
                Icon(r.ok ? Icons.check_circle_rounded : Icons.cancel_rounded, size: 18, color: r.ok ? oe.ok : oe.red),
                const SizedBox(width: 8),
                Expanded(child: Text('${r.en}  ·  ${_tr(r.ru, r.kk)}', style: const TextStyle(fontSize: 14))),
              ]),
            ),
        ]),
      );
    }
    return OeCard(
      child: Column(children: [
        Text(t.vcStartText(topic.questions), textAlign: TextAlign.center, style: const TextStyle(fontSize: 15, height: 1.4)),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: oe.red))),
        const SizedBox(height: 14),
        if (student)
          OeButton(t.vcStart, key: const Key('words-start'), kind: BtnKind.red, loading: _busy, onPressed: () => _begin(studentId))
        else
          Text(t.vcOnlyStudent, textAlign: TextAlign.center, style: TextStyle(color: oe.muted)),
      ]),
    );
  }

  Widget _quiz(BuildContext context, int studentId) {
    final t = context.t;
    final oe = context.oe;
    final qs = _qs!;
    final q = qs[_qi];
    final title = switch (q.kind) { 'tr2en' => t.vcTr2en, 'audio' => t.vcAudio, _ => t.vcEn2tr };
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(t.vcQ(_qi + 1, qs.length), style: TextStyle(fontSize: 13, color: oe.muted)),
      const SizedBox(height: 6),
      ClipRRect(
        borderRadius: BorderRadius.circular(3),
        child: LinearProgressIndicator(value: (_qi + (_answers[_qi] != null ? 1 : 0)) / qs.length, minHeight: 6, color: oe.red, backgroundColor: oe.line),
      ),
      const SizedBox(height: 12),
      OeCard(
        key: const Key('words-quiz'),
        child: Column(children: [
          Text(title, style: TextStyle(fontSize: 13, color: oe.muted)),
          const SizedBox(height: 8),
          if (q.kind == 'en2tr') ...[
            Text(q.en ?? '', textAlign: TextAlign.center, style: display(28, color: oe.brandInk, height: 1.2)),
            if (q.ipa != null) Text(q.ipa!, style: TextStyle(fontSize: 18, color: oe.muted)),
          ] else if (q.kind == 'tr2en')
            Text(_tr(q.ru, q.kk), textAlign: TextAlign.center, style: display(22, color: oe.brandInk, height: 1.25))
          else
            OeButton(t.vcListen, kind: BtnKind.red, small: true, onPressed: () => Speaker.say(q.say ?? '')),
        ]),
      ),
      const SizedBox(height: 10),
      for (var i = 0; i < q.options.length; i++)
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: OeCard(
            key: Key('word-opt-$i'),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
            border: _answers[_qi] == i ? oe.brandInk : null,
            onTap: () => setState(() => _answers[_qi] = i),
            child: Text(q.kind == 'en2tr' ? _tr(q.options[i].ru, q.options[i].kk) : q.options[i].en,
                style: TextStyle(fontSize: 15, fontWeight: _answers[_qi] == i ? FontWeight.w700 : FontWeight.w500)),
          ),
        ),
      if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(_error!, style: TextStyle(color: oe.red))),
      OeButton(_qi == qs.length - 1 ? t.vcFinish : t.vcNext,
          key: const Key('word-next'), loading: _busy, onPressed: _answers[_qi] == null ? null : () => _next(studentId)),
    ]);
  }
}
