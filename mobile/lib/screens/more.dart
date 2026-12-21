import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api/models.dart';
import '../api/oe_api.dart';
import '../l10n/l10n.dart';
import '../state/session.dart';
import '../ui/theme.dart';
import '../ui/widgets.dart';

/// Help inside the profile (owner, 11.12.2026): frequent questions and a way to write to the branch admin.
class HelpScreen extends StatelessWidget {
  const HelpScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final faq = [(t.faq1q, t.faq1a), (t.faq2q, t.faq2a), (t.faq3q, t.faq3a), (t.faq4q, t.faq4a), (t.faq5q, t.faq5a)];
    return Scaffold(
      appBar: NavBar(backLabel: t.navProfile, title: t.helpTitle),
      body: PageList(children: [
        Eyebrow(t.faqTitle),
        OeCard(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Material(
            type: MaterialType.transparency,
            child: Theme(
            data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
            child: Column(children: [
              for (var i = 0; i < faq.length; i++) ...[
                if (i > 0) Divider(height: 1, color: oe.line, indent: 16, endIndent: 16),
                ExpansionTile(
                  key: Key('faq-$i'),
                  tilePadding: const EdgeInsets.symmetric(horizontal: 16),
                  childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
                  expandedAlignment: Alignment.centerLeft,
                  iconColor: oe.muted,
                  collapsedIconColor: oe.muted,
                  title: Text(faq[i].$1, style: TextStyle(fontWeight: FontWeight.w600, fontSize: 15, color: oe.ink)),
                  children: [Text(faq[i].$2, style: TextStyle(fontSize: 14, height: 1.4, color: oe.muted))],
                ),
              ],
            ]),
          ),
          ),
        ),
        OeCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(t.helpNoAnswer, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16)),
            const SizedBox(height: 12),
            OeButton(t.writeAdmin, key: const Key('help-write'), icon: 'headset', onPressed: () => context.push('/chats/new')),
          ]),
        ),
      ]),
    );
  }
}

/// «О школе»: what the school is, the road map, the news and the school's pages in social networks in one place.
class SchoolScreen extends StatelessWidget {
  const SchoolScreen({super.key});

  static const _names = {'telegram': 'Telegram', 'instagram': 'Instagram', 'tiktok': 'TikTok'};

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final s = context.watch<Session>();
    Widget link(String icon, String title, String route, {Color? bg, Color? fg}) =>
        OeRow(leading: IconTile(icon, bg: bg, fg: fg), title: title, chevron: true, onTap: () => context.push(route));
    return Scaffold(
      appBar: NavBar(backLabel: t.back, title: t.schoolTitle),
      body: Loader<List<(String, String)>>(
        load: () => context.read<OeApi>().socials().catchError((_) => <(String, String)>[]),
        builder: (context, socials, reload) => PageList(onRefresh: reload, children: [
          OeList(children: [
            link('globe', t.aboutRow, '/about'),
            link('level', t.roadmapRow, '/map', bg: oe.info100, fg: oe.info),
            link('bell', t.newsRow, '/news', bg: oe.warn100, fg: oe.warn),
          ]),
          if (socials.isNotEmpty) ...[
            Eyebrow(t.socialsTitle),
            OeList(children: [
              for (final x in socials)
                OeRow(
                  key: Key('social-${x.$1}'),
                  leading: const IconTile('send'),
                  title: _names[x.$1] ?? x.$1,
                  chevron: true,
                  onTap: () => launchUrl(Uri.parse(x.$2), mode: LaunchMode.externalApplication),
                ),
            ]),
          ],
          if (s.child != null) BranchInfo(branch: s.child!.branch),
        ]),
      ),
    );
  }
}

class BranchInfo extends StatelessWidget {
  const BranchInfo({super.key, required this.branch});
  final Branch branch;

  @override
  Widget build(BuildContext context) {
    final oe = context.oe;
    final phone = branch.phone;
    return OeCard(
      child: Row(children: [
        IconTile('pin', bg: oe.navy100),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(context.t.branchName(branch.name), style: const TextStyle(fontWeight: FontWeight.w600)),
            if (branch.address != null) Text(branch.address!, style: TextStyle(fontSize: 13, color: oe.muted)),
          ]),
        ),
        if (phone != null)
          OeButton(context.t.call,
              small: true, expand: false, kind: BtnKind.tonal, icon: 'phone', onPressed: () => launchUrl(Uri.parse('tel:${phone.replaceAll(' ', '')}'))),
      ]),
    );
  }
}

/// The student or the parent asks for a freeze; the admin of the branch answers (owner, 11.12.2026).
class FreezeScreen extends StatefulWidget {
  const FreezeScreen({super.key});

  @override
  State<FreezeScreen> createState() => _FreezeScreenState();
}

