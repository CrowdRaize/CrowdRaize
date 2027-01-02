import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import '../../../core/format.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../application/deal_room.dart';
import '../application/terms.dart';
import '../data/deal_models.dart';

class TermsTab extends ConsumerWidget {
  const TermsTab({super.key, required this.deal});
  final Deal deal;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final id = deal.id;
    // Keeps the live connection of the room while only this tab is open.
    ref.watch(roomProvider((dealId: id, party: deal.myParty)).select((room) => room.live));
    return AsyncView(
      ref.watch(termsProvider(id)),
      onRetry: () => ref.invalidate(termsProvider(id)),
      builder: (terms) => PageBody(
        onRefresh: () async {
          ref
            ..invalidate(offersProvider(id))
            ..invalidate(summaryProvider(id))
            ..invalidate(dealProvider(id));
          ref.invalidate(termsProvider(id));
          await ref.read(termsProvider(id).future);
        },
        children: [
          _Offers(deal: deal),
          Panel(
            title: 'Terms',
            trailing: deal.termsLocked ? const Pill('Locked', icon: Icons.lock_outline) : null,
            children: [
              if (terms.isEmpty) const Muted('No terms yet.'),
              for (final term in terms) ...[_TermRow(deal: deal, term: term), const Divider()],
              if (!deal.termsLocked) _Propose(deal: deal, terms: terms),
            ],
          ),
          _Summary(deal: deal),
        ],
      ),
    );
  }
}

class _Agreement extends StatelessWidget {
  const _Agreement({required this.deal, required this.mine, required this.theirs});
  final Deal deal;
  final bool mine;
  final bool theirs;
  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 6,
    runSpacing: 4,
    children: [
      Pill('You: ${mine ? 'agreed' : 'open'}', tone: mine ? Tone.good : Tone.neutral),
      Pill('${deal.otherName}: ${theirs ? 'agreed' : 'open'}', tone: theirs ? Tone.good : Tone.neutral),
    ],
  );
}

class _TermRow extends ConsumerWidget {
  const _TermRow({required this.deal, required this.term});
  final Deal deal;
  final Term term;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final other = deal.myParty == 'founder' ? 'investor' : 'founder';
    final mine = term.agreedBy(deal.myParty);
    final canEdit = !deal.termsLocked && kindOf(term.key) != TermKind.rows;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Fact(term.label, termText(term.key, term.value), strong: true),
        if (term.value case final List<Object?> rows when rows.isNotEmpty)
          for (final row in rows) Muted('• ${_rowText(row)}'),
        smallGap,
        _Agreement(deal: deal, mine: mine, theirs: term.agreedBy(other)),
        if (!deal.termsLocked) ...[
          smallGap,
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (!mine)
                ActionButton(
                  'Agree',
                  onPressed: () => showDialog<void>(
                    context: context,
                    builder: (_) => AgreeDialog(deal: deal, term: term),
                  ),
                ),
              if (canEdit)
                ActionButton(
                  'Change',
                  secondary: true,
                  onPressed: () => showDialog<void>(
                    context: context,
                    builder: (_) => ProposeDialog(deal: deal, termKey: term.key, current: term),
                  ),
                ),
            ],
          ),
        ],
      ],
    );
  }
}

/// One entry of a term with several rows: a payment, a milestone or a free condition.
String _rowText(Object? row) {
  if (row is! Map<String, dynamic>) return '$row';
  final json = asJson(row);
  final amount = json.intOrNull('amount_minor') ?? json.intOrNull('release_amount_minor');
  return [
    json.strOrNull('title'),
    if (amount != null) money(amount),
    if (json.strOrNull('due_date') case final due?) day(DateTime.tryParse(due)),
  ].nonNulls.join(', ');
}

/// Closes by itself when the other party changes the term, so nobody agrees to something they haven't read.
class AgreeDialog extends ConsumerWidget {
  const AgreeDialog({super.key, required this.deal, required this.term});
  final Deal deal;
  final Term term;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.listen(termsProvider(deal.id), (_, next) {
      final now = next.value?.where((t) => t.key == term.key).firstOrNull;
      if (!next.hasValue || now?.version == term.version || !context.mounted) return;
      final messenger = ScaffoldMessenger.of(context);
      Navigator.pop(context);
      messenger.showSnackBar(SnackBar(content: Text('${term.label} was just changed. Read it again.')));
    });
    return ReasonDialog(
      title: 'Agree to ${term.label}?',
      confirm: 'Agree',
      content: Text(termText(term.key, term.value), style: Theme.of(context).textTheme.titleLarge),
      onConfirm: (_, _) async {
        try {
          await ref.read(dealRepositoryProvider(deal.id)).agree(term);
        } finally {
          ref.invalidate(termsProvider(deal.id));
        }
      },
    );
  }
}

