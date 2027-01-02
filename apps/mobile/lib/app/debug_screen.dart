import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api/api_exception.dart';
import '../core/config/mobile_config.dart';
import '../core/providers.dart';
import '../core/theme/theme.dart';
import '../core/widgets/widgets.dart';

/// The `dev` build only: the server's answer about this app, and every shared widget.
class DebugScreen extends ConsumerWidget {
  const DebugScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final config = ref.watch(configProvider);
    final mobile = ref.watch(mobileConfigProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Debug')),
      body: PageBody(
        onRefresh: () => ref.refresh(mobileConfigProvider.future),
        children: [
          Panel(
            title: 'Settings of this build',
            children: [
              Fact('API', config.apiBaseUrl),
              Fact('Realtime', config.rtUrl),
              Fact('Flavour', config.flavor),
              Fact('Version', ref.watch(appVersionProvider)),
            ],
          ),
          Panel(
            title: 'GET /mobile/config',
            children: [
              switch (mobile) {
                AsyncValue(:final value?) => SelectableText('${value.json}'),
                AsyncValue(:final error?) => Notice(errorText(error), tone: Tone.bad),
                _ => const Center(child: CircularProgressIndicator()),
              },
            ],
          ),
          const Panel(title: 'AiLabel and MoneyText', children: [AiLabel(), gap, MoneyText(123456)]),
          const AiInfoDisclaimer(),
          const LegalDisclaimer(),
          Panel(
            title: 'Pill and Notice',
            children: [
              Wrap(spacing: 8, runSpacing: 8, children: [for (final tone in Tone.values) Pill(tone.name, tone: tone)]),
              for (final tone in Tone.values) ...[gap, Notice('What it says.', title: tone.name, tone: tone)],
            ],
          ),
          const SizedBox(height: 220, child: EmptyView('Nothing here.')),
          SizedBox(height: 260, child: ErrorView(const ApiException.network(), onRetry: () {})),
          ActionButton(
            'ReasonDialog',
            onPressed: () => askAction(
              context,
              title: 'A question',
              confirm: 'Yes',
              reason: const ReasonRule(label: 'Reason', min: 10),
              onConfirm: (_, _) async {},
            ),
          ),
          const OfflineBanner(),
        ],
      ),
    );
  }
}
