import '../../../core/api/json.dart';

extension type const Message(Json json) {
  int get seq => json.integer('seq');
  String get sender => json.str('sender_kind');
  String? get body => json.strOrNull('body');
  bool get hidden => json.boolean('hidden');
  String? get clientId => json.strOrNull('client_id');
  DateTime get at => json.date('created_at') ?? DateTime.now();
}

/// A message of this phone that the server hasn't confirmed yet. `clientId` stays the same when it is sent again, so the
/// server saves it once.
class Outgoing {
  const Outgoing(this.clientId, this.body, {this.failed = false});
  final String clientId;
  final String body;
  final bool failed;
}

/// The messages of one room. `seq` is the only order and the only key: the server numbers messages without gaps, so a
/// missing number means that something has to be loaded, and a message can never be shown twice.
class MessageStore {
  final _bySeq = <int, Message>{};
  int _first = 0;
  int _last = 0;

  /// The highest number up to which nothing is missing.
  int get last => _last;
  int get first => _first;
  bool get hasOlder => _first > 1;
  bool get hasGap => _bySeq.keys.any((seq) => seq > _last);

  /// In order, up to the first missing number.
  List<Message> get visible => [for (var seq = _first; seq > 0 && seq <= _last; seq++) _bySeq[seq]!];

  /// The newest page, when the room opens. Messages that came by the socket before it stay.
  void start(List<Message> page, int latest) {
    if (page.isEmpty) {
      _first = latest + 1;
      _last = latest;
      _extend();
      return;
    }
    for (final message in page) {
      _bySeq[message.seq] = message;
    }
    _first = page.map((m) => m.seq).reduce((a, b) => a < b ? a : b);
    _last = _first - 1;
    _extend();
  }

  /// A message from any source. Returns true when one before it is missing.
  bool add(Message message) {
    if (message.seq <= 0 || message.seq < _first) return false; // an older one comes with its page
    final known = _bySeq[message.seq];
    // A late copy must not bring a removed message back; `restore` does that.
    if (!(known?.hidden ?? false) || message.hidden) _bySeq[message.seq] = message;
    _extend();
    return hasGap;
  }

  void addOlder(List<Message> page) {
    for (final message in page) {
      _bySeq.putIfAbsent(message.seq, () => message);
    }
    while (_bySeq.containsKey(_first - 1)) {
      _first--;
    }
  }

  void hide(int seq) {
    final message = _bySeq[seq];
    if (message != null) _bySeq[seq] = Message({...message.json, 'body': null, 'hidden': true});
  }

  void restore(Message message) {
    if (message.seq >= _first) _bySeq[message.seq] = message;
    _extend();
  }

  void _extend() {
    while (_bySeq.containsKey(_last + 1)) {
      _last++;
    }
  }
}
