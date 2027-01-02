import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:package_info_plus/package_info_plus.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'app/app.dart';
import 'core/config/app_config.dart';
import 'core/providers.dart';
import 'core/theme/theme.dart';
import 'core/widgets/widgets.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final AppConfig config;
  try {
    config = AppConfig.fromEnvironment(release: kReleaseMode);
  } on ConfigError catch (error) {
    runApp(ConfigErrorApp(error.message));
    return;
  }
  final (info, prefs) = await (PackageInfo.fromPlatform(), SharedPreferences.getInstance()).wait;
  runApp(
    ProviderScope(
      retry: (_, _) => null, // the screens have their own "Try again", and the API client retries reads
      overrides: [
        configProvider.overrideWithValue(config),
        appVersionProvider.overrideWithValue(info.version),
        prefsProvider.overrideWithValue(prefs),
      ],
      child: const CrowdRaiseApp(),
    ),
  );
}

/// A build without its settings says so and does nothing else.
class ConfigErrorApp extends StatelessWidget {
  const ConfigErrorApp(this.message, {super.key});
  final String message;
  @override
  Widget build(BuildContext context) => MaterialApp(
    theme: appTheme(Brightness.light),
    home: Scaffold(body: EmptyView(message, icon: Icons.settings_suggest_outlined)),
  );
}
