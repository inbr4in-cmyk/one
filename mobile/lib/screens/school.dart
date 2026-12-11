import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api/models.dart';
import '../api/oe_api.dart';
import '../l10n/l10n.dart';
import '../state/session.dart';
import '../state/settings.dart';
import '../ui/icons.dart';
import '../ui/media.dart';
import '../ui/theme.dart';
import '../ui/widgets.dart';
import '../util/format.dart';
import '../util/link_text.dart';
import 'shell.dart';

Color? _hex(String? v) {
  if (v == null) return null;
  final m = RegExp(r'^#([0-9a-fA-F]{6})$').firstMatch(v.trim());
  return m == null ? null : Color(int.parse('FF${m.group(1)}', radix: 16));
}

/// «Мои стадии» — the courses in the order they are studied: passed, the one the student is at now with how far he
/// is, the ones ahead with the dates he is expected to reach them.
class MapScreen extends StatelessWidget {
  const MapScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final s = context.watch<Session>();
    final c = s.child;
    return Scaffold(
      appBar: NavBar(backLabel: t.navHome, title: s.isParent ? t.mapTitle : t.myStages, subtitle: s.isParent ? c?.firstName : null),
      body: c == null
          ? const NoChild()
          : Column(children: [
              const ChildSwitcher(),
              Expanded(
                child: Loader<LearningMap>(
                  key: ValueKey('map-${c.id}'),
                  load: () => context.read<OeApi>().learningMap(c.id),
                  builder: (context, d, reload) => _MapBody(map: d, reload: reload),
                ),
              ),
            ]),
    );
  }
}

class _MapBody extends StatelessWidget {
  const _MapBody({required this.map, required this.reload});
  final LearningMap map;
  final Future<void> Function() reload;

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final locale = context.watch<Settings>().locale;
    final cur = map.current;
    if (map.levels.isEmpty) {
      return PageList(onRefresh: reload, children: [EmptyState(icon: 'level', title: t.mapEmpty)]);
    }
    final stage = cur == null ? 0 : map.levels.indexOf(cur) + 1;
    return PageList(onRefresh: reload, children: [
      if (cur != null)
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [oe.hero, oe.hero2]),
            borderRadius: BorderRadius.circular(OeStyle.cardRadius),
          ),
          child: Row(children: [
            SizedBox(
              width: 68,
              height: 68,
              child: Stack(alignment: Alignment.center, children: [
                SizedBox.expand(
                  child: CircularProgressIndicator(
                    value: map.percent / 100,
                    strokeWidth: 7,
                    backgroundColor: const Color(0x38FFFFFF),
                    valueColor: AlwaysStoppedAnimation(oe.red),
                  ),
                ),
                Text('${map.percent}%', style: display(14, color: OeColors.white)),
              ]),
            ),
            const SizedBox(width: 14),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(t.mapStage(stage, map.levels.length), style: TextStyle(fontSize: 12.5, color: oe.onHero2)),
                const SizedBox(height: 2),
                Text(cur.name, style: display(19, color: OeColors.white)),
                if (map.finishOn != null) ...[
                  const SizedBox(height: 2),
                  Text(t.mapFinishAll(monthYear(map.finishOn!, locale)), style: TextStyle(fontSize: 12.5, color: oe.onHero2)),
                ],
              ]),
            ),
          ]),
        ),
      OeCard(
        child: Column(children: [
          for (var i = 0; i < map.levels.length; i++) _Stop(level: map.levels[i], index: i + 1, locale: locale),
          _Stop.goal(finishOn: map.finishOn, locale: locale),
        ]),
      ),
    ]);
  }
}

