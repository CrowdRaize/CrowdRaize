import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_client.dart';
import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/labels.dart';
import '../../../core/links.dart';
import '../../../core/theme/theme.dart';
import '../../../core/uploads.dart';
import '../../../core/widgets/widgets.dart';
import '../application/contracts.dart';
import '../application/evidence.dart';
import '../data/contract_models.dart';
import 'contract_screen.dart';
import 'dispute_screens.dart';
import 'evidence_field.dart';

class MilestoneScreen extends ConsumerWidget {
  const MilestoneScreen({super.key, required this.contractId, required this.id});
  final String contractId;
  final String id;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(contractLiveProvider(contractId));
    final contract = ref.watch(contractProvider(contractId));
    final milestones = ref.watch(milestonesProvider(contractId));
    void retry() => reloadContract(ref.invalidate, contractId);
    return Scaffold(
      appBar: AppBar(title: const Text('Milestone')),
      body: AsyncView<Contract>(
        contract,
        onRetry: retry,
        builder: (c) => AsyncView<List<Milestone>>(
          milestones,
          onRetry: retry,
          builder: (rows) {
            final m = rows.where((row) => row.id == id).firstOrNull;
            if (m == null) return const EmptyView('This milestone is not available.');
            return PageBody(
              onRefresh: () async {
                retry();
                await ref.read(milestonesProvider(contractId).future);
              },
              children: _content(context, ref, c, m, c.partyOf(ref.watch(meProvider).id)),
            );
          },
        ),
      ),
    );
  }

  List<Widget> _content(BuildContext context, WidgetRef ref, Contract c, Milestone m, String? party) {
    final paused = milestonesPaused(c);
    final (label, tone) = milestoneStatus(m.status);
    final release = m.release;
    final live = c.milestonesLive;
    final left = m.net > 0 || release == null;
    final fee = c.founderFeePct;
    return [
      HoldNotice(c),
      if (paused != null) Notice(paused),
      if (m.payoutHoldUntil case final until?)
        Notice('Payouts wait until ${moment(until)}, because the bank account was changed.', tone: Tone.warning),
      Panel(
        title: '${m.seq}. ${m.title}',
        trailing: Pill(label, tone: tone),
        children: [
          if (m.description.isNotEmpty) Text(m.description),
          Fact('Due', '${day(m.dueAt)}${m.isOverdue ? ' (overdue)' : ''}'),
          if (m.canDecide && m.reviewBy != null)
            EveryMinute(builder: (now) => Fact('Review until', '${day(m.reviewBy)} (${countdown(m.reviewBy!, now)})')),
          Fact('Release amount', money(m.amount, m.currency)),
          if (m.released > 0 && m.released < m.amount) Fact('Released so far', money(m.released, m.currency)),
          Fact(
            'Founder fee${fee == null ? '' : ' ($fee%)'}',
            money(left ? m.fee : release.integer('fee_minor'), m.currency),
          ),
          Fact('Founder receives', money(left ? m.net : release.integer('net_minor'), m.currency), strong: true),
        ],
      ),
      if (release != null) Notice(releaseText(release), title: 'Release'),
      if (m.status == 'escalated')
        const Notice('The time to review ran out. A CrowdRaise administrator decides about this milestone.'),
      if (m.decisionReason.isNotEmpty)
        Notice(m.decisionReason, title: m.status == 'rejected' ? 'What to change' : 'Note', tone: Tone.warning),
      if (m.evidence case final evidence?) _Evidence(evidence),
      if (party == 'founder' && live && !c.onHold && m.canSubmit) _Submit(c.id, m),
      if (party == 'investor' && live && m.canDecide) _decide(context, ref, c, m),
      if (c.canDispute && m.canDispute(DateTime.now()))
        TextButton(
          onPressed: () => raiseDispute(
            context,
            contractId: c.id,
            subject: m.canDisputeRelease ? 'release' : 'milestone',
            subjectId: m.canDisputeRelease ? release!.str('id') : m.id,
            about: m.canDisputeRelease ? 'this release' : 'this milestone',
          ),
          child: const Text('Raise a dispute'),
        ),
    ];
  }

  Widget _decide(BuildContext context, WidgetRef ref, Contract c, Milestone m) {
    Future<void> then(Future<void> work) => work.whenComplete(() => reloadContract(ref.invalidate, c.id));
    final repo = ref.read(contractRepositoryProvider);
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        ActionButton(
          'Approve',
          onPressed: () => askAction(
            context,
            title: 'Approve milestone ${m.seq}?',
            confirm: 'Approve and release',
            content: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Fact('From the held payment', money(m.amount - m.released, m.currency)),
                Fact('Founder fee${c.founderFeePct == null ? '' : ' (${c.founderFeePct}%)'}', money(m.fee, m.currency)),
                Fact('Founder receives', money(m.net, m.currency), strong: true),
                gap,
                const Text('This starts the release. You cannot undo it here.'),
              ],
            ),
            onConfirm: (_, key) => then(repo.approve(m.id, key)),
          ),
        ),
        ActionButton(
          'Request changes',
          secondary: true,
          onPressed: () => askAction(
            context,
            title: 'Request changes',
            text: 'No money is released. The founder reads your reason and can send new evidence.',
            confirm: 'Send back',
            reason: const ReasonRule(label: 'What is missing?', min: 10, max: 1000),
            onConfirm: (reason, key) => then(repo.reject(m.id, reason, key)),
          ),
        ),
      ],
    );
  }
}

