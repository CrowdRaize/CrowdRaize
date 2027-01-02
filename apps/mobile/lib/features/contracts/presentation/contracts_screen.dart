import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/labels.dart';
import '../../../core/paged.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../../settings/application/settings_providers.dart';
import '../../settings/presentation/settings_screens.dart';
import '../application/contracts.dart';

class ContractsScreen extends ConsumerWidget {
  const ContractsScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final investor = ref.watch(meProvider).isInvestor;
    final warn = investor && (ref.watch(accreditationProvider).value?.needsAttention ?? false);
    return Scaffold(
      appBar: AppBar(title: const Text('Contracts')),
      body: Column(
        children: [
          if (warn) const Padding(padding: EdgeInsets.fromLTRB(16, 16, 16, 0), child: AccreditationPanel()),
          Expanded(
            child: PagedView(
              ref.watch(contractsProvider),
              empty: const EmptyView('You have no contracts yet.', icon: Icons.description_outlined),
              onRefresh: () => ref.refresh(contractsProvider.future),
              onMore: ref.read(contractsProvider.notifier).more,
              row: (contract) {
                final (label, tone) = contractStatus(contract.status);
                return Panel(
                  onTap: () => context.push('/contracts/${contract.id}'),
                  title: contract.startup,
                  trailing: Pill(label, tone: tone),
                  children: [
                    Muted('With ${contract.otherName}'),
                    if (contract.amount case final amount?) Fact('Amount', money(amount, contract.currency)),
                    if (contract.onHold) const Pill('On hold', tone: Tone.warning),
                    Muted('Updated ${moment(contract.updatedAt)}'),
                  ],
                );
              },
            ),
          ),
        ],
      ),
    );
  }
}
