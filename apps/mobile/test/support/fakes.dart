import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:crowdraise_mobile/app/app.dart';
import 'package:crowdraise_mobile/app/router.dart';
import 'package:crowdraise_mobile/core/api/api_client.dart';
import 'package:crowdraise_mobile/core/api/json.dart';
import 'package:crowdraise_mobile/core/auth/me.dart';
import 'package:crowdraise_mobile/core/config/app_config.dart';
import 'package:crowdraise_mobile/core/links.dart';
import 'package:crowdraise_mobile/core/pickers.dart';
import 'package:crowdraise_mobile/core/providers.dart';
import 'package:crowdraise_mobile/core/realtime/realtime_client.dart';
import 'package:crowdraise_mobile/core/storage/dashboard_cache.dart';
import 'package:crowdraise_mobile/core/storage/token_store.dart';
import 'package:crowdraise_mobile/core/uploads.dart';
import 'package:crowdraise_mobile/features/push/application/push_controller.dart';
import 'package:crowdraise_mobile/features/push/data/push_gateway.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import 'answers.dart';

const testConfig = AppConfig(
  apiBaseUrl: 'http://localhost:8000',
  rtUrl: 'ws://localhost:8002',
  flavor: 'dev',
  googleClientId: 'google-client',
);

/// Tall enough to build a whole page at once.
const wholePage = Size(360, 4000);

class Call {
  Call(this.method, this.path, this.query, this.headers, this.body);
  final String method;
  final String path;
  final Map<String, Object?> query;
  final Map<String, Object?> headers;
  final Object? body;
  String get route => '$method $path';
  Json get json => asJson(body);
  String? get key => headers['Idempotency-Key'] as String?;
}

class Answer {
  const Answer(this.status, [this.body, this.headers = const {}]);
  final int status;
  final Object? body;
  final Map<String, List<String>> headers;

  Answer.error(int status, String code, {String message = 'Server text', Json details = const {}})
    : this(status, {
        'error': {'code': code, 'message': message, 'details': details, 'request_id': 'req-1'},
      });
}

/// No answer at all.
class NoNetwork implements Exception {
  const NoNetwork();
}

typedef Handler = FutureOr<Object?> Function(Call call);

/// Answers the routes of a test and remembers every call. A handler returns the body, or an [Answer]; throwing
/// [NoNetwork] is a lost connection.
class FakeServer implements HttpClientAdapter {
  final routes = <String, Handler>{};
  final calls = <Call>[];
  bool down = false;

  void on(String route, Handler handler) => routes[route] = handler;
  void give(String route, Object? body) => routes[route] = (_) => body;
  List<Call> to(String route) => calls.where((call) => call.route == route).toList();

