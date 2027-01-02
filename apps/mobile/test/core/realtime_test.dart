import 'dart:math';

import 'package:crowdraise_mobile/core/api/api_client.dart';
import 'package:crowdraise_mobile/core/realtime/realtime_client.dart';
import 'package:dio/dio.dart';
import 'package:fake_async/fake_async.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/answers.dart';
import '../support/fakes.dart';

void main() {
  late FakeServer server;
  late FakeSockets sockets;
  late RealtimeClient client;

  setUp(() {
    server = FakeServer()..on('POST /auth/token/refresh', (_) => sessionFor(founder));
    sockets = FakeSockets();
    final api = ApiClient(config: testConfig, tokens: MemoryTokens('r'), dio: Dio()..httpClientAdapter = server)
      ..accessToken = 'access-old';
    client = RealtimeClient(
      api,
      webUrl: () async => 'https://app.crowdraise.test/x',
      connector: sockets.connect,
      random: Random(1),
    );
  });

  test(
    'MOB-T19 answers a ping and passes on other events',
    () => fakeAsync((time) {
      final events = <String>[];
      client.connect('room:1', onEvent: (event) => events.add('${event['type']}'));
      time.flushMicrotasks();
      sockets.all.single
        ..say({'type': 'ping'})
        ..event('message.new');
      time.flushMicrotasks();
      expect(sockets.all.single.sent, [
        {'type': 'pong'},
      ]);
      expect(events, ['message.new']);
      expect(sockets.all.single.token, 'access-old');
      expect(sockets.origin, 'https://app.crowdraise.test');
    }),
  );

  test(
    'MOB-T19 waits 1, 2, 4 and at most 30 seconds',
    () => fakeAsync((time) {
      client.connect('room:1', onEvent: (_) {});
      time.flushMicrotasks();
      for (final seconds in [1, 2, 4, 8, 16, 30, 30]) {
        final before = sockets.all.length;
        sockets.all.last.drop();
        time.elapse(Duration(milliseconds: seconds * 1000 - 1));
        expect(sockets.all, hasLength(before), reason: 'before $seconds s');
        time.elapse(const Duration(milliseconds: 252));
        expect(sockets.all, hasLength(before + 1), reason: 'after $seconds s');
      }
    }),
  );

  test(
    'MOB-T19 renews the token after 4401 and stops after 4403',
    () => fakeAsync((time) {
      final link = client.connect('room:1', onEvent: (_) {});
      time.flushMicrotasks();
      sockets.all.last.drop(4401);
      time.elapse(const Duration(seconds: 2));
      expect(server.to('POST /auth/token/refresh'), hasLength(1));
      expect(sockets.all, hasLength(2));
      expect(sockets.all.last.token, isNot('access-old'));
      sockets.all.last.drop(4403);
      time.elapse(const Duration(minutes: 5));
      expect(sockets.all, hasLength(2));
      expect(link.state.value, LinkState.closed);
    }),
  );

  test(
    'a closed connection never comes back',
    () => fakeAsync((time) {
      final link = client.connect('room:1', onEvent: (_) {});
      time.flushMicrotasks();
      sockets.all.last.drop();
      time.flushMicrotasks();
      link.close();
      client.wake();
      time.elapse(const Duration(minutes: 5));
      expect(sockets.all, hasLength(1));
    }),
  );
}
