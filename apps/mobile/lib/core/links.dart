import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:url_launcher/url_launcher.dart';

import 'api/api_exception.dart';
import 'config/mobile_config.dart';

typedef UrlOpener = Future<bool> Function(Uri uri, {required bool inApp});

/// Replaced in tests.
final urlOpenerProvider = Provider<UrlOpener>(
  (_) =>
      (uri, {required inApp}) =>
          launchUrl(uri, mode: inApp ? LaunchMode.inAppBrowserView : LaunchMode.externalApplication),
);

final linksProvider = Provider<Links>(Links.new);

/// Opens pages outside the app, in a browser that shows the address and that the app can't read.
class Links {
  Links(this._ref);
  final Ref _ref;

  Future<void> open(String url) async {
    final config = await _ref.read(mobileConfigProvider.future);
    final uri = Uri.tryParse(url);
    if (uri == null || !config.allows(uri)) {
      throw const UserMessage('This link was not opened, because its address is not on the list of trusted sites.');
    }
    await _launch(uri, inApp: true);
  }

  /// A page of the web app, for what the phone app doesn't do.
  Future<void> openWeb(String path) async {
    final config = await _ref.read(mobileConfigProvider.future);
    await _launch(Uri.parse('${config.webUrl}$path'), inApp: true);
  }

  Future<void> openStore(String url) => _launch(Uri.parse(url), inApp: false);

  Future<void> _launch(Uri uri, {required bool inApp}) async {
    if (!await _ref.read(urlOpenerProvider)(uri, inApp: inApp)) {
      throw const UserMessage('No browser could open this page.');
    }
  }
}
