import 'dart:async';

import 'package:crowdraise_mobile/core/api/api_client.dart';
import 'package:crowdraise_mobile/core/api/api_exception.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import '../support/answers.dart';
import '../support/fakes.dart';

void main() {
  late FakeServer server;
  late MemoryTokens tokens;
  late ApiClient api;
  var lost = 0;

  setUp(() {
    server = FakeServer();
    tokens = MemoryTokens('refresh-old');
    lost = 0;
    api = ApiClient(
      config: testConfig,
      tokens: tokens,
      dio: Dio()..httpClientAdapter = server,
      retryDelay: Duration.zero,
    )..accessToken = 'access-old';
    api.onSessionLost = () => lost++;
  });

  Future<ApiException> failure(Future<Object?> call) async {
    try {
      await call;
    } on ApiException catch (error) {
      return error;
    }
    fail('The call should fail.');
  }

  /// The old token has expired; anything newer works.
  void expired(String route) => server.on(
    route,
    (call) => call.headers['Authorization'] == 'Bearer access-old' ? Answer.error(401, 'token_expired') : {'ok': true},
  );

  test('MOB-T13 turns every kind of failure into a clear ApiException', () async {
    server
      ..on('GET /a', (_) => Answer.error(409, 'version_conflict', details: {'x': 1}))
      ..give('GET /b', const Answer(502, '<html>Bad gateway</html>'))
      ..on('GET /c', (_) => throw const NoNetwork())
      ..on(
        'GET /d',
        (_) => Answer.error(
          400,
          'validation_error',
          details: {
            'fields': {
              'email': ['Enter a valid email.'],
            },
          },
        ),
      )
      ..give(
        'GET /e',
        const Answer(
          429,
          {
            'error': {'code': 'rate_limited', 'message': 'Slow'},
          },
          {
            'retry-after': ['30'],
          },
        ),
      );
    final conflict = await failure(api.get('/a'));
    expect((conflict.status, conflict.code, conflict.requestId), (409, 'version_conflict', 'req-1'));
    expect(errorText(conflict), contains('You now see the latest version'));
    final html = await failure(api.get('/b'));
    expect((html.status, html.code), (502, 'internal_error'));
    expect(errorText(html), isNot(contains('<html>')));
    expect((await failure(api.get('/c'))).isNetwork, isTrue);
    expect(errorText(await failure(api.get('/d'))), 'Enter a valid email.');
    expect(errorText(await failure(api.get('/e'))), 'Too many requests. Try again in 30 seconds.');
  });

  test('MOB-T14 three parallel 401s share one refresh', () async {
    expired('GET /x');
    server.on('POST /auth/token/refresh', (_) => sessionFor(founder));
    await Future.wait([api.get('/x'), api.get('/x'), api.get('/x')]);
    expect(server.to('POST /auth/token/refresh'), hasLength(1));
    expect(server.to('GET /x'), hasLength(6));
    expect(tokens.value, isNot('refresh-old'));
  });

  test('MOB-T15 a refused refresh ends the session and empties the storage', () async {
    expired('GET /x');
    server.on('POST /auth/token/refresh', (_) => Answer.error(401, 'token_revoked'));
    expect((await failure(api.get('/x'))).status, 401);
    expect((tokens.value, api.accessToken, lost), (null, null, 1));
  });

  test('a refresh without a connection keeps the session', () async {
    expired('GET /x');
    server.on('POST /auth/token/refresh', (_) => throw const NoNetwork());
    expect((await failure(api.get('/x'))).isNetwork, isTrue);
    expect((tokens.value, lost), ('refresh-old', 0));
  });

  test('MOB-T16 a second 401 after the repeat is not tried again', () async {
    server
      ..on('GET /x', (_) => Answer.error(401, 'token_expired'))
      ..on('POST /auth/token/refresh', (_) => sessionFor(founder));
    expect((await failure(api.get('/x'))).status, 401);
    expect(server.to('GET /x'), hasLength(2));
  });

  test('a sign-out during a refresh is not undone', () async {
    final answer = Completer<Object?>();
    server.on('POST /auth/token/refresh', (_) => answer.future);
    final refreshing = api.refresh();
    await Future<void>.delayed(Duration.zero);
    await api.endSession();
    answer.complete(sessionFor(founder));
    expect(await refreshing, isNull);
    expect((tokens.value, api.accessToken), (null, null));
  });

  test('MOB-T17 a repeat after a lost answer has the same key, a new action has a new one', () async {
    final key = ActionKey();
    server.on('POST /pay', (_) => throw const NoNetwork());
    await failure(api.idempotentPost('/pay', key: key));
    server.give('POST /pay', {'ok': true});
    await api.idempotentPost('/pay', key: key);
    await api.idempotentPost('/pay', key: key);
    final keys = [for (final call in server.to('POST /pay')) call.key];
    expect(keys[0], keys[1]);
    expect(keys[2], isNot(keys[1]));
  });

  test('MOB-T18 only reading is repeated on a lost connection', () async {
    server
      ..on('GET /x', (_) => throw const NoNetwork())
      ..on('POST /x', (_) => throw const NoNetwork());
    await failure(api.get('/x'));
    await failure(api.post('/x'));
    expect(server.to('GET /x'), hasLength(3));
    expect(server.to('POST /x'), hasLength(1));
  });
}
