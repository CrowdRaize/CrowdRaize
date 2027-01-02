/// What the app needs to know before it starts. All values come from `--dart-define` (see `README.md`).
class AppConfig {
  const AppConfig({
    required this.apiBaseUrl,
    required this.rtUrl,
    required this.flavor,
    this.googleClientId = '',
    this.linkedinClientId = '',
  });

  factory AppConfig.fromEnvironment({required bool release}) => AppConfig.parse(
    apiBaseUrl: const String.fromEnvironment('API_BASE_URL'),
    rtUrl: const String.fromEnvironment('RT_URL'),
    flavor: const String.fromEnvironment('FLAVOR'),
    googleClientId: const String.fromEnvironment('GOOGLE_CLIENT_ID'),
    linkedinClientId: const String.fromEnvironment('LINKEDIN_CLIENT_ID'),
    release: release,
  );

  factory AppConfig.parse({
    required String apiBaseUrl,
    required String rtUrl,
    required String flavor,
    required bool release,
    String googleClientId = '',
    String linkedinClientId = '',
  }) {
    final missing = [if (apiBaseUrl.isEmpty) 'API_BASE_URL', if (rtUrl.isEmpty) 'RT_URL', if (flavor.isEmpty) 'FLAVOR'];
    if (missing.isNotEmpty) throw ConfigError('Missing settings: ${missing.join(', ')}. Pass them with --dart-define.');
    if (flavor != 'dev' && flavor != 'prod') throw ConfigError('FLAVOR must be dev or prod, not "$flavor".');
    final api = Uri.tryParse(apiBaseUrl), rt = Uri.tryParse(rtUrl);
    if (api == null || api.host.isEmpty) throw const ConfigError('API_BASE_URL is not an address.');
    if (rt == null || rt.host.isEmpty) throw const ConfigError('RT_URL is not an address.');
    final plain = api.scheme != 'https' || rt.scheme != 'wss';
    if (plain && (release || flavor == 'prod')) {
      throw const ConfigError('This build only connects through https and wss.');
    }
    if (plain && !(_isLocal(api.host) && _isLocal(rt.host))) {
      throw const ConfigError('Plain http and ws are allowed on local addresses only.');
    }
    return AppConfig(
      apiBaseUrl: apiBaseUrl.replaceAll(RegExp(r'/+$'), ''),
      rtUrl: rtUrl.replaceAll(RegExp(r'/+$'), ''),
      flavor: flavor,
      googleClientId: googleClientId,
      linkedinClientId: linkedinClientId,
    );
  }

  final String apiBaseUrl;
  final String rtUrl;
  final String flavor;
  final String googleClientId;
  final String linkedinClientId;

  bool get isDev => flavor == 'dev';

  static bool _isLocal(String host) =>
      host == 'localhost' ||
      host.endsWith('.localhost') ||
      RegExp(r'^(127\.\d+|10\.\d+|192\.168|172\.(1[6-9]|2\d|3[01]))\.\d+\.\d+$').hasMatch(host);
}

class ConfigError implements Exception {
  const ConfigError(this.message);
  final String message;
  @override
  String toString() => message;
}
