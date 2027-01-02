import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/json.dart';
import '../../../core/auth/me.dart';
import '../../../core/auth/session.dart';
import '../../../core/providers.dart';

class DashboardData {
  const DashboardData(this.json, this.at, {this.saved = false});
  final Json json;
  final DateTime at;

  /// Read from the phone, and not confirmed by the server yet.
  final bool saved;
}

/// By user id. While a provider loads again, Riverpod keeps its old value on screen; with one provider for everybody
/// the next person on this phone would see the previous person's money until their own arrives.
final dashboardProvider = AsyncNotifierProvider.autoDispose.family<DashboardNotifier, DashboardData, String>(
  DashboardNotifier.new,
);

/// Shows the saved dashboard first, then the one of the server. Reloads when the server says that it changed, at most
/// once every two seconds.
class DashboardNotifier extends AsyncNotifier<DashboardData> {
  DashboardNotifier(this.userId);
  final String userId;

  static const _quiet = Duration(seconds: 2);
  Timer? _timer;

  @override
  Future<DashboardData> build() async {
    final me = ref.read(meProvider);
    if (me.id != userId || !me.isParty) return DashboardData(const {}, DateTime.now());
    final connection = ref
        .read(realtimeProvider)
        .connect(
          'dashboard:${me.id}',
          onEvent: (event) {
            if (event['type'] == 'dashboard.invalidate') _timer ??= Timer(_quiet, () => unawaited(_changed()));
          },
        );
    ref.onDispose(() {
      _timer?.cancel();
      _timer = null;
      connection.close();
    });

    final saved = await ref.read(cacheProvider).read();
    if (saved != null && saved.user.id == me.id && saved.user.role == me.role) {
      unawaited(Future.microtask(refresh));
      return DashboardData(saved.data, saved.at, saved: true);
    }
    return _load(me);
  }

  Future<DashboardData> _load(Me me) async {
    final json = asJson(await ref.read(apiProvider).get('/dashboards/${me.role}'));
    final at = DateTime.now();
    await ref.read(cacheProvider).save(me, json, at: at);
    if (ref.read(sessionProvider).me?.id != me.id) await ref.read(cacheProvider).clear(); // signed out meanwhile
    return DashboardData(json, at);
  }

  Future<void> _changed() async {
    _timer = null;
    await refresh();
  }

  /// What is on screen stays there when this fails; its time says how old it is.
  Future<void> refresh() async {
    final me = ref.read(sessionProvider).me;
    if (me == null || me.id != userId || !me.isParty) return;
    try {
      final data = await _load(me);
      if (ref.mounted && ref.read(sessionProvider).me?.id == userId) state = AsyncData(data);
    } on Exception catch (error, stack) {
      final shown = state.value;
      if (ref.mounted) {
        state = shown == null ? AsyncError(error, stack) : AsyncData(DashboardData(shown.json, shown.at, saved: true));
      }
    }
  }
}

/// The founder's latest payouts. They are not part of the dashboard answer and are not saved.
final payoutsProvider = FutureProvider.autoDispose<List<Json>>((ref) async {
  final id = ref.watch(meProvider.select((me) => me.id));
  ref.watch(dashboardProvider(id).select((value) => value.value?.at));
  return asPage(await userApi(ref).get('/payouts')).rows.take(3).toList();
});
