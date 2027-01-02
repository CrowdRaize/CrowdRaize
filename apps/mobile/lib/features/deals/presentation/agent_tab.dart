import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/format.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../application/deal_room.dart';
import '../data/deal_models.dart';

const _kinds = {'analysis': 'Analysis', 'flag': 'Warning', 'suggestion': 'Suggestion', 'deadlock_note': 'Way forward'};

/// The user's own agent. Nobody else can see what is here.
class AgentTab extends ConsumerStatefulWidget {
  const AgentTab({super.key, required this.deal, required this.onUse});
  final Deal deal;
  final void Function(String text) onUse;
  @override
  ConsumerState<AgentTab> createState() => _AgentTabState();
}

class _AgentTabState extends ConsumerState<AgentTab> {
  final _question = TextEditingController();

  @override
  void dispose() {
    _question.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final id = widget.deal.id;
    final key = (dealId: id, party: widget.deal.myParty);
    final room = ref.watch(roomProvider(key));
    final repo = ref.watch(dealRepositoryProvider(id));
    return AsyncView(
      ref.watch(agentOutputsProvider(id)),
      onRetry: () => ref.invalidate(agentOutputsProvider(id)),
      builder: (outputs) => PageBody(
        onRefresh: () => ref.refresh(agentOutputsProvider(id).future),
        children: [
          const Notice('Only you can see this. The other party never does.', title: 'Your private agent'),
          const AiInfoDisclaimer(),
          if (!widget.deal.isReadOnly)
            Panel(
              children: [
                TextField(
                  controller: _question,
                  minLines: 1,
                  maxLines: 4,
                  maxLength: 500,
                  decoration: const InputDecoration(labelText: 'What should it look at? (optional)'),
                ),
                ActionButton(
                  room.agentWorking ? 'Your agent is working…' : 'Ask',
                  icon: Icons.auto_awesome,
                  onPressed: room.agentWorking
                      ? null
                      : () async {
                          await ref.read(roomProvider(key).notifier).ask(_question.text.trim());
                          _question.clear();
                        },
                ),
                if (room.agentError != null) ...[gap, Notice(room.agentError!, tone: Tone.bad)],
              ],
            ),
          if (outputs.isEmpty) const Muted('Your agent has not written anything yet.'),
          for (final output in outputs)
            if (output.status != 'dismissed')
              Panel(
                title: _kinds[output.kind] ?? words(output.kind),
                trailing: const AiLabel(),
                children: [
                  SelectableText(output.text),
                  if (output.rationale.isNotEmpty) ...[smallGap, Muted(output.rationale)],
                  smallGap,
                  Muted(moment(output.createdAt)),
                  if (!widget.deal.isReadOnly) ...[
                    gap,
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        if (output.kind == 'suggestion')
                          ActionButton(
                            'Use',
                            onPressed: () async {
                              final text = await repo.useOutput(output);
                              ref.invalidate(agentOutputsProvider(id));
                              widget.onUse(text);
                            },
                          ),
                        ActionButton(
                          'Dismiss',
                          secondary: true,
                          onPressed: () async {
                            await repo.dismissOutput(output);
                            ref.invalidate(agentOutputsProvider(id));
                          },
                        ),
                      ],
                    ),
                  ],
                ],
              ),
        ],
      ),
    );
  }
}