class _Propose extends ConsumerWidget {
  const _Propose({required this.deal, required this.terms});
  final Deal deal;
  final List<Term> terms;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final used = {for (final term in terms) term.key};
    final free = [
      for (final key in ref.watch(allowedTermsProvider(deal.id)).value ?? const <String>[])
        if (!used.contains(key) && kindOf(key) != TermKind.rows) key,
    ];
    if (free.isEmpty) return const Muted('Payments, milestones and other lists are edited on the web.');
    return Align(
      alignment: Alignment.centerLeft,
      child: MenuAnchor(
        builder: (_, menu, _) =>
            OutlinedButton.icon(onPressed: menu.open, icon: const Icon(Icons.add), label: const Text('Propose a term')),
        menuChildren: [
          for (final key in free)
            MenuItemButton(
              onPressed: () => showDialog<void>(
                context: context,
                builder: (_) => ProposeDialog(deal: deal, termKey: key),
              ),
              child: Text(termLabel(key)),
            ),
        ],
      ),
    );
  }
}

class ProposeDialog extends ConsumerStatefulWidget {
  const ProposeDialog({super.key, required this.deal, required this.termKey, this.current});
  final Deal deal;
  final String termKey;
  final Term? current;
  @override
  ConsumerState<ProposeDialog> createState() => _ProposeDialogState();
}

class _ProposeDialogState extends ConsumerState<ProposeDialog> {
  late final _text = TextEditingController(text: termInput(widget.termKey, widget.current?.value));
  Object? _error;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final key = widget.termKey, options = optionsOf(widget.termKey), kind = kindOf(widget.termKey);
    final label = widget.current?.label ?? termLabel(key);
    return AlertDialog(
      title: Text(label),
      scrollable: true,
      content: SizedBox(
        width: 400,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_error != null) ...[Notice(errorText(_error!), tone: Tone.bad), gap],
            if (options != null)
              RadioGroup<String>(
                groupValue: _text.text,
                onChanged: (value) => setState(() => _text.text = value ?? ''),
                child: Column(
                  children: [
                    for (final option in options.entries)
                      RadioListTile(value: option.key, title: Text(option.value), contentPadding: EdgeInsets.zero),
                  ],
                ),
              )
            else
              TextField(
                controller: _text,
                autofocus: true,
                keyboardType: switch (kind) {
                  TermKind.money || TermKind.percent => const TextInputType.numberWithOptions(decimal: true),
                  TermKind.whole => TextInputType.number,
                  _ => TextInputType.text,
                },
                maxLines: kind == TermKind.text ? 4 : 1,
                minLines: 1,
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(
                  labelText: label,
                  prefixText: kind == TermKind.money ? r'$' : null,
                  suffixText: kind == TermKind.percent ? '%' : null,
                  helperText: kind == TermKind.state ? 'Two letters, for example DE' : null,
                ),
              ),
            gap,
            const Muted('The other party has to agree to the new value.'),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        ActionButton(
          'Propose',
          onPressed: parseTerm(key, _text.text) == null
              ? null
              : () async {
                  try {
                    await ref
                        .read(dealRepositoryProvider(widget.deal.id))
                        .propose(key, parseTerm(key, _text.text), baseVersion: widget.current?.version);
                  } finally {
                    ref.invalidate(termsProvider(widget.deal.id));
                  }
                  if (context.mounted) Navigator.pop(context);
                },
          onError: (error) => setState(() => _error = error),
        ),
      ],
    );
  }
}

class _Offers extends ConsumerWidget {
  const _Offers({required this.deal});
  final Deal deal;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final offers = ref.watch(offersProvider(deal.id)).value ?? const [];
    if (offers.isEmpty) return const SizedBox.shrink();
    final latest = offers.reduce((a, b) => a.json.integer('version') > b.json.integer('version') ? a : b);
    final mine = latest.proposedBy == deal.myParty;
    Future<void> respond({required bool accept, String reason = ''}) async {
      try {
        await ref.read(dealRepositoryProvider(deal.id)).respond(latest, accept: accept, reason: reason);
      } finally {
        ref
          ..invalidate(offersProvider(deal.id))
          ..invalidate(termsProvider(deal.id))
          ..invalidate(dealProvider(deal.id));
      }
    }