class _FreezeScreenState extends State<FreezeScreen> {
  final _reason = TextEditingController();
  DateTime? _from;
  DateTime? _to;
  bool _busy = false;
  String? _error;
  int _rev = 0;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pick(bool from, int maxDays) async {
    final today = DateUtils.dateOnly(DateTime.now());
    final first = from ? today : (_from ?? today).add(const Duration(days: 1));
    final last = from ? today.add(const Duration(days: 60)) : (_from ?? today).add(Duration(days: maxDays));
    final cur = from ? _from : _to;
    final d = await showDatePicker(
        context: context, firstDate: first, lastDate: last, initialDate: cur != null && !cur.isBefore(first) && !cur.isAfter(last) ? cur : first);
    if (d == null || !mounted) return;
    setState(() {
      if (from) {
        _from = d;
        if (_to != null && (!_to!.isAfter(d) || _to!.difference(d).inDays > maxDays)) _to = null;
      } else {
        _to = d;
      }
      _error = null;
    });
  }

  Future<void> _send(int studentId) async {
    final t = context.t;
    final reason = _reason.text.trim();
    setState(() => _error = _from == null || _to == null ? t.freezePickDates : (reason.length < 3 ? t.freezeReasonShort : null));
    if (_error != null) return;
    setState(() => _busy = true);
    try {
      await context.read<OeApi>().freezeAsk(studentId, _from!, _to!, reason);
      _reason.clear();
      if (!mounted) return;
      toast(context, t.freezeSent);
      setState(() {
        _from = null;
        _to = null;
        _rev++;
      });
    } catch (e) {
      if (mounted) setState(() => _error = errorText(context, e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _date(Object? iso) {
    final d = iso is String ? DateTime.tryParse(iso) : null;
    return d == null ? '' : '${d.day.toString().padLeft(2, '0')}.${d.month.toString().padLeft(2, '0')}.${d.year}';
  }

  String _day(DateTime? d) => d == null ? context.t.pickDate : _date(d.toIso8601String());

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final s = context.watch<Session>();
    final c = s.child;
    return Scaffold(
      appBar: NavBar(backLabel: t.navProfile, title: t.freezeTitle, subtitle: s.isParent ? c?.firstName : null),
      body: c == null
          ? const Center(child: SizedBox())
          : Loader<Json>(
              key: ValueKey('freeze-${c.id}-$_rev'),
              load: () => context.read<OeApi>().freezeState(c.id),
              builder: (context, d, reload) {
                final r = d['request'] as Json?;
                final status = r?['status'] as String?;
                final maxDays = (d['max_days'] as num?)?.toInt() ?? 31;
                final canAsk = d['can_ask'] == true && status != 'pending';
                return PageList(onRefresh: reload, children: [
                  const ChildPicker(),
                  if (r != null)
                    OeCard(
                      key: const Key('freeze-state'),
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Expanded(child: Text(t.freezeRequest, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16))),
                          Pill(status == 'approved' ? t.freezeApproved : (status == 'declined' ? t.freezeDeclined : t.freezePending),
                              tone: status == 'approved' ? Tone.ok : (status == 'declined' ? Tone.red : Tone.warn)),
                        ]),
                        const SizedBox(height: 8),
                        Text('${_date(r['starts_on'])} – ${_date(r['ends_on'])}', style: const TextStyle(fontWeight: FontWeight.w500)),
                        if (r['reason'] is String) Text(r['reason'] as String, style: TextStyle(color: oe.muted, fontSize: 14)),
                        if (r['answer'] is String) ...[
                          const SizedBox(height: 8),
                          Text('${t.freezeAnswer}: ${r['answer']}', style: const TextStyle(fontSize: 14)),
                        ],
                      ]),
                    ),
                  if (d['can_ask'] != true && status != 'pending')
                    Banner2(title: t.freezeNone, tone: Tone.info)
                  else if (canAsk)
                    OeCard(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        SectionTitle(t.freezeAsk, padding: const EdgeInsets.only(bottom: 10)),
                        OeRow(
                          key: const Key('freeze-from'),
                          padding: const EdgeInsets.symmetric(vertical: 10),
                          title: t.freezeFrom,
                          trailing: Text(_day(_from), style: TextStyle(color: oe.tint, fontWeight: FontWeight.w600)),
                          onTap: () => _pick(true, maxDays),
                        ),
                        Divider(height: 1, color: oe.line),
                        OeRow(
                          key: const Key('freeze-to'),
                          padding: const EdgeInsets.symmetric(vertical: 10),
                          title: t.freezeTo,
                          subtitle: t.freezeMax(maxDays),
                          trailing: Text(_day(_to), style: TextStyle(color: oe.tint, fontWeight: FontWeight.w600)),
                          onTap: () => _pick(false, maxDays),
                        ),
                        const SizedBox(height: 10),
                        TextField(
                          key: const Key('freeze-reason'),
                          controller: _reason,
                          maxLength: 255,
                          minLines: 2,
                          maxLines: 4,
                          decoration: InputDecoration(labelText: t.freezeReason, counterText: '', alignLabelWithHint: true),
                        ),
                        if (_error != null)
                          Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: oe.red))),
                        const SizedBox(height: 12),
                        OeButton(t.freezeSend, key: const Key('freeze-send'), loading: _busy, onPressed: () => _send(c.id)),
                      ]),
                    ),
                ]);
              },
            ),
    );
  }
}

