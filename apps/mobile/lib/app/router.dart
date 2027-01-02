import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../core/auth/me.dart';
import '../core/auth/session.dart';
import '../core/providers.dart';
import '../core/widgets/widgets.dart';
import '../features/auth/application/social_sign_in.dart';
import '../features/auth/presentation/auth_screens.dart';
import '../features/contracts/presentation/briefing_screen.dart';
import '../features/contracts/presentation/contract_screen.dart';
import '../features/contracts/presentation/contracts_screen.dart';
import '../features/contracts/presentation/dispute_screens.dart';
import '../features/contracts/presentation/milestone_screen.dart';
import '../features/dashboard/presentation/dashboard_screen.dart';
import '../features/deals/presentation/deal_room_screen.dart';
import '../features/deals/presentation/deals_screen.dart';
import '../features/notifications/presentation/notifications_screen.dart';
import '../features/onboarding/presentation/onboarding_screen.dart';
import '../features/settings/presentation/settings_screens.dart';
import 'debug_screen.dart';

const _start = '/start', _login = '/login', _status = '/onboarding-status', _home = '/dashboard', _signup = '/signup';
const _authPages = {_login, '/register', '/check-email', '/forgot', _signup};

/// Where this user has to be instead of `path`. Null when `path` is right.
///
/// The server checks every request itself; this only keeps people from screens that can't work for them.
String? redirectFor(Session session, String path, {bool socialSignup = false}) {
  final me = session.me;
  switch (session.phase) {
    case SessionPhase.starting || SessionPhase.unreachable:
      return path == _start ? null : _start;
    case SessionPhase.signedOut:
      if (socialSignup) return path == _signup ? null : _signup;
      return _authPages.contains(path) && path != _signup ? null : _login;
    case SessionPhase.signedIn when me == null || !me.isActive:
      return path.startsWith(_status) || path.startsWith('/settings/') || path == '/debug' ? null : _status;
    case SessionPhase.signedIn:
      if (path == _start || path == _status || _authPages.contains(path)) return _home;
      final dealing = path.startsWith('/deals') || path.startsWith('/contracts') || path.startsWith('/disputes');
      return dealing && !me!.isParty ? _home : null;
  }
}

final _root = GlobalKey<NavigatorState>();

final routerProvider = Provider<GoRouter>((ref) {
  final changed = ValueNotifier(0);
  ref
    ..listen(sessionProvider, (_, _) => changed.value++)
    ..listen(socialProvider, (_, _) => changed.value++)
    ..onDispose(changed.dispose);

  final router = GoRouter(
    navigatorKey: _root,
    initialLocation: _start,
    refreshListenable: changed,
    redirect: (_, state) =>
        redirectFor(ref.read(sessionProvider), state.uri.path, socialSignup: ref.read(socialProvider).signup != null),
    // Links from outside come through LinkInbox, which checks them. What the system opens directly ends here.
    onException: (_, _, router) => router.go(_start),
    routes: [
      GoRoute(path: _start, builder: (_, _) => const StartScreen()),
      GoRoute(path: _login, builder: (_, _) => const LoginScreen()),
      GoRoute(path: '/register', builder: (_, _) => const RegisterScreen()),
      GoRoute(
        path: '/check-email',
        builder: (_, state) => CheckEmailScreen(email: state.extra is String ? state.extra! as String : ''),
      ),
      GoRoute(path: '/forgot', builder: (_, _) => const ForgotScreen()),
      GoRoute(path: _signup, builder: (_, _) => const SocialSignupScreen()),
      GoRoute(
        path: _status,
        builder: (_, _) => const OnboardingScreen(),
        routes: [
          GoRoute(path: 'notifications', builder: (_, _) => const NotificationsScreen()),
          GoRoute(path: 'settings', builder: (_, _) => const SettingsScreen()),
        ],
      ),
      StatefulShellRoute.indexedStack(
        builder: (_, _, shell) => HomeFrame(shell),
        branches: [
          for (final (path, screen) in const [
            (_home, DashboardScreen()),
            ('/deals', DealsScreen()),
            ('/contracts', ContractsScreen()),
            ('/notifications', NotificationsScreen()),
            ('/settings', SettingsScreen()),
          ])
            StatefulShellBranch(
              routes: [GoRoute(path: path, builder: (_, _) => screen)],
            ),
        ],
      ),
      GoRoute(
        path: '/deals/:id',
        builder: (_, state) => DealRoomScreen(key: state.pageKey, id: state.pathParameters['id']!),
      ),
      GoRoute(
        path: '/contracts/:id',
        builder: (_, state) => ContractScreen(
          key: ValueKey(state.uri), // a link to another tab is another screen
          id: state.pathParameters['id']!,
          tab: state.uri.queryParameters['tab'],
        ),
      ),
      GoRoute(
        path: '/contracts/:id/milestones/:mid',
        builder: (_, state) =>
            MilestoneScreen(contractId: state.pathParameters['id']!, id: state.pathParameters['mid']!),
      ),
      GoRoute(
        path: '/contracts/:id/briefing',
        builder: (_, state) => BriefingScreen(contractId: state.pathParameters['id']!),
      ),
      GoRoute(
        path: '/disputes/:id',
        builder: (_, state) => DisputeScreen(id: state.pathParameters['id']!),
      ),
      GoRoute(path: '/settings/password', builder: (_, _) => const PasswordScreen()),
      GoRoute(path: '/settings/sessions', builder: (_, _) => const SessionsScreen()),
      GoRoute(path: '/settings/notifications', builder: (_, _) => const PreferencesScreen()),
      if (ref.read(configProvider).isDev) GoRoute(path: '/debug', builder: (_, _) => const DebugScreen()),
    ],
  );
  ref.onDispose(router.dispose);
  return router;
});

/// The tabs at the bottom. Engineers have no deals and contracts.
class HomeFrame extends ConsumerWidget {
  const HomeFrame(this.shell, {super.key});
  final StatefulNavigationShell shell;

  static const _tabs = [
    (Icons.space_dashboard_outlined, 'Dashboard'),
    (Icons.handshake_outlined, 'Deals'),
    (Icons.description_outlined, 'Contracts'),
    (Icons.notifications_outlined, 'Inbox'),
    (Icons.settings_outlined, 'Settings'),
  ];

  static List<int> tabsFor(Me me) => me.isParty ? const [0, 1, 2, 3, 4] : const [0, 3, 4];

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final shown = tabsFor(ref.watch(meProvider));
    final selected = shown.indexOf(shell.currentIndex);
    return Scaffold(
      body: Column(
        children: [
          if (shell.currentIndex == 0) const SafeArea(bottom: false, child: OfflineBanner()),
          Expanded(child: shell),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: selected < 0 ? 0 : selected,
        onDestinationSelected: (i) => shell.goBranch(shown[i], initialLocation: shown[i] == shell.currentIndex),
        destinations: [for (final i in shown) NavigationDestination(icon: Icon(_tabs[i].$1), label: _tabs[i].$2)],
      ),
    );
  }
}
