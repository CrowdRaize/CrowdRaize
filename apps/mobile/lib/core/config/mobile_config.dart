import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/json.dart';
import '../providers.dart';

/// `GET /mobile/config`: the update check, the switches and the hosts the app may open.
extension type const MobileConfig(Json json) {
  String get update => json.str('update');
  String get latestVersion => json.str('latest_version');
  String get storeUrl => json.str('store_url');
  String get webUrl => json.str('web_url');
  List<String> get linkHosts => json.strings('link_hosts');

  /// Features are on unless the server switches them off.
  bool enabled(String flag) => json.obj('feature_flags')[flag] != false;

  /// Links from the API are data. They open only on these hosts, so a changed link can't show a false payment page.
  bool allows(Uri uri) {
    if (uri.host.isEmpty || uri.userInfo.isNotEmpty) return false;
    final web = Uri.parse(webUrl);
    final local = uri.scheme == 'http' && web.scheme == 'http'; // local development only
    if (uri.scheme != 'https' && !local) return false;
    final host = uri.host.toLowerCase();
    return linkHosts.any((allowed) => allowed.startsWith('.') ? host.endsWith(allowed) : host == allowed);
  }
}

final mobileConfigProvider = FutureProvider<MobileConfig>((ref) async {
  final answer = await ref
      .watch(apiProvider)
      .get(
        '/mobile/config',
        query: {'platform': ref.watch(platformProvider), 'version': ref.watch(appVersionProvider)},
        auth: false,
      );
  return MobileConfig(asJson(answer));
});
