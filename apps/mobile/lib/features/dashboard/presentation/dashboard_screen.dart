import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/labels.dart';
import '../../../core/links.dart';
import '../../../core/providers.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../../push/application/push_controller.dart';
import '../../settings/application/settings_providers.dart';
import '../../settings/presentation/settings_screens.dart';
import '../application/dashboard.dart';

class DashboardScreen extends ConsumerWidget {
  const DashboardScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider);
    if (!me.isParty) return const _EngineerHome();
    final value = ref.watch(dashboardProvider(me.id));
    final dashboard = ref.read(dashboardProvider(me.id).notifier);
    return Scaffold(
      appBar: AppBar(title: const Text('Dashboard')),
      body: !value.hasValue && value.hasError && !ref.watch(onlineProvider)
          ? const EmptyView(
              "You're offline, and there is no saved dashboard on this phone yet. Connect once to see it here.",
              icon: Icons.cloud_off_outlined,
            )
          : AsyncView(
              value,
              onRetry: () => ref.invalidate(dashboardProvider(me.id)),
              builder: (data) => PageBody(
                onRefresh: dashboard.refresh,
                children: [
                  if (data.saved) Muted('Last updated ${moment(data.at)}'),
                  const PushQuestion(),
                  ...me.isFounder ? _founder(context, data.json) : _investor(context, ref, data.json),
                ],
              ),
            ),
    );
  }

  List<Widget> _founder(BuildContext context, Json data) {
    final metrics = data.obj('metrics');
    return [
      Panel(
        title: 'Your money',
        children: [
          Fact('Raised', moneyMap(metrics.obj('total_raised')), strong: true),
          Fact('Held payment', moneyMap(metrics.obj('held_balance'))),
          Fact('Released to you', moneyMap(metrics.obj('released'))),
          Fact('Fees', moneyMap(metrics.obj('fees_deducted'))),
          Fact('Refunded', moneyMap(metrics.obj('refunded'))),
        ],
      ),
      const _Payouts(),
      _Milestones(data.list('milestones_timeline')),
      _Deals(metrics.obj('deals')),
      for (final startup in data.list('startups')) _Startup(startup),
      _Contracts([
        for (final c in data.list('contracts'))
          _ContractRow(
            id: c.str('id'),
            title: c.obj('startup').str('name'),
            other: c.obj('investor').str('full_name'),
            json: c,
            milestone: c.objOrNull('current_milestone'),
          ),
      ]),
      _Activity(data.list('activity')),
    ];
  }

  List<Widget> _investor(BuildContext context, WidgetRef ref, Json data) {
    final metrics = data.obj('metrics');
    final investments = data.list('investments');
    final accreditation = ref.watch(accreditationProvider).value;
    final due = [
      for (final i in investments)
        if (i.objOrNull('next_deadline') case final deadline? when deadline.str('kind') == 'phase') (i, deadline),
    ];
    final review = metrics.integer('awaiting_my_review');
    final returns = metrics.obj('roi_pct');
    return [
      if (accreditation?.needsAttention ?? false) const AccreditationPanel(),
      if (review > 0)
        Notice(
          review == 1 ? 'One milestone waits for your decision.' : '$review milestones wait for your decision.',
          title: 'To review',
          tone: Tone.warning,
          action: OutlinedButton(onPressed: () => context.go('/contracts'), child: const Text('Open contracts')),
        ),
      Panel(
        title: 'Your portfolio',
        trailing: _pill(health(data.obj('portfolio_health').str('worst'))),
        children: [
          Fact('Invested', moneyMap(metrics.obj('deployed')), strong: true),
          Fact('Held payment', moneyMap(metrics.obj('held_balance'))),
          Fact('Released to startups', moneyMap(metrics.obj('released'))),
          Fact('Returns', moneyMap(metrics.obj('total_returns'))),
          for (final row in returns.entries)
            Fact(returns.length == 1 ? 'Return on investment' : 'Return in ${row.key}', '${row.value}%'),
          Fact('Fees paid', moneyMap(metrics.obj('fees_paid'))),
          Fact('Startups', '${metrics.integer('startups_count')}'),
        ],
      ),
      if (due.isNotEmpty)
        Panel(
          title: 'Payments due',
          children: [
            for (final (investment, deadline) in due)
              _Row(
                title: investment.obj('startup').str('name'),
                text: 'Payment ${deadline.integer('seq')}',
                due: deadline.date('due_at'),
                overdue: deadline.boolean('overdue'),
                onTap: () => context.push('/contracts/${investment.str('contract_id')}?tab=payments'),
              ),
          ],
        ),
      _Deals(metrics.obj('deals')),
      _Contracts([
        for (final c in investments)
          _ContractRow(
            id: c.str('contract_id'),
            title: c.obj('startup').str('name'),
            json: c,
            milestone: c.objOrNull('next_milestone'),
            status: health(c.str('indicator')),
            distribution: c.objOrNull('last_distribution'),
          ),
      ]),
    ];
  }
}

