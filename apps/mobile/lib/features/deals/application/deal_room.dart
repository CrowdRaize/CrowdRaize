import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import '../../../core/paged.dart';
import '../../../core/providers.dart';
import '../../../core/realtime/realtime_client.dart';
import '../data/deal_models.dart';
import '../data/deal_repository.dart';
import 'message_store.dart';

final dealsProvider = AsyncNotifierProvider.autoDispose<DealsNotifier, Paged<Deal>>(DealsNotifier.new);

class DealsNotifier extends PagedNotifier<Deal> {
  @override
  String get path => '/deals';
  @override
  Deal read(Json row) => Deal(row);
}

final dealRepositoryProvider = Provider.autoDispose.family<DealRepository, String>(
  (ref, id) => DealRepository(userApi(ref), id),
);

final dealProvider = FutureProvider.autoDispose.family<Deal, String>(
  (ref, id) => ref.watch(dealRepositoryProvider(id)).deal(),
);
final termsProvider = FutureProvider.autoDispose.family<List<Term>, String>(
  (ref, id) => ref.watch(dealRepositoryProvider(id)).terms(),
);
final allowedTermsProvider = FutureProvider.autoDispose.family<List<String>, String>(
  (ref, id) => ref.watch(dealRepositoryProvider(id)).allowedTerms(),
);
final offersProvider = FutureProvider.autoDispose.family<List<Offer>, String>(
  (ref, id) => ref.watch(dealRepositoryProvider(id)).offers(),
);
final summaryProvider = FutureProvider.autoDispose.family<DealSummary?, String>(
  (ref, id) => ref.watch(dealRepositoryProvider(id)).summary(),
);
final agentOutputsProvider = FutureProvider.autoDispose.family<List<AgentOutput>, String>(
  (ref, id) => ref.watch(dealRepositoryProvider(id)).agentOutputs(),
);

class RoomState {
  const RoomState({
    this.messages = const [],
    this.outgoing = const [],
    this.hasOlder = false,
    this.loading = true,
    this.error,
    this.typing = false,
    this.readByOther = 0,
    this.live = true,
    this.agentError,
    this.agentWorking = false,
  });
  final List<Message> messages;
  final List<Outgoing> outgoing;
  final bool hasOlder;
  final bool loading;
  final Object? error;
  final bool typing;

  /// The highest `seq` that the other party has read.
  final int readByOther;
  final bool live;
  final String? agentError;
  final bool agentWorking;

  RoomState copyWith({
    List<Message>? messages,
    List<Outgoing>? outgoing,
    bool? hasOlder,
    bool? loading,
    Object? Function()? error,
    bool? typing,
    int? readByOther,
    bool? live,
    String? Function()? agentError,
    bool? agentWorking,
  }) => RoomState(
    messages: messages ?? this.messages,
    outgoing: outgoing ?? this.outgoing,
    hasOlder: hasOlder ?? this.hasOlder,
    loading: loading ?? this.loading,
    error: error == null ? this.error : error(),
    typing: typing ?? this.typing,
    readByOther: readByOther ?? this.readByOther,
    live: live ?? this.live,
    agentError: agentError == null ? this.agentError : agentError(),
    agentWorking: agentWorking ?? this.agentWorking,
  );
}

typedef RoomKey = ({String dealId, String party});
final roomProvider = NotifierProvider.autoDispose.family<RoomController, RoomState, RoomKey>(RoomController.new);

/// One open deal room. Writes go through REST and events come from two channels: the shared one, and the private one of
/// the user's own party. Nothing of this is stored on the phone.
class RoomController extends Notifier<RoomState> {
  RoomController(this._key);
  final RoomKey _key;
  final _store = MessageStore();
  Future<void>? _filling;
  bool _fillAgain = false;
  Timer? _typingTimer;
  DateTime _lastTyping = DateTime(2000);
  int _readSent = 0;
  late RealtimeConnection _shared;

  DealRepository get _repo => ref.read(dealRepositoryProvider(_key.dealId));

  @override
  RoomState build() {
    ref.watch(dealRepositoryProvider(_key.dealId));
    final realtime = ref.watch(realtimeProvider);
    final id = _key.dealId;
    _shared = realtime.connect('room:$id', onEvent: _sharedEvent, onOpen: () => unawaited(fill()));
    final own = realtime.connect('room:$id:party:${_key.party}', onEvent: _privateEvent);
    final shared = _shared;
    void live() => state = state.copyWith(live: shared.state.value == LinkState.open);
    shared.state.addListener(live);
    ref.onDispose(() {
      shared.state.removeListener(live);
      _typingTimer?.cancel();
      shared.close();
      own.close();
    });
    unawaited(Future.microtask(load));
    return const RoomState();
  }

  Future<void> load() async {
    try {
      final page = await _repo.messages();
      if (!ref.mounted) return;
      _store.start(page.rows, page.latest);
      _show(loading: false, hasOlder: page.hasOlder, error: () => null);
      if (_store.hasGap) await fill();
    } on Exception catch (error) {
      if (ref.mounted) state = state.copyWith(loading: false, error: () => error);
    }
  }

