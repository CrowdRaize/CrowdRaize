import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/json.dart';
import '../../../core/format.dart';
import '../../../core/widgets/widgets.dart';
import '../application/contracts.dart';

/// The user's own briefing. The API sends each party only its own.
class BriefingScreen extends ConsumerWidget {
  const BriefingScreen({super.key, required this.contractId});
  final String contractId;

  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Your briefing')),
    body: AsyncView<Json?>(
      ref.watch(briefingProvider(contractId)),
      onRetry: () => ref.invalidate(briefingProvider(contractId)),
      builder: (b) {
        if (b == null) {
          return const EmptyView('Your briefing is not ready yet. It is written once the contract has a final text.');
        }
        Widget points(String title, List<String> rows) => rows.isEmpty
            ? const SizedBox.shrink()
            : Panel(
                title: title,
                children: [
                  for (final row in rows)
                    Padding(padding: const EdgeInsets.symmetric(vertical: 4), child: Text('• $row')),
                ],
              );
        return PageBody(
          onRefresh: () => ref.refresh(briefingProvider(contractId).future),
          children: [
            const Align(alignment: Alignment.centerLeft, child: AiLabel()),
            LegalDisclaimer(text: b.str('disclaimer', LegalDisclaimer.standard)),
            const Muted('Only you can read this briefing.'),
            points('What protects you', b.strings('protections')),
            points('What you have to do', b.strings('obligations')),
            points('Risks', b.strings('risks')),
            if (b.list('deadlines').isNotEmpty)
              Panel(
                title: 'Dates',
                children: [
                  for (final row in b.list('deadlines'))
                    Fact(row.str('label'), row.date('date') == null ? row.str('date') : day(row.date('date'))),
                ],
              ),
            if (b.list('scenarios').isNotEmpty)
              Panel(
                title: 'What happens if',
                children: [
                  for (final row in b.list('scenarios')) ...[
                    Text(row.str('if'), style: const TextStyle(fontWeight: FontWeight.w700)),
                    Text(row.str('then')),
                    gap,
                  ],
                ],
              ),
          ],
        );
      },
    ),
  );
}