Widget _pill(Status status) => Pill(status.$1, tone: status.$2);

/// The seller tools are on the web only (MOB-A13).
class _EngineerHome extends ConsumerWidget {
  const _EngineerHome();
  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('CrowdRaise')),
    body: EmptyView(
      'You sell your agents on the web. This app shows your notifications and settings.',
      icon: Icons.computer_outlined,
      action: ActionButton(
        'Open on the web',
        icon: Icons.open_in_browser,
        onPressed: () => ref.read(linksProvider).openWeb('/app'),
      ),
    ),
  );
}

/// Asks once, after the first look at the dashboard, and says why.
class PushQuestion extends ConsumerWidget {
  const PushQuestion({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (ref.watch(pushProvider) != PushStatus.notAsked) return const SizedBox.shrink();
    final push = ref.read(pushProvider.notifier);
    return Panel(
      title: 'Know at once when something happens',
      children: [
        const Text('We can tell you about new messages, payments that are due and milestones to review.'),
        gap,
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            FilledButton(
              onPressed: () => unawaited(push.ask(accepted: true)),
              child: const Text('Turn on notifications'),
            ),
            TextButton(onPressed: () => unawaited(push.ask(accepted: false)), child: const Text('Not now')),
          ],
        ),
      ],
    );
  }
}

/// One line of a card: what, when it is due, and how long that is.
class _Row extends StatelessWidget {
  const _Row({required this.title, this.text, this.due, this.overdue = false, this.status, this.onTap});
  final String title;
  final String? text;
  final DateTime? due;
  final bool overdue;
  final Status? status;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) => ListTile(
    contentPadding: EdgeInsets.zero,
    onTap: onTap,
    title: Text(title),
    subtitle: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (text != null) Text(text!),
        if (due != null) EveryMinute(builder: (now) => Text('${day(due)} (${countdown(due!, now)})')),
        if (status != null || overdue)
          Padding(
            padding: const EdgeInsets.only(top: 4),
            child: overdue ? const Pill('Overdue', tone: Tone.bad) : _pill(status!),
          ),
      ],
    ),
    trailing: onTap == null ? null : const Icon(Icons.chevron_right),
  );
}

class _Milestones extends StatelessWidget {
  const _Milestones(this.rows);
  final List<Json> rows;
  @override
  Widget build(BuildContext context) {
    final open = rows.where((m) => !const {'released', 'refunded'}.contains(m.str('status'))).take(5).toList();
    return Panel(
      title: 'Next milestones',
      children: [
        if (open.isEmpty) const Muted('No open milestones.'),
        for (final m in open)
          _Row(
            title: m.str('title'),
            text: money(m.integer('release_amount_minor'), m.str('currency')),
            due: m.date('due_at'),
            overdue: m.boolean('overdue'),
            status: milestoneStatus(m.str('status')),
            onTap: () => context.push('/contracts/${m.str('contract_id')}/milestones/${m.str('id')}'),
          ),
      ],
    );
  }
}

class _Deals extends StatelessWidget {
  const _Deals(this.counts);
  final Json counts;
  @override
  Widget build(BuildContext context) => Panel(
    title: 'Deals',
    onTap: () => context.go('/deals'),
    trailing: const Icon(Icons.chevron_right),
    children: [
      for (final status in const ['open', 'summary_pending', 'agreed', 'contracting'])
        Fact(dealStatus(status).$1, '${counts.integer(status)}'),
    ],
  );
}