    final text = '${money(latest.amount, latest.currency)} for ${latest.equity}% equity';
    return Panel(
      title: 'Latest offer',
      trailing: Pill(words(latest.status), tone: latest.status == 'accepted' ? Tone.good : Tone.neutral),
      children: [
        Text(text, style: const TextStyle(fontWeight: FontWeight.w700)),
        Muted('From ${mine ? 'you' : deal.otherName}, ${moment(latest.createdAt)}'),
        if (latest.note.isNotEmpty) Text(latest.note),
        if (latest.status == 'pending' && !mine && !deal.isReadOnly) ...[
          gap,
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              ActionButton(
                'Accept',
                onPressed: () => askAction(
                  context,
                  title: 'Accept this offer?',
                  text: text,
                  confirm: 'Accept',
                  onConfirm: (_, _) => respond(accept: true),
                ),
              ),
              ActionButton(
                'Decline',
                secondary: true,
                onPressed: () => askAction(
                  context,
                  title: 'Decline this offer?',
                  confirm: 'Decline',
                  reason: const ReasonRule(label: 'Reason (optional)', min: 0, max: 500),
                  onConfirm: (reason, _) => respond(accept: false, reason: reason),
                ),
              ),
            ],
          ),
          const Muted('To send another offer, use the web.'),
        ],
      ],
    );
  }
}

class _Summary extends ConsumerWidget {
  const _Summary({required this.deal});
  final Deal deal;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final value = ref.watch(summaryProvider(deal.id));
    final repo = ref.watch(dealRepositoryProvider(deal.id));
    void reload() => ref
      ..invalidate(summaryProvider(deal.id))
      ..invalidate(termsProvider(deal.id))
      ..invalidate(dealProvider(deal.id))
      ..invalidate(dealsProvider);

    if (value.hasError && !value.hasValue) return Notice(errorText(value.error!), tone: Tone.bad);
    if (!value.hasValue) return const SizedBox.shrink();
    final summary = value.value;
    if (summary == null || summary.status == 'superseded') {
      if (deal.termsLocked) return const SizedBox.shrink();
      return Panel(
        title: 'Finalise the deal',
        children: [
          const Text('When both of you agree on the terms, write them into a summary. You both confirm it.'),
          gap,
          ActionButton(
            'Write the summary',
            onPressed: () async {
              await repo.createSummary();
              reload();
            },
          ),
        ],
      );
    }
    final mine = summary.myConfirmed;
    final theirs = deal.myParty == 'founder' ? summary.investorConfirmed : summary.founderConfirmed;
    final done = summary.status == 'confirmed';
    final checking = summary.reviewStatus == 'pending';
    final blocked = summary.findings.any((f) => f.boolean('blocking'));
    return Panel(
      title: 'Deal summary',
      trailing: summary.aiGenerated ? const AiLabel() : null,
      children: [
        for (final term in summary.terms.entries) Fact(termLabel(term.key), termText(term.key, term.value)),
        if (summary.fees case final fees?) ...[
          const Divider(),
          Fact(
            'Investor fee (${fees.str('investor_fee_pct')}%)',
            money(fees.obj('totals').integer('investor_fee_minor')),
          ),
          Fact('Investor pays in total', money(fees.obj('totals').integer('investor_total_payable_minor'))),
          Fact('Founder fee (${fees.str('founder_fee_pct')}%)', money(fees.obj('totals').integer('founder_fee_minor'))),
          Fact('Founder receives in total', money(fees.obj('totals').integer('founder_net_total_minor'))),
        ],
        gap,
        if (checking) const Muted('The final review is running. Pull down to look again.'),
        for (final finding in summary.findings) ...[
          Notice(
            finding.str('message'),
            title: finding.boolean('blocking') ? 'Must be fixed before you can confirm' : null,
            tone: finding.str('severity') == 'high' ? Tone.bad : Tone.warning,
          ),
          smallGap,
        ],
        _Agreement(deal: deal, mine: mine, theirs: theirs),
        gap,
        if (done)
          FilledButton(
            onPressed: deal.contractId == null ? null : () => context.push('/contracts/${deal.contractId}'),
            child: Text(deal.contractId == null ? 'The contract is being prepared' : 'Open the contract'),
          )
        else if (!mine) ...[
          ActionButton(
            'Confirm the summary',
            onPressed: checking || blocked
                ? null
                : () => askAction(
                    context,
                    title: 'Confirm this summary?',
                    text: 'When both of you have confirmed, the terms are locked and the contract is prepared.',
                    confirm: 'Confirm',
                    onConfirm: (_, _) async {
                      try {
                        await repo.confirm(summary);
                      } finally {
                        reload();
                      }
                    },
                  ),
          ),
          gap,
          ActionButton(
            'Ask for changes',
            secondary: true,
            onPressed: () => askAction(
              context,
              title: 'Ask for changes',
              confirm: 'Send',
              reason: const ReasonRule(label: 'What should change?', min: 10),
              onConfirm: (reason, _) async {
                await repo.requestChanges(summary, reason);
                reload();
              },
            ),
          ),
        ] else
          Muted('You confirmed. We are waiting for ${deal.otherName}.'),
      ],
    );
  }
}
