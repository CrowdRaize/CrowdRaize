import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_exception.dart';
import '../api/json.dart';
import '../providers.dart';
import 'me.dart';

enum SessionPhase { starting, unreachable, signedOut, signedIn }

class Session {
  const Session(this.phase, [this.me]);
  final SessionPhase phase;
  final Me? me;
}

final sessionProvider = NotifierProvider<SessionController, Session>(SessionController.new);

/// The signed-in user. Only for screens behind the sign-in.
final meProvider = Provider<Me>((ref) => ref.watch(sessionProvider).me ?? const Me({}));

/// Work to do while the session still works, such as removing the device from the push list.
typedef BeforeSignOut = Future<void> Function();

class SessionController extends Notifier<Session> {
  final _beforeSignOut = <BeforeSignOut>[];

  @override
  Session build() {
    final api = ref.watch(apiProvider);
    api.onUser = (user) => state = Session(SessionPhase.signedIn, Me(user));
    api.onSessionLost = () => unawaited(_forget());
    return const Session(SessionPhase.starting);
  }

  void beforeSignOut(BeforeSignOut work) => _beforeSignOut.add(work);

  /// Continue the stored session. Without a connection the last dashboard tells who the user is.
  Future<void> start() async {
    final api = ref.read(apiProvider);
    try {
      if (await api.refresh() == null) await _forget();
    } on ApiException {
      final saved = await ref.read(cacheProvider).read();
      state = saved == null ? const Session(SessionPhase.unreachable) : Session(SessionPhase.signedIn, saved.user);
    }
  }

  /// The answer of every kind of sign-in.
  Future<void> begin(Json answer) async {
    final user = Me(answer.obj('user'));
    final saved = await ref.read(cacheProvider).read();
    if (saved != null && saved.user.id != user.id) await ref.read(cacheProvider).clear();
    await ref.read(apiProvider).startSession(answer);
    state = Session(SessionPhase.signedIn, user);
  }

  Future<void> reloadMe() async {
    final user = Me(asJson(await ref.read(apiProvider).get('/auth/me')));
    if (state.phase == SessionPhase.signedIn) state = Session(SessionPhase.signedIn, user);
  }

  /// Signing out always works on the phone, also when the server can't be reached.
  Future<void> signOut({bool everywhere = false}) async {
    final api = ref.read(apiProvider);
    if (everywhere) {
      await api.post('/auth/logout-all'); // if this fails the user must know, so nothing is removed yet
    } else {
      for (final work in _beforeSignOut) {
        await _try(work);
      }
      final token = await ref.read(tokenStoreProvider).read();
      if (token != null) {
        await _try(() => api.post('/auth/logout', body: {'refresh_token': token}, auth: false));
      }
    }
    await _forget();
  }

  Future<void> _try(Future<Object?> Function() work) async {
    try {
      await work().timeout(const Duration(seconds: 5));
    } on Object {
      // The server ends the session by itself when it expires.
    }
  }

  Future<void> _forget() async {
    await ref.read(apiProvider).endSession();
    await ref.read(cacheProvider).clear();
    state = const Session(SessionPhase.signedOut);
  }
}
