import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/format.dart';
import '../../../core/providers.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../application/deal_room.dart';
import '../application/message_store.dart';
import '../data/deal_models.dart';

class ChatTab extends ConsumerStatefulWidget {
  const ChatTab({super.key, required this.deal, required this.draft});
  final Deal deal;
  final TextEditingController draft;
  @override
  ConsumerState<ChatTab> createState() => _ChatTabState();
}

class _ChatTabState extends ConsumerState<ChatTab> with AutomaticKeepAliveClientMixin {
  static const _maxLength = 4000;
  final _scroll = ScrollController();
  bool _loadingOlder = false;

  @override
  bool get wantKeepAlive => true;

  RoomKey get _key => (dealId: widget.deal.id, party: widget.deal.myParty);

  @override
  void initState() {
    super.initState();
    _scroll.addListener(() {
      if (_scroll.position.pixels > _scroll.position.maxScrollExtent - 400) unawaited(_older());
    });
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  Future<void> _older() async {
    if (_loadingOlder || !ref.read(roomProvider(_key)).hasOlder) return;
    _loadingOlder = true;
    try {
      await ref.read(roomProvider(_key).notifier).older();
    } on Exception {
      // Scrolling again tries again.
    } finally {
      _loadingOlder = false;
    }
  }

  Future<void> _send() async {
    final text = widget.draft.text.trim();
    if (text.isEmpty) return;
    widget.draft.clear();
    await _run(ref.read(roomProvider(_key).notifier).send(text));
  }

  Future<void> _run(Future<void> work) async {
    try {
      await work;
    } on Exception catch (error) {
      if (mounted) showMessage(context, errorText(error));
    }
  }

  @override
  Widget build(BuildContext context) {
    super.build(context);
    final room = ref.watch(roomProvider(_key));
    final controller = ref.read(roomProvider(_key).notifier);
    final online = ref.watch(onlineProvider);
    if (room.error != null) return ErrorView(room.error!, onRetry: controller.load);
    if (room.loading) return const Center(child: CircularProgressIndicator(semanticsLabel: 'Loading messages'));
    final messages = room.messages, outgoing = room.outgoing;
    final count = messages.length + outgoing.length;
    return Column(
      children: [
        const OfflineBanner(),
        if (online && !room.live)
          const Padding(padding: EdgeInsets.all(8), child: Muted('Connecting. New messages can be late.')),
        Expanded(
          child: count == 0
              ? const EmptyView('No messages yet. Write the first one.', icon: Icons.chat_outlined)
              : ListView.builder(
                  controller: _scroll,
                  reverse: true,
                  padding: const EdgeInsets.all(12),
                  itemCount: count + (room.hasOlder ? 1 : 0),
                  itemBuilder: (context, fromBottom) {
                    if (fromBottom == count) {
                      return const Padding(
                        padding: EdgeInsets.all(12),
                        child: Center(child: CircularProgressIndicator(semanticsLabel: 'Loading older messages')),
                      );
                    }
                    final i = count - 1 - fromBottom;
                    if (i >= messages.length) {
                      final message = outgoing[i - messages.length];
                      return _Outgoing(message, onRetry: () => _run(controller.retry(message)));
                    }
                    final message = messages[i];
                    final newDay = i == 0 || !DateUtils.isSameDay(messages[i - 1].at, message.at);
                    final mine = message.sender == widget.deal.myParty;
                    final read = mine && room.readByOther >= message.seq;
                    return Column(
                      key: ValueKey(message.seq),
                      children: [
                        if (newDay) Padding(padding: const EdgeInsets.all(12), child: Muted(day(message.at))),
                        _Bubble(
                          message: message,
                          mine: mine,
                          name: switch (message.sender) {
                            'orchestrator' => 'CrowdRaise assistant',
                            'system' => 'CrowdRaise',
                            _ => mine ? 'You' : widget.deal.otherName,
                          },
                          state: '${clock(message.at)}${read ? ', read' : ''}',
                        ),
                      ],
                    );
                  },
                ),
        ),
        if (room.typing)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: Align(alignment: Alignment.centerLeft, child: Muted('${widget.deal.otherName} is typing…')),
          ),
        SafeArea(
          top: false,
          child: widget.deal.isReadOnly
              ? const Padding(padding: EdgeInsets.all(12), child: Notice('This deal was closed. You can only read it.'))
              : Padding(
                  padding: const EdgeInsets.fromLTRB(12, 4, 4, 8),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Expanded(
                        child: TextField(
                          controller: widget.draft,
                          minLines: 1,
                          maxLines: 5,
                          maxLength: _maxLength,
                          buildCounter: (_, {required currentLength, required isFocused, maxLength}) =>
                              currentLength < _maxLength - 200 ? null : Text('$currentLength/$_maxLength'),
                          textCapitalization: TextCapitalization.sentences,
                          decoration: InputDecoration(
                            labelText: 'Message',
                            hintText: online ? null : 'You are offline',
                            isDense: true,
                          ),
                          onChanged: (_) => controller.typing(),
                        ),
                      ),
                      IconButton(tooltip: 'Send', onPressed: online ? _send : null, icon: const Icon(Icons.send)),
                    ],
                  ),
                ),
        ),
      ],
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.message, required this.mine, required this.name, required this.state});
  final Message message;
  final bool mine;
  final String name;
  final String state;
  @override
  Widget build(BuildContext context) {
    final removed = message.hidden || message.body == null;
    return _Shape(
      mine: mine,
      children: [
        if (!mine) Text(name, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 12)),
        if (message.sender == 'orchestrator')
          const Padding(padding: EdgeInsets.symmetric(vertical: 4), child: AiLabel()),
        removed
            ? const Text('Message removed', style: TextStyle(fontStyle: FontStyle.italic))
            : SelectableText(message.body!),
        Text(state, style: const TextStyle(fontSize: 11)),
      ],
    );
  }
}

class _Outgoing extends StatelessWidget {
  const _Outgoing(this.message, {required this.onRetry});
  final Outgoing message;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) => _Shape(
    mine: true,
    children: [
      Text(message.body),
      if (message.failed)
        TextButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: const Text('Not sent. Try again'))
      else
        const Text('Sending…', style: TextStyle(fontSize: 11)),
    ],
  );
}

class _Shape extends StatelessWidget {
  const _Shape({required this.mine, required this.children});
  final bool mine;
  final List<Widget> children;
  @override
  Widget build(BuildContext context) {
    final (background, text) = (mine ? Tone.info : Tone.neutral).colors(context);
    return Align(
      alignment: mine ? Alignment.centerRight : Alignment.centerLeft,
      child: MergeSemantics(
        child: Container(
          margin: const EdgeInsets.symmetric(vertical: 3),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.82),
          decoration: BoxDecoration(color: background, borderRadius: BorderRadius.circular(12)),
          child: DefaultTextStyle.merge(
            style: TextStyle(color: text),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: children),
          ),
        ),
      ),
    );
  }
}