class _Stop extends StatelessWidget {
  const _Stop({required MapLevel this.level, required this.index, required this.locale}) : finishOn = null;
  const _Stop.goal({required this.finishOn, required this.locale})
      : level = null,
        index = 0;
  final MapLevel? level;
  final int index;
  final DateTime? finishOn;
  final String locale;

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final x = level;
    final done = x?.state == 'done';
    final now = x?.state == 'current';
    final accent = _hex(x?.color) ?? oe.tint;
    final dotColor = done ? oe.ok : (now ? accent : oe.surface);
    final line = done ? oe.ok : oe.line;
    final dot = Container(
      width: 34,
      height: 34,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: dotColor,
        shape: BoxShape.circle,
        border: Border.all(color: done || now ? dotColor : oe.line, width: 2),
        boxShadow: now ? [BoxShadow(color: accent.withValues(alpha: .25), spreadRadius: 4)] : null,
      ),
      child: x == null
          ? OeIcon('flag', size: 16, color: oe.red)
          : done
              ? const OeIcon('check', size: 16, color: OeColors.white)
              : Text('$index', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13, color: now ? OeColors.white : oe.muted)),
    );
    final title = Text(x?.name ?? t.mapGoal,
        style: TextStyle(fontSize: 15, fontWeight: FontWeight.w600, color: done || now ? oe.ink : oe.muted));
    final sub = TextStyle(fontSize: 12.5, color: oe.muted);
    Widget body;
    if (x == null) {
      body = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        title,
        if (finishOn != null) Text(monthYear(finishOn!, locale), style: sub),
      ]);
    } else if (now) {
      final v = x.lessons == 0 ? 0.0 : (x.lessonsDone / x.lessons).clamp(0.0, 1.0);
      body = Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: oe.chip, borderRadius: BorderRadius.circular(14), border: Border.all(color: oe.line)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [title, Pill(t.mapNow, tone: Tone.red)]),
          const SizedBox(height: 8),
          ClipRRect(
            borderRadius: BorderRadius.circular(99),
            child: LinearProgressIndicator(value: v, minHeight: 8, backgroundColor: oe.navy100, valueColor: AlwaysStoppedAnimation(accent)),
          ),
          const SizedBox(height: 6),
          Text([t.mapLessons(x.lessonsDone, x.lessons), if (x.group != null) x.group!].join(' · '), style: sub),
          if (x.finishOn != null) Text(t.mapFinish(monthYear(x.finishOn!, locale)), style: sub),
        ]),
      );
    } else if (done) {
      body = Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [title, Pill(t.mapDone, tone: Tone.ok)]);
    } else {
      body = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        title,
        Text([t.mapLessonsAll(x.lessons), if (x.finishOn != null) t.mapUntil(monthYear(x.finishOn!, locale))].join(' · '), style: sub),
      ]);
    }
    return IntrinsicHeight(
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Column(children: [
          dot,
          if (x != null) Expanded(child: Container(width: 3, margin: const EdgeInsets.symmetric(vertical: 2), color: line)),
        ]),
        const SizedBox(width: 12),
        Expanded(
          child: Padding(
            padding: EdgeInsets.only(top: now ? 0 : 6, bottom: x == null ? 0 : 16),
            child: body,
          ),
        ),
      ]),
    );
  }
}

/// «Новости и объявления» of the school: what the admin published for students and parents.
class NewsScreen extends StatelessWidget {
  const NewsScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final locale = context.watch<Settings>().locale;
    return Scaffold(
      appBar: NavBar(backLabel: t.navHome, title: t.newsTitle),
      body: Loader<List<NewsItem>>(
        load: () => context.read<OeApi>().news(),
        builder: (context, items, reload) => PageList(onRefresh: reload, children: [
          if (items.isEmpty) EmptyState(icon: 'bell', title: t.newsEmpty),
          for (final n in items)
            OeCard(
              border: n.announcement ? oe.red : null,
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Wrap(spacing: 8, runSpacing: 4, crossAxisAlignment: WrapCrossAlignment.center, children: [
                  Pill(n.announcement ? t.kindAnnouncement : t.kindNews, tone: n.announcement ? Tone.red : Tone.info),
                  Text(['${dayMonth(n.publishedAt, locale)}, ${hm(n.publishedAt)}', if (n.branch != null) n.branch!].join(' · '),
                      style: TextStyle(fontSize: 12.5, color: oe.muted)),
                ]),
                const SizedBox(height: 8),
                Text(n.title, style: display(16, color: oe.brandInk)),
                const SizedBox(height: 6),
                _Runs(linkRuns(n.body), key: Key('news/body/${n.id}'), style: TextStyle(fontSize: 14.5, height: 1.45, color: oe.ink)),
                for (final f in n.files.where((f) => f.image))
                  Padding(
                    padding: const EdgeInsets.only(top: 10),
                    child: NetImage(key: Key('news/pic/${n.id}'), url: f.url, width: double.infinity, height: 190),
                  ),
                for (final f in n.files.where((f) => !f.image))
                  Padding(padding: const EdgeInsets.only(top: 10), child: FileTile(name: f.name, url: f.url)),
              ]),
            ),
        ]),
      ),
    );
  }
}

