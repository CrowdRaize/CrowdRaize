import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/json.dart';
import '../../../core/providers.dart';

final themeModeProvider = NotifierProvider<ThemeModeNotifier, ThemeMode>(ThemeModeNotifier.new);

class ThemeModeNotifier extends Notifier<ThemeMode> {
  static const _key = 'theme';
  @override
  ThemeMode build() => ThemeMode.values.asNameMap()[ref.watch(prefsProvider).getString(_key)] ?? ThemeMode.system;

  Future<void> set(ThemeMode mode) async {
    state = mode;
    await ref.read(prefsProvider).setString(_key, mode.name);
  }
}

/// `GET /onboarding/accreditation`, for investors.
extension type const Accreditation(Json json) {
  String get status => json.str('status');
  DateTime? get expiresAt => json.date('expires_at');
  int? get daysLeft => json.intOrNull('days_left');

  /// Missing, or ends within 14 days.
  bool get needsAttention => status != 'verified' || (daysLeft ?? 0) <= 14;
}

final accreditationProvider = FutureProvider.autoDispose<Accreditation>(
  (ref) async => Accreditation(asJson(await userApi(ref).get('/onboarding/accreditation'))),
);

final sessionsProvider = FutureProvider.autoDispose<List<Json>>(
  (ref) async => asPage(await userApi(ref).get('/auth/sessions')).rows,
);

/// One row of the notification settings.
extension type const Preference(Json json) {
  String get eventType => json.str('event_type');
  String get title => json.str('title');
  String get category => json.str('category_title');
  bool get mandatory => json.boolean('mandatory');
  bool supports(String channel) => json.strings('channels').contains(channel);
  bool isOn(String channel) => json.boolean(channel);
}

final preferencesProvider = AsyncNotifierProvider.autoDispose<PreferencesNotifier, List<Preference>>(
  PreferencesNotifier.new,
);

class PreferencesNotifier extends AsyncNotifier<List<Preference>> {
  static const _path = '/notifications/preferences';
  static List<Preference> _read(Object? answer) => [
    for (final row in asJson(answer).list('preferences')) Preference(row),
  ];

  @override
  Future<List<Preference>> build() async => _read(await userApi(ref).get(_path));

  /// The switch moves at once. If the server refuses, it goes back.
  Future<void> set(Preference row, String channel, bool on) async {
    final before = state.requireValue;
    final changed = Preference({...row.json, channel: on});
    state = AsyncData([for (final r in before) r.eventType == row.eventType ? changed : r]);
    try {
      await ref
          .read(apiProvider)
          .put(
            _path,
            body: {
              'preferences': [
                {
                  'event_type': row.eventType,
                  for (final name in const ['in_app', 'email', 'push']) name: changed.isOn(name),
                },
              ],
            },
          );
    } on Exception {
      if (ref.mounted) {
        state = AsyncData([for (final r in state.requireValue) r.eventType == row.eventType ? row : r]);
      }
      rethrow;
    }
  }
}
