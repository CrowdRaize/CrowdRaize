import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/json.dart';
import '../../../core/paged.dart';
import '../../../core/providers.dart';

extension type const AppNotification(Json json) {
  String get id => json.str('id');
  String get type => json.str('type');
  String get title => json.str('title');
  String get body => json.str('body');
  String get path => json.str('path');
  Json get payload => json.obj('payload');
  bool get isRead => json['read_at'] != null;
  DateTime? get createdAt => json.date('created_at');

  static final _page = RegExp(r'^/(deals|contracts|disputes)/([0-9a-fA-F-]{36})(?=[/?#]|$)');

  /// The screen for the web path of the list. Pushes carry a ready link; the list has the web path only.
  String? get route {
    if (path.startsWith('/onboarding/') || path.startsWith('/account-status')) return '/onboarding-status';
    if (path.startsWith('/settings/')) return '/settings';
    final match = _page.firstMatch(path);
    if (match == null) return null;
    final route = '/${match[1]}/${match[2]}';
    if (match[1] != 'contracts') return route;
    final milestone = payload['milestone_id'];
    if (path.endsWith('#payments')) return '$route?tab=payments';
    if (milestone is String && path.contains('tab=milestones')) return '$route/milestones/$milestone';
    return route;
  }
}

final unreadProvider = FutureProvider<int>(
  (ref) async => asJson(await userApi(ref).get('/notifications/unread-count')).integer('count'),
);

final notificationsProvider = AsyncNotifierProvider.autoDispose<NotificationsNotifier, Paged<AppNotification>>(
  NotificationsNotifier.new,
);

class NotificationsNotifier extends PagedNotifier<AppNotification> {
  @override
  String get path => '/notifications';
  @override
  AppNotification read(Json row) => AppNotification(row);

  Future<void> markRead(AppNotification row) async {
    if (row.isRead) return;
    _mark((r) => r.id == row.id);
    try {
      await ref.read(apiProvider).post('/notifications/${row.id}/read');
    } finally {
      ref.invalidate(unreadProvider);
    }
  }

  Future<void> markAllRead() async {
    await ref.read(apiProvider).post('/notifications/read-all');
    _mark((_) => true);
    ref.invalidate(unreadProvider);
  }

  void _mark(bool Function(AppNotification row) which) {
    final now = DateTime.now().toUtc().toIso8601String();
    updateRows((r) => which(r) && !r.isRead ? AppNotification({...r.json, 'read_at': now}) : r);
  }
}