/// «О нас» — the school's Word files drawn in the app's own look.
class AboutScreen extends StatefulWidget {
  const AboutScreen({super.key});

  @override
  State<AboutScreen> createState() => _AboutScreenState();
}

class _AboutScreenState extends State<AboutScreen> {
  int _doc = 0;

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    return Scaffold(
      appBar: NavBar(backLabel: t.navHome, title: t.aboutTitle),
      body: Loader<List<AboutDoc>>(
        load: () => context.read<OeApi>().about(),
        builder: (context, docs, reload) {
          if (docs.isEmpty) return PageList(onRefresh: reload, children: [EmptyState(icon: 'file', title: t.aboutEmpty)]);
          final doc = docs[_doc.clamp(0, docs.length - 1)];
          return PageList(onRefresh: reload, children: [
            if (docs.length > 1)
              SizedBox(
                height: 34,
                child: ListView(scrollDirection: Axis.horizontal, children: [
                  for (var i = 0; i < docs.length; i++)
                    Padding(
                      padding: const EdgeInsets.only(right: 8),
                      child: OeChip(docs[i].title, selected: docs[i].id == doc.id, onTap: () => setState(() => _doc = i)),
                    ),
                ]),
              ),
            ..._AboutView(doc).build(context),
          ]);
        },
      ),
    );
  }
}

class _Section {
  _Section(this.title);
  final String? title;
  final List<DocBlock> blocks = [];
}

/// Lays a document out: the first heading and the lines under it are the hero, every next heading opens a card.
class _AboutView {
  _AboutView(this.doc);
  final AboutDoc doc;

