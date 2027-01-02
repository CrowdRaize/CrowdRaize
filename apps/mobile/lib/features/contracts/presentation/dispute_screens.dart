import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/labels.dart';
import '../../../core/links.dart';
import '../../../core/uploads.dart';
import '../../../core/widgets/widgets.dart';
import '../application/contracts.dart';
import '../application/evidence.dart';
import '../data/contract_models.dart';
import 'evidence_field.dart';

class DisputeNotice extends StatelessWidget {
  const DisputeNotice({super.key});
  @override
  Widget build(BuildContext context) =>
      const LegalDisclaimer(text: 'Dispute decisions are platform decisions, not legal rulings.');
}

Future<void> raiseDispute(
  BuildContext context, {
  required String contractId,
  required String subject,
  required String subjectId,
  required String about,
}) => showDialog<void>(
  context: context,
  builder: (_) => _RaiseDialog(contractId: contractId, subject: subject, subjectId: subjectId, about: about),
);

class _RaiseDialog extends ConsumerStatefulWidget {
  const _RaiseDialog({required this.contractId, required this.subject, required this.subjectId, required this.about});
  final String contractId;
  final String subject;
  final String subjectId;
  final String about;
  @override
  ConsumerState<_RaiseDialog> createState() => _RaiseDialogState();
}

class _RaiseDialogState extends ConsumerState<_RaiseDialog> {
  late final _files = EvidenceUploads(ref.read(uploadsProvider));
  String? _outcome;

  @override
  void dispose() {
    _files.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: _files,
    builder: (context, _) => ReasonDialog(
      title: 'Raise a dispute about ${widget.about}',
      confirm: 'Raise the dispute',
      reason: const ReasonRule(label: 'What happened?', min: 20),
      content: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text('Releases on this contract stop until CrowdRaise has decided.'),
          gap,
          DropdownMenuFormField<String>(
            label: const Text('What do you want? (optional)'),
            expandedInsets: EdgeInsets.zero,
            onSelected: (value) => _outcome = value,
            dropdownMenuEntries: [
              for (final entry in outcomes.entries) DropdownMenuEntry(value: entry.key, label: entry.value),
            ],
          ),
          gap,
          EvidenceField(_files),
        ],
      ),
      canConfirm: _files.ready,
      onConfirm: (reason, key) async {
        try {
          await ref
              .read(contractRepositoryProvider)
              .raise(
                subject: widget.subject,
                subjectId: widget.subjectId,
                reason: reason,
                outcome: _outcome,
                evidence: _files.documentIds,
                key: key,
              );
        } finally {
          reloadContract(ref.invalidate, widget.contractId);
        }
      },
    ),
  );
}

class DisputeScreen extends ConsumerWidget {
  const DisputeScreen({super.key, required this.id});
  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider).id;
    return Scaffold(
      appBar: AppBar(title: const Text('Dispute')),
      body: AsyncView<Dispute>(
        ref.watch(disputeProvider(id)),
        onRetry: () => ref.invalidate(disputeProvider(id)),
        builder: (d) {
          final mine = d.raisedBy == me;
          final (label, tone) = disputeStatus(d.status);
          final amounts = d.json.obj('outcome_amounts');
          return PageBody(
            onRefresh: () => ref.refresh(disputeProvider(id).future),
            children: [
              const DisputeNotice(),
              Panel(
                title: 'About the ${d.subject}',
                trailing: Pill(label, tone: tone),
                children: [
                  Fact('Raised by', mine ? 'You' : 'The other party'),
                  Fact('Raised', moment(d.createdAt)),
                  Fact('Amount that waits', money(d.frozen, d.currency)),
                  if (d.responseDueAt case final due? when d.status == 'open' || d.status == 'awaiting_response')
                    EveryMinute(builder: (now) => Fact('Answer until', '${moment(due)} (${countdown(due, now)})')),
                  if (d.decisionDueAt case final due? when d.outcome.isEmpty) Fact('Decision until', day(due)),
                  if (d.requestedOutcome case final wish?) Fact('Asked for', outcomes[wish] ?? words(wish)),
                ],
              ),
              Panel(title: 'Reason', children: [SelectableText(d.reason), _Files(d.evidence)]),
              if (d.response.isNotEmpty)
                Panel(
                  title: mine ? 'Their answer' : 'Your answer',
                  children: [SelectableText(d.response), _Files(d.responseEvidence)],
                )
              else if (!mine && (d.status == 'open' || d.status == 'awaiting_response'))
                // The route to answer doesn't exist in Core yet (ADMN-F06).
                const Notice('You cannot answer in the app yet. CrowdRaise will contact you about your side.'),
              if (d.outcome.isNotEmpty)
                Panel(
                  title: 'Result',
                  children: [
                    Text(outcomes[d.outcome] ?? words(d.outcome), style: const TextStyle(fontWeight: FontWeight.w700)),
                    for (final amount in amounts.entries)
                      if (amount.value case final int minor when amount.key.endsWith('_minor'))
                        Fact(words(amount.key.replaceAll('_minor', '')), money(minor, d.currency)),
                    if (d.resolution.isNotEmpty) Text(d.resolution),
                  ],
                ),
              if (d.json.strOrNull('contract_id') case final contractId?)
                OutlinedButton(
                  onPressed: () => context.push('/contracts/$contractId'),
                  child: const Text('Open the contract'),
                ),
            ],
          );
        },
      ),
    );
  }
}

class _Files extends ConsumerWidget {
  const _Files(this.ids);
  final List<String> ids;
  @override
  Widget build(BuildContext context, WidgetRef ref) => ids.isEmpty
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(top: 12),
          child: Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final (i, id) in ids.indexed)
                ActionButton(
                  'File ${i + 1}',
                  secondary: true,
                  icon: Icons.attach_file,
                  onPressed: () async =>
                      ref.read(linksProvider).open(await ref.read(contractRepositoryProvider).fileLink(id)),
                ),
            ],
          ),
        );
}