  void _show({bool? loading, bool? hasOlder, Object? Function()? error}) {
    final messages = _store.visible;
    final confirmed = {for (final m in messages) m.clientId};
    state = state.copyWith(
      messages: messages,
      outgoing: [
        for (final o in state.outgoing)
          if (!confirmed.contains(o.clientId)) o,
      ],
      loading: loading,
      hasOlder: hasOlder,
      error: error,
    );
    unawaited(_markRead());
  }

  /// Loads everything after the last message without a gap, page by page. Runs once at a time.
  Future<void> fill() {
    if (state.loading) return Future.value(); // `load` does it
    if (_filling != null) {
      _fillAgain = true;
      return _filling!;
    }
    return _filling = _fill().whenComplete(() => _filling = null);
  }

  Future<void> _fill() async {
    try {
      do {
        _fillAgain = false;
        while (true) {
          final before = _store.last;
          final page = await _repo.messages(after: before);
          if (!ref.mounted) return;
          page.rows.forEach(_store.add);
          _show();
          if (_store.last >= page.latest || _store.last == before) break;
        }
      } while (_fillAgain);
    } on Exception {
      // The next message or reconnect tries again.
    }
  }

  Future<void> older() async {
    final page = await _repo.messages(before: _store.first);
    if (!ref.mounted) return;
    _store.addOlder(page.rows);
    _show(hasOlder: page.hasOlder);
  }

  Future<void> send(String text) => _send(Outgoing(const Uuid().v4(), text));
  Future<void> retry(Outgoing message) => _send(message);

  Future<void> _send(Outgoing message) async {
    void put(Outgoing value) => state = state.copyWith(
      outgoing: [
        for (final o in state.outgoing)
          if (o.clientId != value.clientId) o,
        value,
      ],
    );
    put(Outgoing(message.clientId, message.body));
    try {
      final saved = await _repo.send(message);
      if (!ref.mounted) return;
      _accept(saved);
      // The answer can arrive before the messages in front of it.
      state = state.copyWith(
        outgoing: [
          for (final o in state.outgoing)
            if (o.clientId != message.clientId) o,
        ],
      );
    } on Exception catch (error) {
      if (!ref.mounted) return;
      put(Outgoing(message.clientId, message.body, failed: true));
      if (error is ApiException && !error.isNetwork) rethrow;
    }
  }

  void _accept(Message message) {
    final gap = _store.add(message);
    if (state.loading) return;
    _show();
    if (gap) unawaited(fill());
  }

  Future<void> _markRead() async {
    final seq = _store.last;
    if (seq <= _readSent || _store.visible.isEmpty) return;
    _readSent = seq;
    try {
      await _repo.read(seq);
    } on Exception {
      _readSent = 0;
    }
  }

  void typing() {
    final now = DateTime.now();
    if (now.difference(_lastTyping) < const Duration(seconds: 3)) return;
    _lastTyping = now;
    _shared.send({'type': 'typing'});
  }

  void _sharedEvent(Json event) {
    final data = event.obj('data');
    final id = _key.dealId;
    switch (event.str('type')) {
      case 'sync.required':
        unawaited(fill());
      case 'message.new' || 'message.created':
        _accept(Message(data.obj('message')));
      case 'message.restored':
        _store.restore(Message(data.obj('message')));
        _show();
      case 'message.hidden':
        _store.hide(data.integer('seq'));
        _show();
      case 'typing' when data['party'] != _key.party:
        _typingTimer?.cancel();
        _typingTimer = Timer(const Duration(seconds: 4), () => state = state.copyWith(typing: false));
        state = state.copyWith(typing: true);
      case 'read' when data['party'] != _key.party:
        final seq = data.integer('seq');
        if (seq > state.readByOther) state = state.copyWith(readByOther: seq);
      case 'term.updated' || 'term.removed':
        ref.invalidate(termsProvider(id));
      case 'summary.updated':
        ref
          ..invalidate(summaryProvider(id))
          ..invalidate(dealProvider(id));
      case 'offer.updated' || 'deal.updated':
        ref
          ..invalidate(offersProvider(id))
          ..invalidate(termsProvider(id))
          ..invalidate(dealProvider(id))
          ..invalidate(dealsProvider);
    }
  }

  void _privateEvent(Json event) {
    switch (event.str('type')) {
      case 'agent.output':
        state = state.copyWith(agentWorking: false, agentError: () => null);
        ref.invalidate(agentOutputsProvider(_key.dealId));
      case 'agent.failed':
        state = state.copyWith(
          agentWorking: false,
          agentError: () => errorText(
            ApiException(
              status: 500,
              code: event.obj('data').str('code'),
              message: 'Your agent could not answer. Try again.',
            ),
          ),
        );
    }
  }

  Future<void> ask(String question) async {
    await _repo.ask(question);
    if (ref.mounted) state = state.copyWith(agentWorking: true, agentError: () => null);
  }
}