  List<Widget> build(BuildContext context) {
    final oe = context.oe;
    final blocks = [...doc.blocks];
    var title = doc.title;
    if (blocks.isNotEmpty && blocks.first.type == 'h') title = blocks.removeAt(0).text ?? title;
    final lead = <DocBlock>[];
    while (blocks.isNotEmpty && blocks.first.type == 'p' && lead.length < 2 && blocks.any((b) => b.type == 'h')) {
      lead.add(blocks.removeAt(0));
    }
    final sections = <_Section>[];
    for (final b in blocks) {
      if (b.type == 'h') {
        sections.add(_Section(b.text));
      } else {
        if (sections.isEmpty) sections.add(_Section(null));
        sections.last.blocks.add(b);
      }
    }
    return [
      Container(
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          gradient: LinearGradient(begin: Alignment.topLeft, end: Alignment.bottomRight, colors: [oe.hero, oe.hero2]),
          borderRadius: BorderRadius.circular(OeStyle.cardRadius),
          border: Border(left: BorderSide(color: oe.red, width: 5)),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('ONE ENGLISH · INNOVATION IN LEARNING', style: TextStyle(fontSize: 10.5, letterSpacing: 1.4, color: oe.onHero2)),
          const SizedBox(height: 8),
          Text(title, style: display(21, color: OeColors.white, height: 1.2)),
          for (final l in lead) ...[
            const SizedBox(height: 6),
            _Runs(l.runs, style: TextStyle(fontSize: 13.5, color: oe.onHero2), linkColor: OeColors.white),
          ],
        ]),
      ),
      for (var i = 0; i < sections.length; i++)
        OeCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (sections[i].title != null) ...[
              Row(crossAxisAlignment: CrossAxisAlignment.baseline, textBaseline: TextBaseline.alphabetic, children: [
                Text('${i + 1}'.padLeft(2, '0'), style: display(13, color: oe.red)),
                const SizedBox(width: 10),
                Expanded(child: Text(sections[i].title!, style: display(17, color: oe.brandInk))),
              ]),
              Padding(padding: const EdgeInsets.symmetric(vertical: 10), child: Container(height: 1, color: oe.line)),
            ],
            for (final (n, b) in sections[i].blocks.indexed) ...[
              if (n > 0) const SizedBox(height: 10),
              _block(context, b),
            ],
          ]),
        ),
    ];
  }

  Widget _block(BuildContext context, DocBlock b) {
    final oe = context.oe;
    final text = TextStyle(fontSize: 14.5, height: 1.5, color: oe.ink);
    switch (b.type) {
      case 'list':
        return Column(children: [
          for (final (i, it) in b.items.indexed)
            Padding(
              padding: EdgeInsets.only(top: i == 0 ? 0 : 8),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Padding(
                  padding: const EdgeInsets.only(top: 3),
                  child: b.ordered
                      ? SizedBox(width: 18, child: Text('${i + 1}.', style: TextStyle(fontWeight: FontWeight.w700, color: oe.tint)))
                      : OeIcon('check', size: 16, color: oe.ok),
                ),
                const SizedBox(width: 10),
                Expanded(child: _Runs(it, style: text)),
              ]),
            ),
        ]);
      case 'table':
        final head = b.rows.isEmpty ? const <List<DocRun>>[] : b.rows.first;
        return Column(children: [
          for (final (ri, row) in b.rows.skip(1).indexed)
            Container(
              width: double.infinity,
              margin: EdgeInsets.only(top: ri == 0 ? 0 : 8),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(color: oe.chip, borderRadius: BorderRadius.circular(14), border: Border.all(color: oe.line)),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                for (final (ci, cell) in row.indexed)
                  if (ci == 0)
                    _Runs(cell, style: display(15, color: oe.brandInk))
                  else ...[
                    const SizedBox(height: 8),
                    if (ci < head.length) Text(head[ci].map((r) => r.text).join(), style: TextStyle(fontSize: 12, color: oe.muted)),
                    _Runs(cell, style: text),
                  ],
              ]),
            ),
        ]);
      default:
        final runs = b.runs;
        // «Миссия: …» — a paragraph that opens with a bold label is drawn as a labelled fact
        if (runs.length > 1 && runs.first.bold && runs.first.href == null) {
          return Container(
            width: double.infinity,
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 10),
            decoration: BoxDecoration(
              color: oe.chip,
              borderRadius: BorderRadius.circular(12),
              border: Border(left: BorderSide(color: oe.red, width: 3)),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(runs.first.text.replaceFirst(RegExp(r'[:：]\s*$'), ''), style: TextStyle(fontWeight: FontWeight.w700, color: oe.tint)),
              const SizedBox(height: 2),
              _Runs([DocRun(runs[1].text.trimLeft(), bold: runs[1].bold, italic: runs[1].italic, href: runs[1].href), ...runs.skip(2)], style: text),
            ]),
          );
        }
        if (runs.length == 1 && runs.first.bold && runs.first.href == null) {
          return Text(runs.first.text.replaceFirst(RegExp(r'[:：]\s*$'), '').toUpperCase(),
              style: TextStyle(fontSize: 12, letterSpacing: 1, fontWeight: FontWeight.w700, color: oe.muted));
        }
        return _Runs(runs, style: text);
    }
  }
}

/// A line of a Word file: plain, bold and italic pieces; links open outside the app.
class _Runs extends StatefulWidget {
  const _Runs(this.runs, {super.key, required this.style, this.linkColor});
  final List<DocRun> runs;
  final TextStyle style;
  final Color? linkColor;

  @override
  State<_Runs> createState() => _RunsState();
}

class _RunsState extends State<_Runs> {
  final _taps = <TapGestureRecognizer>[];

  void _drop() {
    for (final r in _taps) {
      r.dispose();
    }
    _taps.clear();
  }

  @override
  void dispose() {
    _drop();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    _drop();
    final link = widget.linkColor ?? context.oe.tint;
    return Text.rich(
      TextSpan(style: widget.style, children: [
        for (final r in widget.runs)
          if (r.href != null && Uri.tryParse(r.href!) != null)
            TextSpan(
              text: r.text,
              style: TextStyle(color: link, fontWeight: FontWeight.w600, decoration: TextDecoration.underline, decorationColor: link),
              recognizer: () {
                final tap = TapGestureRecognizer()..onTap = () => launchUrl(Uri.parse(r.href!), mode: LaunchMode.externalApplication);
                _taps.add(tap);
                return tap;
              }(),
            )
          else
            TextSpan(
              text: r.text,
              style: TextStyle(fontWeight: r.bold ? FontWeight.w700 : null, fontStyle: r.italic ? FontStyle.italic : null),
            ),
      ]),
    );
  }
}
