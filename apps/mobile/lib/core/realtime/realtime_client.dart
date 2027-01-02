import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../api/api_client.dart';
import '../api/api_exception.dart';
import '../api/json.dart';

enum LinkState { connecting, open, waiting, closed }

typedef SocketConnector = WebSocketChannel Function(Uri uri, List<String> protocols, String origin);

/// Opens channels of the realtime service (`apps/realtime/app/ws.py`).
class RealtimeClient {
  RealtimeClient(this.api, {required this.webUrl, SocketConnector? connector, Random? random})
    : _connector =
          connector ??
          ((uri, protocols, origin) =>
              IOWebSocketChannel.connect(uri, protocols: protocols, headers: {'Origin': origin})),
      _random = random ?? Random();

  final ApiClient api;

  /// The address of the web app. The service only accepts sockets that name it as their origin.
  final Future<String> Function() webUrl;
  final SocketConnector _connector;
  final Random _random;
  final _open = <RealtimeConnection>{};

  RealtimeConnection connect(String channel, {required void Function(Json event) onEvent, void Function()? onOpen}) {
    final connection = RealtimeConnection._(this, channel, onEvent, onOpen);
    _open.add(connection);
    unawaited(connection._connect());
    return connection;
  }

  /// The app came back or the network returned: don't wait for the next attempt.
  void wake() {
    for (final connection in _open.toList()) {
      connection._wake();
    }
  }
}

class RealtimeConnection {
  RealtimeConnection._(this._client, this.channel, this._onEvent, this._onOpen);

  static const _badToken = 4401, _forbidden = 4403, _badChannel = 4400;

  final RealtimeClient _client;
  final String channel;
  final void Function(Json event) _onEvent;
  final void Function()? _onOpen;
  final ValueNotifier<LinkState> state = ValueNotifier(LinkState.connecting);

  WebSocketChannel? _socket;
  StreamSubscription<Object?>? _subscription;
  Timer? _timer;
  int _attempt = 0;
  bool _stopped = false;
  bool _connecting = false;

  Future<void> _connect() async {
    if (_stopped || _connecting) return;
    _connecting = true;
    state.value = LinkState.connecting;
    try {
      final token = _client.api.accessToken ?? await _client.api.refresh();
      if (_stopped) return;
      if (token == null) return _end();
      final origin = Uri.parse(await _client.webUrl()).origin;
      final socket = _client._connector(Uri.parse('${_client.api.config.rtUrl}/ws/$channel'), [
        'bearer',
        token,
      ], origin);
      await socket.ready;
      if (_stopped) {
        unawaited(socket.sink.close());
        return;
      }
      _socket = socket;
      _subscription = socket.stream.listen(_receive, onError: (_) {}, onDone: () => unawaited(_lost(socket.closeCode)));
    } on Object {
      if (!_stopped) _later();
    } finally {
      _connecting = false;
    }
    if (_socket != null && !_stopped) {
      state.value = LinkState.open;
      _onOpen?.call();
    }
  }

  void _receive(Object? frame) {
    final Json message;
    try {
      message = asJson(jsonDecode('$frame'));
    } on Object {
      return; // a frame we can't read
    }
    _attempt = 0; // the server accepts the socket before it checks the token, so only a message proves that it works
    if (message['type'] == 'ping') {
      send({'type': 'pong'});
    } else {
      _onEvent(message);
    }
  }

  Future<void> _lost(int? code) async {
    _socket = null;
    unawaited(_subscription?.cancel());
    if (_stopped) return;
    if (code == _forbidden || code == _badChannel) return _end();
    state.value = LinkState.waiting;
    if (code == _badToken) {
      try {
        if (await _client.api.refresh() == null) return _end();
      } on ApiException {
        // no connection: the next attempt tries again
      }
    }
    if (!_stopped) _later();
  }

  void _later() {
    state.value = LinkState.waiting;
    _timer?.cancel();
    final seconds = min(30, 1 << min(_attempt++, 5)); // 1, 2, 4 … 30
    _timer = Timer(Duration(milliseconds: seconds * 1000 + _client._random.nextInt(250)), () => unawaited(_connect()));
  }

  void _wake() {
    if (state.value != LinkState.waiting) return;
    _timer?.cancel();
    _attempt = 0;
    unawaited(_connect());
  }

  void _end() {
    state.value = LinkState.closed;
    _client._open.remove(this);
  }

  void send(Json message) => _socket?.sink.add(jsonEncode(message));

  void close() {
    _stopped = true;
    _timer?.cancel();
    unawaited(_subscription?.cancel());
    unawaited(_socket?.sink.close());
    _socket = null;
    _end();
  }
}
