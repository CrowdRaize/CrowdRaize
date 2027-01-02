import 'dart:convert';
import 'dart:io';

import '../api/json.dart';
import '../auth/me.dart';

/// The last dashboard of one user, for reading without a connection (MOB-A15: nothing else is kept).
///
/// One JSON file in the app's private folder. There is exactly one record, always read and written as a whole, so a
/// database package would add nothing.
class DashboardCache {
  DashboardCache(this._folder, {this.appVersion = ''});

  /// Raise it when the app reads the stored JSON differently. Older files are then ignored.
  static const version = 1;

  final Future<Directory> Function() _folder;
  final String appVersion;

  Future<File> get _file async => File('${(await _folder()).path}/dashboard.json');

  Future<void> save(Me user, Json data, {DateTime? at}) async {
    final file = await _file;
    final draft = File('${file.path}.new');
    await draft.writeAsString(
      jsonEncode({
        'version': version,
        'app_version': appVersion,
        'user': user.json,
        'at': (at ?? DateTime.now()).toUtc().toIso8601String(),
        'data': data,
      }),
      flush: true,
    );
    await draft.rename(file.path); // so a crash never leaves half a file
  }

  Future<({Me user, Json data, DateTime at})?> read() async {
    try {
      final saved = asJson(jsonDecode(await (await _file).readAsString()));
      final at = saved.date('at');
      if (saved['version'] != version || at == null) return null;
      return (user: Me(saved.obj('user')), data: saved.obj('data'), at: at);
    } on Object {
      return null; // none yet, or not readable
    }
  }

  Future<void> clear() async {
    final file = await _file;
    if (file.existsSync()) await file.delete();
  }
}