class _Startup extends StatelessWidget {
  const _Startup(this.startup);
  final Json startup;
  @override
  Widget build(BuildContext context) {
    final progress = double.tryParse(startup.str('funding_progress_pct')); // only for the bar
    final currency = startup.str('currency');
    final ask = startup.intOrNull('funding_ask_minor');
    final left = startup.objOrNull('round')?.intOrNull('days_remaining');
    return Panel(
      title: startup.str('name'),
      trailing: Pill(words(startup.str('status'))),
      children: [
        if (progress != null) ...[
          LinearProgressIndicator(
            value: (progress / 100).clamp(0, 1),
            minHeight: 8,
            borderRadius: BorderRadius.circular(4),
            semanticsLabel: 'Funding progress',
          ),
          Muted('${startup.str('funding_progress_pct')}% of the goal'),
        ],
        Fact('Raised', money(startup.integer('raised_minor'), currency), strong: true),
        if (ask != null) Fact('Goal', money(ask, currency)),
        Fact('Held payment', money(startup.integer('held_minor'), currency)),
        Fact('Open offers', '${startup.integer('offers_total')}'),
        if (left != null) Fact('Round ends in', '$left days'),
      ],
    );
  }
}

class _ContractRow {
  const _ContractRow({
    required this.id,
    required this.title,
    required this.json,
    this.other,
    this.milestone,
    this.status,
    this.distribution,
  });
  final String id;
  final String title;
  final String? other;
  final Json json;
  final Json? milestone;
  final Status? status;
  final Json? distribution;
}

class _Contracts extends StatelessWidget {
  const _Contracts(this.rows);
  final List<_ContractRow> rows;
  @override
  Widget build(BuildContext context) => Panel(
    title: 'Contracts',
    children: [
      if (rows.isEmpty) const Muted('No contracts yet.'),
      for (final row in rows) ...[
        InkWell(
          onTap: () => context.push('/contracts/${row.id}'),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Text(row.title, style: const TextStyle(fontWeight: FontWeight.w700)),
                if (row.other != null) Muted(row.other!),
                smallGap,
                Wrap(
                  spacing: 6,
                  runSpacing: 4,
                  children: [
                    _pill(contractStatus(row.json.str('status'))),
                    if (row.json.boolean('on_hold')) const Pill('On hold', tone: Tone.warning),
                    if (row.status != null) _pill(row.status!),
                  ],
                ),
                Fact('Amount', money(row.json.integer('amount_minor'), row.json.str('currency'))),
                Fact('Held payment', money(row.json.integer('held_minor'), row.json.str('currency'))),
                if (row.milestone case final m?) Fact('Next: ${m.str('title')}', day(m.date('due_at'))),
                if (row.distribution case final d?)
                  Fact(
                    'Last distribution',
                    '${money(d.integer('amount_minor'), row.json.str('currency'))}, ${day(d.date('at'))}',
                  ),
              ],
            ),
          ),
        ),
        if (row != rows.last) const Divider(height: 1),
      ],
    ],
  );
}

class _Payouts extends ConsumerWidget {
  const _Payouts();
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final rows = ref.watch(payoutsProvider).value ?? const [];
    if (rows.isEmpty) return const SizedBox.shrink();
    return Panel(
      title: 'Latest payouts',
      children: [
        for (final p in rows)
          _Row(
            title: money(p.integer('amount_minor'), p.str('currency')),
            text: day(p.date('paid_at') ?? p.date('sent_at')),
            status: payoutStatus(p.str('status')),
          ),
      ],
    );
  }
}

class _Activity extends StatelessWidget {
  const _Activity(this.rows);
  final List<Json> rows;
  @override
  Widget build(BuildContext context) => rows.isEmpty
      ? const SizedBox.shrink()
      : Panel(
          title: 'Latest activity',
          children: [
            for (final row in rows.take(5))
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 4),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [Text(row.str('text')), Muted(moment(row.date('at')))],
                ),
              ),
          ],
        );
}
