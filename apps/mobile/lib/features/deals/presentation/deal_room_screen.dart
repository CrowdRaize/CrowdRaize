import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/widgets/widgets.dart';
import '../application/deal_room.dart';
import '../data/deal_models.dart';
import 'agent_tab.dart';
import 'chat_tab.dart';
import 'terms_tab.dart';

class DealRoomScreen extends ConsumerStatefulWidget {
  const DealRoomScreen({super.key, required this.id});
  final String id;
  @override
  ConsumerState<DealRoomScreen> createState() => _DealRoomScreenState();
}

class _DealRoomScreenState extends ConsumerState<DealRoomScreen> with SingleTickerProviderStateMixin {
  late final _tabs = TabController(length: 3, vsync: this);
  final _draft = TextEditingController();

  @override
  void dispose() {
    _tabs.dispose();
    _draft.dispose();
    super.dispose();
  }

  /// The text of an agent suggestion goes into the message field. Only the user sends it.
  void _use(String text) {
    _draft
      ..text = text
      ..selection = TextSelection.collapsed(offset: text.length);
    _tabs.animateTo(0);
  }

  @override
  Widget build(BuildContext context) {
    final value = ref.watch(dealProvider(widget.id));
    final deal = value.value;
    return Scaffold(
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(deal?.startup ?? 'Deal', overflow: TextOverflow.ellipsis),
            if (deal != null) Muted('With ${deal.otherName}'),
          ],
        ),
        bottom: TabBar(
          controller: _tabs,
          tabs: const [
            Tab(text: 'Chat'),
            Tab(text: 'Terms'),
            Tab(text: 'Agent'),
          ],
        ),
      ),
      body: AsyncView<Deal>(
        value,
        onRetry: () => ref.invalidate(dealProvider(widget.id)),
        builder: (deal) => TabBarView(
          controller: _tabs,
          children: [
            ChatTab(deal: deal, draft: _draft),
            TermsTab(deal: deal),
            AgentTab(deal: deal, onUse: _use),
          ],
        ),
      ),
    );
  }
}
