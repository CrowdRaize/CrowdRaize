import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/format.dart';
import '../../../core/links.dart';
import '../../../core/pickers.dart';
import '../../../core/providers.dart';
import '../../../core/theme/theme.dart';
import '../../../core/uploads.dart';
import '../../../core/widgets/widgets.dart';
import '../../auth/data/auth_repository.dart';
import '../../settings/presentation/account_menu.dart';

extension type const VerificationCase(Json json) {
  String get status => json.str('status');
  String get reason => json.str('reason');
  List<String> get requested => json.strings('requested_documents');
}

typedef Onboarding = ({Json? state, VerificationCase? verification});

final onboardingProvider = FutureProvider.autoDispose<Onboarding>((ref) async {
  final api = userApi(ref);
  final next = ref.watch(sessionProvider.select((session) => session.me?.nextStep));
  if (next == 'verify_email' || next == 'choose_role' || next == 'suspended') return (state: null, verification: null);
  Future<Json?> orNull(String path) async {
    try {
      return asJson(await api.get(path));
    } on ApiException catch (error) {
      if (error.status == 404) return null;
      rethrow;
    }
  }

  final (state, verification) = await (orNull('/onboarding/state'), orNull('/onboarding/verification')).wait;
  return (state: state, verification: verification == null ? null : VerificationCase(verification));
});

const _steps = {
  'basics': 'Basics',
  'background': 'Background',
  'startup_history': 'Startup history',
  'preferences': 'Investment preferences',
  'cv': 'CV',
  'identity': 'Verify identity',
};

/// Everything for a user who can't use the app yet: what is done, what comes next, and the identity documents.
class OnboardingScreen extends ConsumerStatefulWidget {
  const OnboardingScreen({super.key});
  @override
  ConsumerState<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends ConsumerState<OnboardingScreen> with WidgetsBindingObserver {
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    // The decision is made on the server; look for it while the screen is open.
    _timer = Timer.periodic(const Duration(seconds: 30), (_) => unawaited(_reload()));
  }

  @override
  void dispose() {
    _timer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(_reload()); // back from the web
  }

  Future<void> _reload() async {
    try {
      await ref.read(sessionProvider.notifier).reloadMe();
      if (mounted) ref.invalidate(onboardingProvider);
    } on ApiException {
      // The next look tries again.
    }
  }

  @override
  Widget build(BuildContext context) {
    final me = ref.watch(meProvider);
    return Scaffold(
      appBar: AppBar(title: const Text('Your account'), actions: const [AccountMenu()]),
      body: AsyncView(
        ref.watch(onboardingProvider),
        onRetry: () => ref.invalidate(onboardingProvider),
        builder: (data) => PageBody(onRefresh: _reload, children: _content(me.nextStep, data)),
      ),
    );
  }

  List<Widget> _content(String? next, Onboarding data) {
    switch (next) {
      case 'suspended':
        return const [Notice('Contact support to find out more.', title: 'This account is suspended', tone: Tone.bad)];
      case 'verify_email':
        final email = ref.read(meProvider).email;
        return [
          Panel(
            title: 'Confirm your email',
            children: [
              Text('Open the link that we sent to $email.'),
              gap,
              ActionButton(
                'Send the link again',
                secondary: true,
                onPressed: () async {
                  await ref.read(authRepositoryProvider).resendVerification(email);
                  if (mounted) showMessage(context, 'The link is on its way.');
                },
              ),
            ],
          ),
        ];
      case 'choose_role':
        return [_RoleChoice(onDone: _reload)];
    }
    final verification = data.verification;
    final needsDocuments =
        next == 'identity' || verification?.status == 'document_requested' || verification?.status == 'rejected';
    return [
      if (verification != null) _CaseNotice(verification),
      if (data.state case final state?)
        Panel(
          title: 'Your steps',
          children: [
            LinearProgressIndicator(
              value: state.integer('progress_pct') / 100,
              semanticsLabel: 'Steps finished',
              minHeight: 8,
              borderRadius: BorderRadius.circular(4),
            ),
            gap,
            for (final step in state.list('steps'))
              ListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                leading: Icon(
                  step.str('status') == 'pending' ? Icons.radio_button_unchecked : Icons.check_circle,
                  color: step.str('status') == 'pending' ? null : Theme.of(context).colorScheme.primary,
                ),
                title: Text(_steps[step.str('key')] ?? words(step.str('key'))),
                trailing: Text(words(step.str('status'))),
              ),
          ],
        ),
      if (needsDocuments)
        IdentityForm(
          // A new request asks for other documents, so the form starts again.
          key: ValueKey('${verification?.status} ${verification?.requested}'),
          requested: verification?.status == 'document_requested' ? verification!.requested : null,
          onDone: _reload,
        )
      else if (_steps.containsKey(next))
        Panel(
          title: 'Next: ${_steps[next]}',
          children: [
            const Text('This step is on the web. Come back here when you have finished it.'),
            gap,
            ActionButton(
              'Continue on the web',
              icon: Icons.open_in_browser,
              onPressed: () => ref.read(linksProvider).openWeb('/onboarding'),
            ),
          ],
        )
      else if (verification?.status == 'approved')
        ActionButton(
          'Open CrowdRaise',
          onPressed: () async {
            if (ref.read(meProvider).isFounder && !ref.read(meProvider).isActive) {
              await ref.read(apiProvider).post('/onboarding/verification/continue');
            }
            await ref.read(sessionProvider.notifier).reloadMe();
          },
        ),
    ];
  }
}

