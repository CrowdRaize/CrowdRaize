import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/config/mobile_config.dart';
import '../../../core/providers.dart';
import '../data/push_gateway.dart';
import 'deep_link.dart';

final pushGatewayProvider = Provider<PushGateway>((_) => FirebaseGateway());

enum PushStatus {
  /// The build has no Firebase files.
  unavailable,
  notAsked,
  off,
  on,
}

final pushProvider = NotifierProvider<PushController, PushStatus>(PushController.new);

/// Registers the phone after every sign-in and hands messages to the app. A failure here never stops anything else.
class PushController extends Notifier<PushStatus> {
  static const _askedKey = 'push_asked';
  String? _deviceId;
  final _ready = Completer<void>();

  PushGateway get _gateway => ref.read(pushGatewayProvider);

  @override
  PushStatus build() {
    ref.read(sessionProvider.notifier).beforeSignOut(_unregister);
    ref.listen(sessionProvider.select((session) => session.me?.id), (_, id) {
      if (id != null) unawaited(_register());
    });
    return PushStatus.unavailable;
  }

  Future<void> start() async {
    try {
      if (await _gateway.start()) {
        _gateway.newTokens.listen((token) => unawaited(_register(token)));
        await refreshStatus();
      }
    } on Object {
      // Push stays off.
    } finally {
      _ready.complete();
    }
  }

  Future<void> refreshStatus() async {
    final allowed = await _gateway.allowed();
    final asked = ref.read(prefsProvider).getBool(_askedKey) ?? false;
    state = switch (allowed) {
      true => PushStatus.on,
      null when !asked => PushStatus.notAsked,
      // Android reports "denied" before the first question, too.
      false when !asked => PushStatus.notAsked,
      _ => PushStatus.off,
    };
    // Not awaited: it waits for `start`, which waits for this.
    if (state == PushStatus.on) unawaited(_register());
  }

  /// Asked once. After a refusal only the phone's settings can turn it on.
  Future<void> ask({required bool accepted}) async {
    await ref.read(prefsProvider).setBool(_askedKey, true);
    state = accepted && await _gateway.ask() ? PushStatus.on : PushStatus.off;
    if (state == PushStatus.on) await _register();
  }

  Future<void> _register([String? newToken]) async {
    await _ready.future;
    final user = ref.read(sessionProvider).me?.id;
    if (user == null || state != PushStatus.on) return;
    try {
      final token = newToken ?? await _gateway.token();
      if (token == null) return;
      final answer = await ref
          .read(apiProvider)
          .post(
            '/mobile/devices',
            body: {
              'platform': ref.read(platformProvider),
              'fcm_token': token,
              'app_version': ref.read(appVersionProvider),
            },
          );
      _deviceId = asJson(answer).str('id');
    } on Exception {
      // The next start or token tries again.
    }
  }

  Future<void> _unregister() async {
    final id = _deviceId;
    _deviceId = null;
    if (id == null) return;
    await ref.read(apiProvider).delete('/mobile/devices/$id');
    await _gateway.forget();
  }
}

final linkInboxProvider = Provider<LinkInbox>(LinkInbox.new);

/// The one way into the app from outside.
class LinkInbox {
  LinkInbox(this._ref, {PendingLink? pending}) : _pending = pending ?? PendingLink();
  static const lastUserKey = 'last_user';

  final Ref _ref;
  final PendingLink _pending;

  /// Set by the app: shows a route.
  void Function(String route)? onOpen;

  String routeOf(String link) => DeepLinkParser.parse(link, webUrl: _ref.read(mobileConfigProvider).value?.webUrl);

  void open(String link) => _openRoute(routeOf(link));

  void _openRoute(String route) {
    final me = _ref.read(sessionProvider).me;
    if (me != null && me.isActive) {
      onOpen?.call(route);
    } else {
      _pending.keep(route, userId: me?.id ?? _ref.read(prefsProvider).getString(lastUserKey));
    }
  }

  void openPush(PushMessage message) {
    open(message.link);
    final id = message.notificationId;
    if (id != null && RegExp(r'^[0-9a-fA-F-]{36}$').hasMatch(id) && _ref.read(sessionProvider).me != null) {
      unawaited(_ref.read(apiProvider).post('/notifications/$id/read').then((_) {}, onError: (_) {}));
    }
  }

  /// Somebody signed in: open what was waiting for them.
  void signedIn() {
    final me = _ref.read(sessionProvider).me;
    if (me == null) return;
    unawaited(_ref.read(prefsProvider).setString(lastUserKey, me.id));
    if (!me.isActive) return;
    final route = _pending.take(me.id);
    if (route != null) onOpen?.call(route);
  }
}
