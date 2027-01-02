import 'dart:async';

import 'package:app_links/app_links.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/auth/session.dart';
import '../core/config/mobile_config.dart';
import '../core/links.dart';
import '../core/providers.dart';
import '../core/theme/theme.dart';
import '../core/widgets/widgets.dart';
import '../features/auth/application/social_sign_in.dart';
import '../features/auth/presentation/auth_screens.dart';
import '../features/dashboard/application/dashboard.dart';
import '../features/push/application/deep_link.dart';
import '../features/push/application/push_controller.dart';
import '../features/push/data/push_gateway.dart';
import '../features/settings/application/settings_providers.dart';
import 'router.dart';

/// Links that the phone opens in this app, the first one included. Replaced in tests.
final incomingLinksProvider = Provider<Stream<Uri>>((_) => AppLinks().uriLinkStream);

class CrowdRaiseApp extends ConsumerStatefulWidget {
  const CrowdRaiseApp({super.key});
  @override
  ConsumerState<CrowdRaiseApp> createState() => _CrowdRaiseAppState();
}

class _CrowdRaiseAppState extends ConsumerState<CrowdRaiseApp> {
  final _messenger = GlobalKey<ScaffoldMessengerState>();
  final _subscriptions = <StreamSubscription<Object?>>[];
  late final AppLifecycleListener _lifecycle;

  @override
  void initState() {
    super.initState();
    _lifecycle = AppLifecycleListener(onResume: _resumed);
    ref.read(linkInboxProvider).onOpen = (route) => openRoute(ref.read(routerProvider), route);
    // A frame later, because the first screens must be listening before the session changes.
    WidgetsBinding.instance.addPostFrameCallback((_) => unawaited(_start()));
  }

  @override
  void dispose() {
    for (final subscription in _subscriptions) {
      unawaited(subscription.cancel());
    }
    _lifecycle.dispose();
    super.dispose();
  }

  Future<void> _start() async {
    final push = ref.read(pushProvider.notifier); // listens to the session before it starts
    try {
      await ref.read(mobileConfigProvider.future).timeout(const Duration(seconds: 10));
    } on Object {
      // Without an answer the app starts anyway; the links stay closed until there is one.
    }
    if (!mounted) return;
    await ref.read(sessionProvider.notifier).start();
    if (!mounted) return;
    _subscriptions.add(ref.read(incomingLinksProvider).listen(_link, onError: (_) {}));
    await push.start();
    if (!mounted || ref.read(pushProvider) == PushStatus.unavailable) return;
    final gateway = ref.read(pushGatewayProvider);
    final inbox = ref.read(linkInboxProvider);
    _subscriptions
      ..add(gateway.opened.listen(inbox.openPush))
      ..add(gateway.foreground.listen(_banner));
    final first = await gateway.initial();
    if (first != null && mounted) inbox.openPush(first);
  }

  void _link(Uri uri) {
    if (uri.scheme == 'https' && uri.path == callbackPath) {
      unawaited(ref.read(socialProvider.notifier).finish(uri));
    } else {
      ref.read(linkInboxProvider).open('$uri');
    }
  }

  void _resumed() {
    if (ref.read(mobileConfigProvider).hasError) ref.invalidate(mobileConfigProvider);
    final me = ref.read(sessionProvider).me;
    if (me == null) return;
    ref.read(realtimeProvider).wake();
    if (me.isActive && me.isParty) unawaited(ref.read(dashboardProvider(me.id).notifier).refresh());
    if (ref.read(pushProvider) != PushStatus.unavailable) {
      unawaited(ref.read(pushProvider.notifier).refreshStatus()); // it can be changed in the phone's settings
    }
  }

  /// A push while the app is open. Not for the screen that already shows it.
  void _banner(PushMessage message) {
    final inbox = ref.read(linkInboxProvider);
    final open = ref.read(routerProvider).state.uri.path;
    if (open.startsWith('/deals/') && Uri.parse(inbox.routeOf(message.link)).path == open) return;
    final text = [message.title, message.body].where((part) => part.isNotEmpty).join('\n');
    if (text.isEmpty) return;
    _messenger.currentState
      ?..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          content: Text(text, maxLines: 4, overflow: TextOverflow.ellipsis),
          duration: const Duration(seconds: 6),
          persist: false,
          action: SnackBarAction(label: 'Open', onPressed: () => inbox.openPush(message)),
        ),
      );
  }

  @override
  Widget build(BuildContext context) {
    ref
      ..listen(sessionProvider, (before, now) {
        final activated = now.me != null && (before?.me?.id != now.me!.id || before?.me?.isActive != now.me!.isActive);
        if (activated) ref.read(linkInboxProvider).signedIn();
      })
      ..listen(onlineProvider, (_, online) {
        if (online) ref.read(realtimeProvider).wake();
      });
    return MaterialApp.router(
      title: 'CrowdRaise',
      debugShowCheckedModeBanner: false,
      scaffoldMessengerKey: _messenger,
      theme: appTheme(Brightness.light),
      darkTheme: appTheme(Brightness.dark),
      themeMode: ref.watch(themeModeProvider),
      routerConfig: ref.watch(routerProvider),
      builder: (_, child) => UpdateGate(child: child!),
    );
  }
}

/// `forced`: the app stops here. `soft`: a banner that stays closed for that version once it was closed.
class UpdateGate extends ConsumerStatefulWidget {
  const UpdateGate({super.key, required this.child});
  final Widget child;
  static const closedKey = 'update_closed';
  @override
  ConsumerState<UpdateGate> createState() => _UpdateGateState();
}

class _UpdateGateState extends ConsumerState<UpdateGate> {
  @override
  Widget build(BuildContext context) {
    final config = ref.watch(mobileConfigProvider).value;
    if (config?.update == 'forced') return UpdateRequiredScreen(storeUrl: config!.storeUrl);
    final closed = ref.read(prefsProvider).getString(UpdateGate.closedKey);
    final show = config?.update == 'soft' && closed != config!.latestVersion;
    return Column(
      children: [
        if (show)
          Material(
            child: SafeArea(
              bottom: false,
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Notice(
                  'Version ${config.latestVersion} of CrowdRaise is ready.',
                  action: Wrap(
                    spacing: 8,
                    children: [
                      if (config.storeUrl.isNotEmpty)
                        TextButton(
                          onPressed: () => unawaited(ref.read(linksProvider).openStore(config.storeUrl)),
                          child: const Text('Update'),
                        ),
                      TextButton(
                        onPressed: () => setState(
                          () =>
                              unawaited(ref.read(prefsProvider).setString(UpdateGate.closedKey, config.latestVersion)),
                        ),
                        child: const Text('Later'),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        Expanded(
          child: MediaQuery.removePadding(context: context, removeTop: show, child: widget.child),
        ),
      ],
    );
  }
}
