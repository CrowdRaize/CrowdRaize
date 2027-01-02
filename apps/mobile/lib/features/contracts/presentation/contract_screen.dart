import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/labels.dart';
import '../../../core/links.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../application/contracts.dart';
import '../application/documents.dart';
import '../data/contract_models.dart';
import 'dispute_screens.dart';

const contractTabs = ['overview', 'payments', 'milestones', 'documents', 'disputes'];

class ContractScreen extends ConsumerWidget {
  const ContractScreen({super.key, required this.id, this.tab});
  final String id;
  final String? tab;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(contractLiveProvider(id));
    final value = ref.watch(contractProvider(id));
    final party = value.value?.partyOf(ref.watch(meProvider).id);
    return DefaultTabController(
      length: contractTabs.length,
      initialIndex: contractTabs.indexOf(tab ?? '').clamp(0, contractTabs.length - 1),
      child: Scaffold(
        appBar: AppBar(
          title: Text(value.value?.startup ?? 'Contract', overflow: TextOverflow.ellipsis),
          bottom: TabBar(isScrollable: true, tabs: [for (final name in contractTabs) Tab(text: words(name))]),
        ),
        body: AsyncView<Contract>(
          value,
          onRetry: () => ref.invalidate(contractProvider(id)),
          builder: (contract) => TabBarView(
            children: [
              _Overview(contract, party),
              _Payments(contract, party),
              _Milestones(contract, party),
              _Documents(contract, party),
              _Disputes(contract, party),
            ],
          ),
        ),
      ),
    );
  }
}

Widget _pill(Status status) => Pill(status.$1, tone: status.$2);

/// A tab that loads one thing and can be pulled down.
class _Tab<T> extends ConsumerWidget {
  const _Tab(this.id, this.provider, this.children);
  final String id;
  final FutureProvider<T> provider;
  final List<Widget> Function(T data) children;
  @override
  Widget build(BuildContext context, WidgetRef ref) => AsyncView<T>(
    ref.watch(provider),
    onRetry: () => ref.invalidate(provider),
    builder: (data) => PageBody(
      onRefresh: () async {
        reloadContract(ref.invalidate, id);
        await ref.read(provider.future);
      },
      children: children(data),
    ),
  );
}

class HoldNotice extends StatelessWidget {
  const HoldNotice(this.contract, {super.key});
  final Contract contract;
  @override
  Widget build(BuildContext context) => !contract.onHold
      ? const SizedBox.shrink()
      : Notice(
          'Payments and releases wait because of ${holdReasons[contract.holdSource] ?? 'a check'}.',
          title: 'This contract is on hold',
          tone: Tone.warning,
        );
}

class _Overview extends StatelessWidget {
  const _Overview(this.contract, this.party);
  final Contract contract;
  final String? party;

  @override
  Widget build(BuildContext context) {
    final c = contract;
    final ends = c.coolingOffEndsAt;
    return _Tab(
      c.id,
      historyProvider(c.id),
      (history) => [
        HoldNotice(c),
        if (c.openDispute case final dispute?)
          Notice(
            'Normal releases wait until it is decided.',
            title: 'This contract has an open dispute',
            tone: Tone.bad,
            action: OutlinedButton(
              onPressed: () => context.push('/disputes/${dispute.str('id')}'),
              child: const Text('Open the dispute'),
            ),
          ),
        if (c.hasOverdueMilestone) const Notice('A milestone is past its due date.', tone: Tone.warning),
        if (c.pendingTermination case final request?)
          Notice(
            'Reason: ${request.str('reason')}\nOpen until ${day(request.date('expires_at'))}. Answer it on the web.',
            title: 'Someone asked to end this contract',
            tone: Tone.warning,
          ),
        if (c.status == 'COOLING_OFF' && ends != null)
          Panel(
            title: 'Cooling-off period',
            children: [
              EveryMinute(builder: (now) => Text('Ends ${moment(ends)} (${countdown(ends, now)})')),
              if (c.canWithdraw(party)) ...[gap, _Withdraw(c)],
            ],
          ),
        Panel(
          title: c.title,
          trailing: _pill(contractStatus(c.status)),
          children: [
            if (c.amount case final amount?) Fact('Amount', money(amount, c.currency), strong: true),
            Fact('Founder', c.json.obj('founder').str('full_name')),
            Fact('Investor', c.json.obj('investor').str('full_name')),
            if (c.json.date('term_end_date') case final end?) Fact('Ends', day(end)),
          ],
        ),
        OutlinedButton.icon(
          onPressed: () => context.push('/contracts/${c.id}/briefing'),
          icon: const Icon(Icons.menu_book_outlined),
          label: const Text('Read your private briefing'),
        ),
        Panel(
          title: 'Timeline',
          children: [
            if (history.isEmpty) const Muted('Nothing has happened yet.'),
            for (final step in history)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.circle, size: 10),
                minLeadingWidth: 12,
                title: Text(step.str('label')),
                subtitle: Text(
                  [moment(step.date('created_at')), if (step.str('reason').isNotEmpty) step.str('reason')].join('\n'),
                ),
              ),
          ],
        ),
        const LegalDisclaimer(),
      ],
    );
  }
}