  @override
  Future<ResponseBody> fetch(RequestOptions o, Stream<Uint8List>? requestStream, Future<void>? cancelFuture) async {
    final path = o.uri.path.replaceFirst('/api/v1', '');
    final call = Call(o.method, path, o.queryParameters, o.headers, o.data);
    calls.add(call);
    if (down) throw const NoNetwork();
    final handler = routes[call.route];
    final result = handler == null ? Answer.error(404, 'not_found') : await handler(call);
    final answer = result is Answer ? result : Answer(200, result);
    final text = answer.body is String ? answer.body! as String : jsonEncode(answer.body);
    return ResponseBody.fromString(
      text,
      answer.status,
      headers: {
        'content-type': [answer.body is String ? 'text/html' : 'application/json'],
        ...answer.headers,
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

class MemoryTokens extends TokenStore {
  MemoryTokens([this.value]);
  String? value;
  @override
  Future<String?> read() async => value;
  @override
  Future<void> write(String token) async => value = token;
  @override
  Future<void> clear() async => value = null;
}

class MemoryCache extends DashboardCache {
  MemoryCache() : super(() => throw UnimplementedError());
  ({Me user, Json data, DateTime at})? saved;
  @override
  Future<void> save(Me user, Json data, {DateTime? at}) async =>
      saved = (user: user, data: data, at: at ?? DateTime.now());
  @override
  Future<({Me user, Json data, DateTime at})?> read() async => saved;
  @override
  Future<void> clear() async => saved = null;
}

class _Sink extends Fake implements WebSocketSink {
  _Sink(this.socket);
  final FakeSocket socket;
  @override
  void add(Object? data) => socket.sent.add(asJson(jsonDecode('$data')));
  @override
  Future<void> close([int? closeCode, String? closeReason]) async => socket.closedByApp = true;
}

/// One connection to the realtime service, played by the test.
class FakeSocket extends Fake implements WebSocketChannel {
  FakeSocket(this.channel, this.token);
  final String channel;
  final String token;
  final _messages = StreamController<Object?>();
  final sent = <Json>[];
  bool closedByApp = false;
  int? _code;

  void say(Json event) => _messages.add(jsonEncode(event));
  void event(String type, [Json data = const {}]) => say({'type': type, 'data': data});
  void drop([int code = 1006]) {
    _code = code;
    unawaited(_messages.close());
  }

  @override
  Future<void> get ready async {}
  @override
  Stream<Object?> get stream => _messages.stream;
  @override
  late final WebSocketSink sink = _Sink(this);
  @override
  int? get closeCode => _code;
}

class FakeSockets {
  final all = <FakeSocket>[];
  String? origin;
  WebSocketChannel connect(Uri uri, List<String> protocols, String from) {
    origin = from;
    final socket = FakeSocket(uri.path.replaceFirst('/ws/', ''), protocols.last);
    all.add(socket);
    return socket;
  }

  FakeSocket last(String channel) => all.lastWhere((socket) => socket.channel == channel && !socket.closedByApp);
}

class FakePush implements PushGateway {
  bool available = true;
  bool? permission = true;
  bool answer = true;
  int asked = 0;
  String fcm = 'token-1';
  PushMessage? first;
  final tokens = StreamController<String>.broadcast();
  final front = StreamController<PushMessage>.broadcast();
  final taps = StreamController<PushMessage>.broadcast();

  @override
  Future<bool> start() async => available;
  @override
  Future<bool?> allowed() async => permission;
  @override
  Future<bool> ask() async {
    asked++;
    permission = answer;
    return answer;
  }

  @override
  Future<String?> token() async => fcm;
  @override
  Future<void> forget() async {}
  @override
  Stream<String> get newTokens => tokens.stream;
  @override
  Stream<PushMessage> get foreground => front.stream;
  @override
  Stream<PushMessage> get opened => taps.stream;
  @override
  Future<PushMessage?> initial() async => first;
}

class FakeOnline extends OnlineNotifier {
  @override
  bool build() => true;
  void set({required bool online}) => state = online;
}

/// The whole app with everything around it replaced.
class Harness {
  final server = FakeServer();
  final sockets = FakeSockets();
  final tokens = MemoryTokens('refresh-0');
  final cache = MemoryCache();
  final push = FakePush()..available = false;
  final links = StreamController<Uri>.broadcast();
  final opened = <Uri>[];
  List<UploadFile> picked = [];
  late ProviderContainer container;
  late SharedPreferences prefs;

  /// Signs in this user at the start; null starts at the sign-in form.
  Future<void> start(
    WidgetTester tester, {
    Json? user,
    String? at,
    Json? mobile,
    Size size = const Size(360, 640),
    double textScale = 1,
    Brightness brightness = Brightness.light,
    Map<String, Object> saved = const {},
  }) async {
    tester.view
      ..physicalSize = size * 2
      ..devicePixelRatio = 2;
    tester.platformDispatcher
      ..textScaleFactorTestValue = textScale
      ..platformBrightnessTestValue = brightness;
    addTearDown(tester.view.reset);
    addTearDown(tester.platformDispatcher.clearAllTestValues);

    SharedPreferences.setMockInitialValues({'push_asked': true, ...saved});
    prefs = await SharedPreferences.getInstance();
    if (user == null) tokens.value = null;
    server.routes.putIfAbsent(
      'GET /mobile/config',
      () =>
          (_) => {...mobileConfig, ...?mobile},
    );
    if (user != null) {
      server.routes.putIfAbsent(
        'POST /auth/token/refresh',
        () =>
            (_) => sessionFor(user),
      );
    }
    for (final route in const ['GET /deals', 'GET /contracts', 'GET /notifications', 'GET /payouts']) {
      server.routes.putIfAbsent(
        route,
        () =>
            (_) => page([]),
      );
    }
    server.routes
      ..putIfAbsent(
        'GET /dashboards/founder',
        () =>
            (_) => founderDashboard,
      )
      ..putIfAbsent(
        'GET /dashboards/investor',
        () =>
            (_) => investorDashboard,
      )
      ..putIfAbsent(
        'GET /onboarding/accreditation',
        () =>
            (_) => accreditation(),
      );

    final api = ApiClient(
      config: testConfig,
      tokens: tokens,
      appVersion: '1.2.3',
      dio: Dio()..httpClientAdapter = server,
      retryDelay: Duration.zero,
    );
    container = ProviderContainer(
      retry: (_, _) => null,
      overrides: [
        configProvider.overrideWithValue(testConfig),
        appVersionProvider.overrideWithValue('1.2.3'),
        prefsProvider.overrideWithValue(prefs),
        platformProvider.overrideWithValue('android'),
        tokenStoreProvider.overrideWithValue(tokens),
        cacheProvider.overrideWithValue(cache),
        apiProvider.overrideWithValue(api),
        realtimeProvider.overrideWithValue(
          RealtimeClient(
            api,
            webUrl: () async => 'https://app.crowdraise.test',
            connector: sockets.connect,
            random: Random(1),
          ),
        ),
        onlineProvider.overrideWith(FakeOnline.new),
        pushGatewayProvider.overrideWithValue(push),
        incomingLinksProvider.overrideWithValue(links.stream),
        pickerProvider.overrideWithValue((_, {extensions = const [], limit = 1}) async => picked),
        uploadsProvider.overrideWithValue(
          Uploads(
            api,
            storage: Dio()..httpClientAdapter = server,
            pause: Duration.zero,
            strip: (bytes) async => bytes, // the real one runs in an isolate; it has its own test
          ),
        ),
        urlOpenerProvider.overrideWithValue((uri, {required inApp}) async {
          opened.add(uri);
          return true;
        }),
      ],
    );
    addTearDown(container.dispose);
    await tester.pumpWidget(UncontrolledProviderScope(container: container, child: const CrowdRaiseApp()));
    await settle(tester);
    if (at != null) {
      unawaited(container.read(routerProvider).push<void>(at));
      await settle(tester);
    }
  }

  String get path => container.read(routerProvider).state.uri.path;
  void goOffline() {
    server.down = true;
    (container.read(onlineProvider.notifier) as FakeOnline).set(online: false);
  }

  void goOnline() {
    server.down = false;
    (container.read(onlineProvider.notifier) as FakeOnline).set(online: true);
  }
}

/// Lets answers arrive. Not `pumpAndSettle`, because a progress circle never settles.
Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 25; i++) {
    await tester.pump(const Duration(milliseconds: 20));
  }
}

extension Tapping on WidgetTester {
  /// Scrolls to it and taps it.
  Future<void> tapOn(Object target) async {
    final finder = target is Finder ? target : find.text('$target');
    await ensureVisible(finder.last);
    await pump();
    await tap(finder.last);
    await settle(this);
  }

  Future<void> write(String label, String text) async {
    final field = find.widgetWithText(TextField, label);
    await ensureVisible(field.last);
    await enterText(field.last, text);
    await pump();
  }

  Future<void> scrollTo(Finder finder) async {
    await dragUntilVisible(finder, find.byType(Scrollable).last, const Offset(0, -200));
    await pump();
  }
}
