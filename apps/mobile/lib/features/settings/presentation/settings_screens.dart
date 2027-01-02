import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/links.dart';
import '../../../core/providers.dart';
import '../../../core/secure_screen.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../../auth/data/auth_repository.dart';
import '../../auth/presentation/auth_screens.dart';
import '../../push/application/push_controller.dart';
import '../application/settings_providers.dart';

class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final me = ref.watch(meProvider);
    final session = ref.read(sessionProvider.notifier);
    final push = ref.watch(pushProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Settings')),
      body: PageBody(
        children: [
          Panel(
            title: me.fullName,
            trailing: Pill(words(me.role)),
            children: [
              Text(me.email),
              if (me.isParty) ...[
                gap,
                ActionButton(
                  'Edit profile on the web',
                  secondary: true,
                  icon: Icons.open_in_browser,
                  onPressed: () => ref.read(linksProvider).openWeb('/profile'),
                ),
              ],
            ],
          ),
          if (me.isInvestor && me.isActive) const AccreditationPanel(),
          Panel(
            title: 'Appearance',
            children: [
              SegmentedButton<ThemeMode>(
                segments: const [
                  ButtonSegment(value: ThemeMode.system, label: Text('System')),
                  ButtonSegment(value: ThemeMode.light, label: Text('Light')),
                  ButtonSegment(value: ThemeMode.dark, label: Text('Dark')),
                ],
                showSelectedIcon: false,
                selected: {ref.watch(themeModeProvider)},
                onSelectionChanged: (modes) => ref.read(themeModeProvider.notifier).set(modes.first),
              ),
            ],
          ),
          Panel(
            title: 'Notifications',
            children: [
              switch (push) {
                PushStatus.on => const Text('Push notifications are on.'),
                PushStatus.off => const Text(
                  "Push notifications are off. Turn them on in your phone's settings, under Apps, CrowdRaise.",
                ),
                PushStatus.notAsked => ActionButton(
                  'Turn on push notifications',
                  secondary: true,
                  onPressed: () => ref.read(pushProvider.notifier).ask(accepted: true),
                ),
                PushStatus.unavailable => const Text('Push is not available in this build of the app.'),
              },
              gap,
              OutlinedButton(
                onPressed: () => context.push('/settings/notifications'),
                child: const Text('Choose what you get'),
              ),
            ],
          ),
          Panel(
            title: 'Security',
            children: [
              if (me.hasPassword) ...[
                OutlinedButton(
                  onPressed: () => context.push('/settings/password'),
                  child: const Text('Change password'),
                ),
                gap,
              ],
              OutlinedButton(
                onPressed: () => context.push('/settings/sessions'),
                child: const Text('Where you are signed in'),
              ),
            ],
          ),
          // Signing out must work without a network, so this is not an ActionButton.
          FilledButton(onPressed: () => unawaited(session.signOut()), child: const Text('Sign out')),
          ActionButton(
            'Sign out everywhere',
            secondary: true,
            onPressed: () => askAction(
              context,
              title: 'Sign out everywhere?',
              text: 'This ends your session on every phone and browser, also on this one.',
              confirm: 'Sign out everywhere',
              onConfirm: (_, _) => session.signOut(everywhere: true),
            ),
          ),
          Center(child: Muted('CrowdRaise ${ref.watch(appVersionProvider)}')),
          if (ref.watch(configProvider).isDev)
            TextButton(onPressed: () => context.push('/debug'), child: const Text('Debug page')),
        ],
      ),
    );
  }
}

class AccreditationPanel extends ConsumerWidget {
  const AccreditationPanel({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(accreditationProvider).value;
    if (state == null) return const SizedBox.shrink();
    final until = state.expiresAt;
    return Panel(
      title: 'Accredited investor',
      trailing: Pill(
        state.status == 'none' ? 'Not verified' : words(state.status),
        tone: state.needsAttention ? Tone.warning : Tone.good,
      ),
      children: [
        Text(switch (state.status) {
          'verified' => 'Valid until ${day(until)}.',
          'pending' => 'We are waiting for the result of your verification.',
          _ => 'You need this before you can sign or pay for an investment.',
        }),
        if (state.needsAttention && state.status != 'pending') ...[
          gap,
          ActionButton(
            state.status == 'verified' ? 'Renew on the web' : 'Verify on the web',
            icon: Icons.open_in_browser,
            onPressed: () => ref.read(linksProvider).openWeb('/profile'),
          ),
        ],
      ],
    );
  }
}

class PasswordScreen extends ConsumerStatefulWidget {
  const PasswordScreen({super.key});
  @override
  ConsumerState<PasswordScreen> createState() => _PasswordScreenState();
}

class _PasswordScreenState extends ConsumerState<PasswordScreen> {
  final _form = GlobalKey<FormState>();
  final _current = TextEditingController(), _next = TextEditingController();
  Object? _error;