class _Withdraw extends ConsumerWidget {
  const _Withdraw(this.contract);
  final Contract contract;
  @override
  Widget build(BuildContext context, WidgetRef ref) => ActionButton(
    'Withdraw',
    secondary: true,
    onPressed: () => askAction(
      context,
      title: 'Withdraw from this contract?',
      text: 'We stop the contract and check your request. What you paid is refunded when it is accepted.',
      confirm: 'Withdraw',
      reason: const ReasonRule(label: 'Why do you withdraw?', min: 20),
      onConfirm: (reason, key) async {
        try {
          await ref.read(contractRepositoryProvider).withdraw(contract.id, reason, key);
        } finally {
          reloadContract(ref.invalidate, contract.id);
        }
      },
    ),
  );
}

const _blocked = {
  'accreditation_required': 'You need a current accredited-investor verification before you can pay.',
  'country_required': 'Add your country to your profile to use payments.',
  'country_not_supported': 'Investing on CrowdRaise is currently available to US residents only.',
  'state_required': 'Add your US state to your profile to continue.',
};

class _Payments extends ConsumerWidget {
  const _Payments(this.contract, this.party);
  final Contract contract;
  final String? party;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = contract;
    final investor = party == 'investor';
    return _Tab(c.id, moneyProvider(c.id), (data) {
      final next = data.phases.where((phase) => phase.isPayable).firstOrNull;
      final fees = data.fees;
      return [
        HoldNotice(c),
        Panel(
          title: 'Money',
          children: [
            Fact('Held payment', money(data.held.integer('balance_minor'), c.currency), strong: true),
            if (investor) ...[
              Fact(
                'Your platform fee (${fees.str('platform_fee_investor_pct')}%)',
                money(fees.integer('investor_fees_minor'), c.currency),
              ),
              Fact('Fees paid so far', money(fees.integer('investor_fees_paid_minor'), c.currency)),
            ] else ...[
              Fact(
                'Founder fee (${fees.str('platform_fee_founder_pct')}%)',
                money(fees.integer('founder_fees_minor'), c.currency),
              ),
              Fact('Fees taken so far', money(fees.integer('founder_fees_taken_minor'), c.currency)),
            ],
          ],
        ),
        if (investor && c.isSigned && !c.hasEnded && next != null) _Pay(c, next),
        for (final phase in data.phases)
          Panel(
            title: 'Payment ${phase.seq}',
            trailing: _pill(phaseStatus(phase.status)),
            children: [
              Fact('Amount', money(phase.amount, phase.currency)),
              Fact('Due', day(phase.dueAt)),
              if (phase.json.date('paid_at') case final paid?) Fact('Paid', day(paid)),
              if (phase.failureReason case final reason?) Notice(reason, tone: Tone.bad),
            ],
          ),
        if (data.phases.isEmpty) const Muted('The payments show here once the contract is signed.'),
        if (data.refunds.isNotEmpty)
          Panel(
            title: 'Refunds',
            children: [
              for (final refund in data.refunds)
                Fact(
                  '${day(refund.date('created_at'))}, ${words(refund.str('status')).toLowerCase()}',
                  money(refund.intOrNull('total_refunded_minor') ?? refund.integer('amount_minor'), c.currency),
                ),
            ],
          ),
      ];
    });
  }
}

class _Pay extends ConsumerWidget {
  const _Pay(this.contract, this.phase);
  final Contract contract;
  final Phase phase;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final open = phase.isOpen(DateTime.now());
    final blocked = phase.blockedReason;
    return Panel(
      title: 'Next payment: ${phase.seq}',
      children: [
        Fact('Investment amount', money(phase.amount, phase.currency)),
        Fact('Platform fee', money(phase.fee, phase.currency)),
        Fact('Bank processing cost', money(phase.processingCost, phase.currency)),
        const Divider(),
        Fact('Total from your bank', money(phase.due, phase.currency), strong: true),
        gap,
        if (blocked != null) Notice(_blocked[blocked] ?? 'You cannot pay yet.', tone: Tone.warning),
        if (!open) Notice('This payment opens on ${day(phase.opensAt)}.'),
        ActionButton(
          'Pay by bank transfer',
          icon: Icons.account_balance_outlined,
          onPressed: blocked != null || !open || contract.onHold
              ? null
              : () async {
                  final url = await ref.read(contractRepositoryProvider).payLink(contract.id, phase.seq);
                  await ref.read(linksProvider).open(url);
                  ref.invalidate(moneyProvider(contract.id));
                },
        ),
        smallGap,
        const Muted(
          "You confirm on our payment partner's page. The payment counts once your bank confirms it, which can take a few "
          'business days.',
        ),
      ],
    );
  }
}

/// Why nobody can act on the milestones now. The same rules as the server's.
String? milestonesPaused(Contract c) {
  if (c.hasEnded) return null;
  if (c.status == 'DISPUTED' || c.openDispute?.str('subject_type') == 'contract') {
    return 'This contract has an open dispute, so its milestones are paused.';
  }
  if (c.status != 'ACTIVE') return 'Work on milestones starts once the contract is funded and active.';
  return null;
}

