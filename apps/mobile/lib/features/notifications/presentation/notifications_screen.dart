import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/paged.dart';
import '../../../core/providers.dart';
import '../../../core/widgets/widgets.dart';
import '../../push/application/deep_link.dart';
import '../application/notifications.dart';

class NotificationsScreen extends ConsumerWidget {
  const NotificationsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final list = ref.read(notificationsProvider.notifier);
    final value = ref.watch(notificationsProvider);
    final unread = value.value?.rows.any((row) => !row.isRead) ?? false;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Notifications'),
        actions: [
          TextButton(
            onPressed: unread && ref.watch(onlineProvider) ? () => unawaited(_quiet(list.markAllRead())) : null,
            child: const Text('Mark all as read'),
          ),
        ],
      ),
      body: PagedView(
        value,
        empty: const EmptyView('You have no notifications.', icon: Icons.notifications_none),
        onRefresh: () => ref.refresh(notificationsProvider.future),
        onMore: list.more,
        row: (row) => Panel(
          onTap: () {
            unawaited(_quiet(list.markRead(row)));
            final route = row.route;
            if (route == null) return;
            if (route == '/onboarding-status' && ref.read(meProvider).isActive) return; // nothing left to do there
            openRoute(GoRouter.of(context), route);
          },
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (!row.isRead)
                  Padding(
                    padding: const EdgeInsets.only(top: 6, right: 8),
                    child: Icon(
                      Icons.circle,
                      size: 10,
                      color: Theme.of(context).colorScheme.primary,
                      semanticLabel: 'Not read',
                    ),
                  ),
                Expanded(
                  child: Text(row.title, style: TextStyle(fontWeight: row.isRead ? FontWeight.w500 : FontWeight.w700)),
                ),
              ],
            ),
            if (row.body.isNotEmpty) Text(row.body),
            smallGap,
            Muted(moment(row.createdAt)),
          ],
        ),
      ),
    );
  }

  /// Read marks are not worth an error message; the next load shows the truth.
  Future<void> _quiet(Future<void> work) async {
    try {
      await work;
    } on Exception {
      return;
    }
  }
}
