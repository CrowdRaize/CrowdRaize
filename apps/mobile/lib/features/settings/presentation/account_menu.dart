import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

/// Settings and notifications, for the screens without the navigation bar.
class AccountMenu extends StatelessWidget {
  const AccountMenu({super.key});
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      IconButton(
        tooltip: 'Notifications',
        onPressed: () => context.push('/onboarding-status/notifications'),
        icon: const Icon(Icons.notifications_outlined),
      ),
      IconButton(
        tooltip: 'Settings',
        onPressed: () => context.push('/onboarding-status/settings'),
        icon: const Icon(Icons.settings_outlined),
      ),
    ],
  );
}