class _Milestones extends StatelessWidget {
  const _Milestones(this.contract, this.party);
  final Contract contract;
  final String? party;
  @override
  Widget build(BuildContext context) => _Tab(
    contract.id,
    milestonesProvider(contract.id),
    (rows) => [
      HoldNotice(contract),
      if (rows.isEmpty) const Muted('This contract has no milestones yet.'),
      if (rows.isNotEmpty && milestonesPaused(contract) != null) Notice(milestonesPaused(contract)!),
      for (final m in rows)
        Panel(
          title: '${m.seq}. ${m.title}',
          onTap: () => context.push('/contracts/${contract.id}/milestones/${m.id}'),
          trailing: _pill(milestoneStatus(m.status)),
          children: [
            Fact('Release amount', money(m.amount, m.currency)),
            Fact('Due', day(m.dueAt)),
            if (m.isOverdue)
              const Align(
                alignment: Alignment.centerLeft,
                child: Pill('Overdue', tone: Tone.bad),
              ),
            if (m.canDecide && party == 'investor') const Text('Waits for your decision'),
          ],
        ),
    ],
  );
}

class _Documents extends ConsumerWidget {
  const _Documents(this.contract, this.party);
  final Contract contract;
  final String? party;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final c = contract;
    final repo = ref.watch(contractRepositoryProvider);
    final step = ref.watch(signingProvider(c.id));
    Widget document({required bool signed}) => Panel(
      title: signed ? 'Signed contract' : 'Contract',
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            ActionButton(
              'Open',
              icon: Icons.picture_as_pdf_outlined,
              onPressed: () async => ref.read(linksProvider).open(await repo.pdfLink(c.id, signed: signed)),
            ),
            ActionButton(
              'Share',
              secondary: true,
              icon: Icons.share_outlined,
              onPressed: () async => ref.read(shareProvider)(
                await repo.pdfLink(c.id, signed: signed),
                signed ? 'signed-contract.pdf' : 'contract.pdf',
              ),
            ),
          ],
        ),
      ],
    );

    return _Tab(c.id, signaturesProvider(c.id), (signatures) {
      final mine = signatures.where((row) => row['party'] == party).firstOrNull;
      final canSign = c.status == 'PENDING_SIGNATURES' && !c.onHold && mine != null && mine['status'] != 'signed';
      return [
        HoldNotice(c),
        if (c.status == 'DRAFT')
          const Notice(
            'You edit and approve the draft on the web. When it is sent for signature, you can sign it here.',
          ),
        if (signatures.isNotEmpty)
          Panel(
            title: 'Signatures',
            children: [
              for (final row in signatures)
                Fact(
                  row['party'] == party ? 'You' : c.otherName,
                  row['status'] == 'signed' ? 'Signed ${moment(row.date('signed_at'))}' : 'Not signed yet',
                ),
              if (canSign) ...[
                gap,
                if (step == SigningStep.checking)
                  const Row(
                    children: [
                      SizedBox.square(dimension: 20, child: CircularProgressIndicator(strokeWidth: 2)),
                      gap,
                      Expanded(child: Text('Checking your signature…')),
                    ],
                  )
                else ...[
                  if (step == SigningStep.later) ...[
                    const Notice("We'll notify you when the signature is confirmed."),
                    gap,
                  ],
                  ActionButton(
                    'Sign',
                    icon: Icons.draw_outlined,
                    onPressed: () async {
                      final url = await repo.signingLink(c.id);
                      ref.read(signingProvider(c.id).notifier).opened(party!);
                      await ref.read(linksProvider).open(url);
                    },
                  ),
                ],
                smallGap,
                const Muted('The signing page opens in a browser. Its address is shown at the top.'),
              ],
            ],
          ),
        document(signed: false),
        if (c.isSigned) document(signed: true),
        const LegalDisclaimer(),
      ];
    });
  }
}

class _Disputes extends ConsumerWidget {
  const _Disputes(this.contract, this.party);
  final Contract contract;
  final String? party;
  @override
  Widget build(BuildContext context, WidgetRef ref) => _Tab(
    contract.id,
    disputesProvider(contract.id),
    (rows) => [
      const DisputeNotice(),
      if (rows.isEmpty) const Muted('There are no disputes on this contract.'),
      for (final dispute in rows)
        Panel(
          title: 'About the ${dispute.subject}',
          onTap: () => context.push('/disputes/${dispute.id}'),
          trailing: _pill(disputeStatus(dispute.status)),
          children: [Muted('Raised ${day(dispute.createdAt)}'), Text(dispute.reason, maxLines: 3)],
        ),
      if (contract.canDispute && (contract.status == 'ACTIVE' || contract.status == 'COOLING_OFF'))
        Align(
          alignment: Alignment.centerLeft,
          child: OutlinedButton(
            onPressed: () => raiseDispute(
              context,
              contractId: contract.id,
              subject: 'contract',
              subjectId: contract.id,
              about: 'the contract',
            ),
            child: const Text('Raise a dispute'),
          ),
        ),
    ],
  );
}
