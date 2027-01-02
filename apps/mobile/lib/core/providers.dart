import 'dart:async';
import 'dart:io';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'api/api_client.dart';
import 'auth/session.dart';
import 'config/app_config.dart';
import 'config/mobile_config.dart';
import 'realtime/realtime_client.dart';
import 'storage/dashboard_cache.dart';
import 'storage/token_store.dart';

/// Filled in by `main`.
final configProvider = Provider<AppConfig>((_) => throw UnimplementedError());
final appVersionProvider = Provider<String>((_) => '0.0.0');
final prefsProvider = Provider<SharedPreferences>((_) => throw UnimplementedError());

final platformProvider = Provider<String>((_) => Platform.isIOS ? 'ios' : 'android');
final tokenStoreProvider = Provider<TokenStore>((_) => TokenStore());
final cacheProvider = Provider<DashboardCache>(
  (ref) => DashboardCache(getApplicationSupportDirectory, appVersion: ref.watch(appVersionProvider)),
);

final apiProvider = Provider<ApiClient>(
  (ref) => ApiClient(
    config: ref.watch(configProvider),
    tokens: ref.watch(tokenStoreProvider),
    appVersion: ref.watch(appVersionProvider),
    language: Platform.localeName.replaceAll('_', '-').split('.').first,
  ),
);

final realtimeProvider = Provider<RealtimeClient>(
  (ref) => RealtimeClient(
    ref.watch(apiProvider),
    webUrl: () async {
      if (ref.read(mobileConfigProvider).hasError) ref.invalidate(mobileConfigProvider); // it was offline: ask again
      return (await ref.read(mobileConfigProvider.future)).webUrl;
    },
  ),
);

/// The API for data of the signed-in user. Every provider that loads such data uses it, so nothing that one user loaded
/// is ever shown to the next one.
ApiClient userApi(Ref ref) {
  ref.watch(sessionProvider.select((session) => session.me?.id));
  return ref.watch(apiProvider);
}

/// Whether the phone has a network. Without one, every action is switched off and lists stay readable.
final onlineProvider = NotifierProvider<OnlineNotifier, bool>(OnlineNotifier.new);

class OnlineNotifier extends Notifier<bool> {
  @override
  bool build() {
    final connectivity = Connectivity();
    void update(List<ConnectivityResult> results) => state = results.any((r) => r != ConnectivityResult.none);
    final subscription = connectivity.onConnectivityChanged.listen(update);
    ref.onDispose(subscription.cancel);
    unawaited(connectivity.checkConnectivity().then(update, onError: (_) {}));
    return true;
  }
}