  @override
  void dispose() {
    _current.dispose();
    _next.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final error = _error;
    final fieldError = error is ApiException ? error.fieldError('new_password') : null;
    return SecureScreen(
      child: Scaffold(
        appBar: AppBar(title: const Text('Change password')),
        body: PageBody(
          children: [
            if (error != null && fieldError == null) Notice(errorText(error), tone: Tone.bad),
            Form(
              key: _form,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  PasswordField(controller: _current, label: 'Current password'),
                  gap,
                  PasswordField(controller: _next, label: 'New password', isNew: true, error: fieldError),
                ],
              ),
            ),
            const Text('Your other phones and browsers are signed out.'),
            ActionButton(
              'Change password',
              onPressed: () async {
                setState(() => _error = null);
                if (!_form.currentState!.validate()) return;
                await ref.read(authRepositoryProvider).changePassword(_current.text, _next.text);
                if (!context.mounted) return;
                showMessage(context, 'Your password is changed.');
                context.pop();
              },
              onError: (error) => setState(() => _error = error),
            ),
          ],
        ),
      ),
    );
  }
}

class SessionsScreen extends ConsumerWidget {
  const SessionsScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Where you are signed in')),
    body: AsyncView(
      ref.watch(sessionsProvider),
      onRetry: () => ref.invalidate(sessionsProvider),
      builder: (rows) => PageBody(
        onRefresh: () => ref.refresh(sessionsProvider.future),
        children: [
          for (final row in rows)
            Panel(
              children: [
                Text(row.str('user_agent').isEmpty ? 'Unknown device' : row.str('user_agent')),
                Muted('Last used ${moment(row.date('last_used_at') ?? row.date('created_at'))}'),
                smallGap,
                if (row.boolean('current'))
                  const Align(
                    alignment: Alignment.centerLeft,
                    child: Pill('This phone', tone: Tone.good),
                  )
                else
                  ActionButton(
                    'Sign out there',
                    secondary: true,
                    onPressed: () async {
                      await ref.read(authRepositoryProvider).endSession(row.str('id'));
                      ref.invalidate(sessionsProvider);
                    },
                  ),
              ],
            ),
        ],
      ),
    ),
  );
}

class PreferencesScreen extends ConsumerWidget {
  const PreferencesScreen({super.key});
  static const _channels = {'in_app': 'In the app', 'email': 'Email', 'push': 'Push'};

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final online = ref.watch(onlineProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Notification settings')),
      body: AsyncView(
        ref.watch(preferencesProvider),
        onRetry: () => ref.invalidate(preferencesProvider),
        builder: (rows) {
          final groups = <String, List<Preference>>{};
          for (final row in rows) {
            groups.putIfAbsent(row.category, () => []).add(row);
          }
          return PageBody(
            children: [
              const Text('Notices about your money, contracts and security are always on.'),
              for (final group in groups.entries)
                Panel(
                  title: group.key,
                  children: [
                    for (final row in group.value) ...[
                      Text(row.title, style: const TextStyle(fontWeight: FontWeight.w600)),
                      for (final channel in _channels.entries)
                        if (row.supports(channel.key))
                          SwitchListTile(
                            dense: true,
                            contentPadding: EdgeInsets.zero,
                            title: Text(channel.value),
                            value: row.mandatory || row.isOn(channel.key),
                            onChanged: row.mandatory || !online
                                ? null
                                : (on) async {
                                    try {
                                      await ref.read(preferencesProvider.notifier).set(row, channel.key, on);
                                    } on Exception catch (error) {
                                      if (context.mounted) showMessage(context, errorText(error));
                                    }
                                  },
                          ),
                      const Divider(),
                    ],
                  ],
                ),
            ],
          );
        },
      ),
    );
  }
}