/// What the server says about the money of an approved milestone.
String releaseText(Json release) => switch (release.str('status')) {
  _ when release['payout_status'] == 'paid' => 'The money has been paid out.',
  _ when release['payout_status'] == 'sent' => 'The payout is on its way to the bank.',
  _ when release['payout_status'] == 'failed' => 'The payout failed. We try it again.',
  _ when release.str('waiting_reason') == 'no_active_payout_account' =>
    'Approved. The payout waits until the founder has set up a payout account on the web.',
  _ when release.str('waiting_reason').isNotEmpty => 'Approved. The release waits for a check.',
  'failed' => 'The release failed. We are looking into it.',
  'reversed' => 'The release was taken back.',
  _ => 'The release is being prepared.',
};

class _Evidence extends ConsumerWidget {
  const _Evidence(this.evidence);
  final Json evidence;
  @override
  Widget build(BuildContext context, WidgetRef ref) => Panel(
    title: 'Evidence',
    children: [
      SelectableText(evidence.str('text')),
      for (final file in evidence.list('documents'))
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: ActionButton(
            file.str('filename'),
            secondary: true,
            icon: Icons.attach_file,
            onPressed: () async =>
                ref.read(linksProvider).open(await ref.read(contractRepositoryProvider).fileLink(file.str('id'))),
          ),
        ),
    ],
  );
}

class _Submit extends ConsumerStatefulWidget {
  const _Submit(this.contractId, this.milestone);
  final String contractId;
  final Milestone milestone;
  @override
  ConsumerState<_Submit> createState() => _SubmitState();
}

class _SubmitState extends ConsumerState<_Submit> {
  final _text = TextEditingController();
  final _key = ActionKey();
  late final _files = EvidenceUploads(ref.read(uploadsProvider));

  @override
  void dispose() {
    _text.dispose();
    _files.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Panel(
    title: widget.milestone.evidence == null ? 'Send your evidence' : 'Send new evidence',
    children: [
      TextField(
        controller: _text,
        minLines: 3,
        maxLines: 8,
        maxLength: 5000,
        textCapitalization: TextCapitalization.sentences,
        decoration: const InputDecoration(labelText: 'What did you complete?', helperText: 'At least 20 characters'),
      ),
      gap,
      EvidenceField(_files),
      gap,
      ListenableBuilder(
        listenable: Listenable.merge([_text, _files]),
        builder: (context, _) => ActionButton(
          'Submit for review',
          onPressed: _text.text.trim().length < 20 || !_files.ready
              ? null
              : () async {
                  try {
                    await ref
                        .read(contractRepositoryProvider)
                        .submit(widget.milestone.id, _text.text.trim(), _files.documentIds, _key);
                  } finally {
                    reloadContract(ref.invalidate, widget.contractId);
                  }
                },
        ),
      ),
    ],
  );
}