class _CaseNotice extends StatelessWidget {
  const _CaseNotice(this.verification);
  final VerificationCase verification;
  @override
  Widget build(BuildContext context) {
    final reason = verification.reason;
    return switch (verification.status) {
      'approved' => const Notice('You can use CrowdRaise now.', title: 'Your identity is verified', tone: Tone.good),
      'rejected' => Notice(
        reason.isEmpty ? 'Send new documents to try again.' : reason,
        title: 'Your identity could not be verified',
        tone: Tone.bad,
      ),
      'document_requested' => Notice(
        reason.isEmpty ? 'Send the documents below.' : reason,
        title: 'We need more documents',
        tone: Tone.warning,
      ),
      _ => const Notice(
        'This usually takes up to 2 business days. We notify you as soon as it is decided.',
        title: 'We are checking your documents',
      ),
    };
  }
}

class _RoleChoice extends ConsumerWidget {
  const _RoleChoice({required this.onDone});
  final Future<void> Function() onDone;
  @override
  Widget build(BuildContext context, WidgetRef ref) => Panel(
    title: 'How will you use CrowdRaise?',
    children: [
      const Text('You can\'t change this later.'),
      gap,
      for (final (role, label, text) in const [
        ('founder', 'Founder', 'I am raising money for a startup.'),
        ('investor', 'Investor', 'I want to invest in startups.'),
        ('engineer', 'Engineer', 'I build and sell AI agents.'),
      ])
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: ActionButton(
            '$label: $text',
            secondary: true,
            onPressed: () async {
              final done = await askAction(
                context,
                title: 'Continue as $label?',
                text: 'You can\'t change this later.',
                confirm: 'Continue',
                onConfirm: (_, _) => ref.read(apiProvider).post('/onboarding/role', body: {'role': role}),
              );
              if (done) await onDone();
            },
          ),
        ),
    ],
  );
}

/// The identity documents: all three the first time, or only the requested ones.
class IdentityForm extends ConsumerStatefulWidget {
  const IdentityForm({super.key, this.requested, required this.onDone});
  final List<String>? requested;
  final Future<void> Function() onDone;
  @override
  ConsumerState<IdentityForm> createState() => _IdentityFormState();
}

class _IdentityFormState extends ConsumerState<IdentityForm> {
  static const _labels = {
    'id_front': 'ID, front',
    'id_back': 'ID, back (passport: signature page)',
    'selfie': 'Selfie with your ID in your hand',
  };
  String? _type;
  final _sent = <String, String>{};

  List<String> get _needed => widget.requested ?? _labels.keys.toList();
  bool get _ready => (_type != null || widget.requested != null) && _needed.every(_sent.containsKey);

  Future<void> _add(String kind) async {
    final source = await askSource(context);
    if (source == null) return;
    final files = await ref.read(pickerProvider)(source);
    if (files.isEmpty) return;
    final id = await ref.read(uploadsProvider).send(UploadKind.identity, kind, files.first);
    if (mounted) setState(() => _sent[kind] = id);
  }

  @override
  Widget build(BuildContext context) => Panel(
    title: 'Verify your identity',
    children: [
      const Text('JPG or PNG, up to 8 MB each. We remove the place and time from your photos before they are sent.'),
      gap,
      if (widget.requested == null)
        DropdownMenuFormField<String>(
          label: const Text('Kind of ID'),
          expandedInsets: EdgeInsets.zero,
          dropdownMenuEntries: const [
            DropdownMenuEntry(value: 'drivers_licence', label: "Driver's licence"),
            DropdownMenuEntry(value: 'state_id', label: 'State ID'),
            DropdownMenuEntry(value: 'passport', label: 'Passport'),
          ],
          onSelected: (value) => setState(() => _type = value),
        ),
      for (final kind in _needed) ...[
        gap,
        Text(_labels[kind] ?? words(kind), style: const TextStyle(fontWeight: FontWeight.w600)),
        smallGap,
        if (_sent.containsKey(kind)) const Pill('Received', tone: Tone.good, icon: Icons.check),
        ActionButton(
          _sent.containsKey(kind) ? 'Replace' : 'Add a photo',
          icon: Icons.add_a_photo_outlined,
          secondary: true,
          onPressed: () => _add(kind),
        ),
      ],
      gap,
      ActionButton(
        'Send for verification',
        onPressed: !_ready
            ? null
            : () async {
                await ref
                    .read(apiProvider)
                    .post('/onboarding/verification', body: {'id_document_type': ?_type, ..._sent});
                await widget.onDone();
              },
      ),
    ],
  );
}