/// Parent's child chips on pages outside the tabs.
class ChildPicker extends StatelessWidget {
  const ChildPicker({super.key});

  @override
  Widget build(BuildContext context) {
    final s = context.watch<Session>();
    final kids = s.children;
    if (!s.isParent || kids.length < 2) return const SizedBox.shrink();
    return Wrap(spacing: 8, runSpacing: 8, children: [
      for (final k in kids) OeChip(k.firstName, selected: k.id == s.child?.id, onTap: () => s.selectChild(k.id)),
    ]);
  }
}

/// An own password instead of the birth date or the digits of the number.
class PasswordScreen extends StatefulWidget {
  const PasswordScreen({super.key, this.first = false});

  /// Right after the first sign-in: no way back, the app opens once an own password is saved.
  final bool first;

  @override
  State<PasswordScreen> createState() => _PasswordScreenState();
}

class _PasswordScreenState extends State<PasswordScreen> {
  final _old = TextEditingController();
  final _new = TextEditingController();
  final _again = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _old.dispose();
    _new.dispose();
    _again.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final t = context.t;
    setState(() => _error = _old.text.trim().isEmpty ? t.passwordRequired : (_new.text.length < 6 ? t.pwdShort : (_again.text != _new.text ? t.pwdMismatch : null)));
    if (_error != null) return;
    setState(() => _busy = true);
    try {
      await context.read<OeApi>().changePassword(_old.text.trim(), _new.text);
      if (!mounted) return;
      toast(context, t.pwdSaved);
      context.read<Session>().passwordSet();
      if (!widget.first) context.pop();
    } catch (e) {
      if (mounted) setState(() => _error = errorText(context, e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    return Scaffold(
      appBar: widget.first ? AppBar(automaticallyImplyLeading: false, title: Text(t.pwdFirstTitle)) : NavBar(backLabel: t.navProfile, title: t.pwdChange),
      body: PageList(children: [
        if (widget.first) Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(t.pwdFirstText)),
        OeCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            TextField(
              key: const Key('pwd-old'),
              controller: _old,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              decoration: InputDecoration(labelText: widget.first ? t.pwdOldFirst : t.pwdOld),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('pwd-new'),
              controller: _new,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              decoration: InputDecoration(labelText: t.pwdNew),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('pwd-again'),
              controller: _again,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              decoration: InputDecoration(labelText: t.pwdAgain),
            ),
            if (_error != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, style: TextStyle(color: oe.red))),
            const SizedBox(height: 14),
            OeButton(t.pwdSave, key: const Key('pwd-save'), loading: _busy, onPressed: _save),
          ]),
        ),
        if (widget.first)
          TextButton(key: const Key('pwd-logout'), onPressed: () => context.read<Session>().signOut(), child: Text(t.logout)),
      ]),
    );
  }
}


/// «Обратная связь от учителя»: what the teachers wrote about the child each month (owner, 21.12.2026).
class TeacherNotesScreen extends StatelessWidget {
  const TeacherNotesScreen({super.key});

  String _date(Object? iso) {
    final d = iso is String ? DateTime.tryParse(iso) : null;
    return d == null ? '' : '${d.day.toString().padLeft(2, '0')}.${d.month.toString().padLeft(2, '0')}.${d.year}';
  }

  @override
  Widget build(BuildContext context) {
    final t = context.t;
    final oe = context.oe;
    final s = context.watch<Session>();
    final c = s.child;
    return Scaffold(
      appBar: NavBar(backLabel: t.navProfile, title: t.teacherNotes, subtitle: s.isParent ? c?.firstName : null),
      body: c == null
          ? const Center(child: SizedBox())
          : Loader<List<Json>>(
              key: ValueKey('notes-${c.id}'),
              load: () => context.read<OeApi>().teacherNotes(c.id),
              builder: (context, rows, reload) => PageList(onRefresh: reload, children: [
                const ChildPicker(),
                if (rows.isEmpty) Banner2(title: t.teacherNotesEmpty, tone: Tone.info),
                for (final r in rows)
                  OeCard(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Row(children: [
                        Expanded(child: Text('${r['teacher'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 16))),
                        Text(_date(r['given_on']), style: TextStyle(color: oe.muted, fontSize: 13)),
                      ]),
                      const SizedBox(height: 8),
                      Text('${r['text'] ?? ''}', style: const TextStyle(fontSize: 15, height: 1.4)),
                    ]),
                  ),
              ]),
            ),
    );
  }
}
