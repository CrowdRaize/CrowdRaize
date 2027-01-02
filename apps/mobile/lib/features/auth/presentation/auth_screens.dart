import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/auth/session.dart';
import '../../../core/links.dart';
import '../../../core/secure_screen.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../application/social_sign_in.dart';
import '../data/auth_repository.dart';

const passwordMin = 12;

/// The frame of every screen before the sign-in.
class AuthFrame extends StatelessWidget {
  const AuthFrame({super.key, required this.title, this.text, required this.children});
  final String title;
  final String? text;
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => SecureScreen(
    child: Scaffold(
      appBar: AppBar(automaticallyImplyLeading: context.canPop()),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: ListView(
              padding: const EdgeInsets.all(20),
              children: [
                Text(
                  'CrowdRaise',
                  style: Theme.of(context).textTheme.titleMedium
                      ?.copyWith(color: Theme.of(context).colorScheme.primary, fontWeight: FontWeight.w800),
                ),
                gap,
                Semantics(
                  header: true,
                  child: Text(
                    title,
                    style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w800),
                  ),
                ),
                if (text != null) ...[smallGap, Text(text!)],
                const SizedBox(height: 24),
                const OfflineBanner(),
                for (final child in children) ...[child, gap],
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

class PasswordField extends StatefulWidget {
  const PasswordField({super.key, required this.controller, required this.label, this.isNew = false, this.error});
  final TextEditingController controller;
  final String label;
  final bool isNew;
  final String? error;
  @override
  State<PasswordField> createState() => _PasswordFieldState();
}

class _PasswordFieldState extends State<PasswordField> {
  bool _hidden = true;
  @override
  Widget build(BuildContext context) => TextFormField(
    controller: widget.controller,
    obscureText: _hidden,
    autocorrect: false,
    enableSuggestions: false,
    autofillHints: [widget.isNew ? AutofillHints.newPassword : AutofillHints.password],
    forceErrorText: widget.error,
    decoration: InputDecoration(
      labelText: widget.label,
      helperText: widget.isNew ? 'At least $passwordMin characters' : null,
      suffixIcon: IconButton(
        tooltip: _hidden ? 'Show password' : 'Hide password',
        icon: Icon(_hidden ? Icons.visibility_outlined : Icons.visibility_off_outlined),
        onPressed: () => setState(() => _hidden = !_hidden),
      ),
    ),
    validator: (value) => (value ?? '').isEmpty
        ? 'Enter your password.'
        : widget.isNew && value!.length < passwordMin
        ? 'Use at least $passwordMin characters.'
        : null,
  );
}

class EmailField extends StatelessWidget {
  const EmailField({super.key, required this.controller, this.error});
  final TextEditingController controller;
  final String? error;
  @override
  Widget build(BuildContext context) => TextFormField(
    controller: controller,
    keyboardType: TextInputType.emailAddress,
    autocorrect: false,
    autofillHints: const [AutofillHints.email],
    forceErrorText: error,
    decoration: const InputDecoration(labelText: 'Email'),
    validator: (value) =>
        RegExp(r'^\S+@\S+\.\S+$').hasMatch((value ?? '').trim()) ? null : 'Enter a valid email address.',
  );
}

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});
  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final _form = GlobalKey<FormState>();
  final _email = TextEditingController(), _password = TextEditingController();
  Object? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    setState(() => _error = null);
    if (!_form.currentState!.validate()) return;
    final answer = await ref.read(authRepositoryProvider).login(_email.text.trim(), _password.text);
    await ref.read(sessionProvider.notifier).begin(answer);
  }

  @override
  Widget build(BuildContext context) {
    final error = _error ?? ref.watch(socialProvider).error;
    return AuthFrame(
      title: 'Sign in',
      children: [
        if (error != null) Notice(errorText(error), tone: Tone.bad),
        Form(
          key: _form,
          child: AutofillGroup(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                EmailField(controller: _email),
                gap,
                PasswordField(controller: _password, label: 'Password'),
                gap,
                ActionButton('Sign in', onPressed: _login, onError: (error) => setState(() => _error = error)),
              ],
            ),
          ),
        ),
        const SocialButtons(),
        TextButton(onPressed: () => context.push('/forgot'), child: const Text('Forgot your password?')),
        TextButton(onPressed: () => context.push('/register'), child: const Text('Create an account')),
      ],
    );
  }
}

/// The providers that this build has a client id for.
class SocialButtons extends ConsumerWidget {
  const SocialButtons({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final social = ref.read(socialProvider.notifier);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 8,
      children: [
        for (final provider in SocialProvider.values)
          if (social.clientId(provider).isNotEmpty)
            ActionButton(
              'Continue with ${provider.label}',
              secondary: true,
              icon: Icons.open_in_browser,
              onPressed: () => social.start(provider),
            ),
      ],
    );
  }
}

class RegisterScreen extends ConsumerStatefulWidget {
  const RegisterScreen({super.key});
  @override
  ConsumerState<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends ConsumerState<RegisterScreen> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController(), _email = TextEditingController(), _password = TextEditingController();
  bool _agreed = false;
  Object? _error;

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  String? _fieldError(String field) => switch (_error) {
    final ApiException error => error.fieldError(field),
    _ => null,
  };

  Future<void> _register() async {
    setState(() => _error = null);
    if (!_form.currentState!.validate()) return;
    if (!_agreed) throw const UserMessage('Agree to the terms and the privacy policy to continue.');
    final email = _email.text.trim();
    await ref
        .read(authRepositoryProvider)
        .register(email: email, password: _password.text, fullName: _name.text.trim());
    if (mounted) context.go('/check-email', extra: email);
  }

  @override
  Widget build(BuildContext context) => AuthFrame(
    title: 'Create an account',
    text: 'You choose whether you are a founder, an investor or an engineer after you have confirmed your email.',
    children: [
      if (_error != null) Notice(errorText(_error!), tone: Tone.bad),
      Form(
        key: _form,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextFormField(
              controller: _name,
              textCapitalization: TextCapitalization.words,
              autofillHints: const [AutofillHints.name],
              forceErrorText: _fieldError('full_name'),
              decoration: const InputDecoration(labelText: 'Full name'),
              validator: (value) => (value ?? '').trim().length < 2 ? 'Enter your full name.' : null,
            ),
            gap,
            EmailField(controller: _email, error: _fieldError('email')),
            gap,
            PasswordField(controller: _password, label: 'Password', isNew: true, error: _fieldError('password')),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: _agreed,
              onChanged: (value) => setState(() => _agreed = value ?? false),
              title: const Text('I agree to the Terms of Service and the Privacy Policy'),
            ),
            ActionButton('Create account', onPressed: _register, onError: (error) => setState(() => _error = error)),
          ],
        ),
      ),
      const SocialButtons(),
      TextButton(onPressed: () => context.go('/login'), child: const Text('I already have an account')),
    ],
  );
}

class CheckEmailScreen extends ConsumerWidget {
  const CheckEmailScreen({super.key, required this.email});
  final String email;
  @override
  Widget build(BuildContext context, WidgetRef ref) => AuthFrame(
    title: 'Check your email',
    text: 'We sent a link to $email. Open it to confirm your address, then sign in here.',
    children: [
      FilledButton(onPressed: () => context.go('/login'), child: const Text('Sign in')),
      ActionButton(
        'Send the link again',
        secondary: true,
        onPressed: () async {
          await ref.read(authRepositoryProvider).resendVerification(email);
          if (context.mounted) showMessage(context, 'We sent a new link if this address needs one.');
        },
      ),
    ],
  );
}

/// Asks for the e-mail only. The new password is set on the web page that the e-mail links to (MOB-A14).
class ForgotScreen extends ConsumerStatefulWidget {
  const ForgotScreen({super.key});
  @override
  ConsumerState<ForgotScreen> createState() => _ForgotScreenState();
}

class _ForgotScreenState extends ConsumerState<ForgotScreen> {
  final _form = GlobalKey<FormState>();
  final _email = TextEditingController();
  bool _sent = false;

  @override
  void dispose() {
    _email.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AuthFrame(
    title: 'Reset your password',
    text: 'We send you a link to a page where you set a new password.',
    children: _sent
        ? [
            const Notice('If there is an account for this address, the email is on its way.', tone: Tone.good),
            FilledButton(onPressed: () => context.go('/login'), child: const Text('Back to sign in')),
          ]
        : [
            Form(
              key: _form,
              child: EmailField(controller: _email),
            ),
            ActionButton(
              'Send the link',
              onPressed: () async {
                if (!_form.currentState!.validate()) return;
                await ref.read(authRepositoryProvider).requestPasswordReset(_email.text.trim());
                if (mounted) setState(() => _sent = true);
              },
            ),
          ],
  );
}

/// A first-time Google or LinkedIn user confirms their name.
class SocialSignupScreen extends ConsumerStatefulWidget {
  const SocialSignupScreen({super.key});
  @override
  ConsumerState<SocialSignupScreen> createState() => _SocialSignupScreenState();
}

class _SocialSignupScreenState extends ConsumerState<SocialSignupScreen> {
  late final _name = TextEditingController(text: ref.read(socialProvider).signup?.fullName);
  Object? _error;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AuthFrame(
    title: 'Finish your account',
    text: 'You are new here. Check your name to create an account for ${ref.watch(socialProvider).signup?.email}.',
    children: [
      if (_error != null) Notice(errorText(_error!), tone: Tone.bad),
      TextField(
        controller: _name,
        textCapitalization: TextCapitalization.words,
        decoration: const InputDecoration(labelText: 'Full name'),
      ),
      ActionButton(
        'Create account',
        onPressed: () async {
          if (_name.text.trim().length < 2) throw const UserMessage('Enter your full name.');
          await ref.read(socialProvider.notifier).complete(_name.text.trim());
        },
        onError: (error) => setState(() => _error = error),
      ),
      TextButton(onPressed: ref.read(socialProvider.notifier).cancel, child: const Text('Cancel')),
    ],
  );
}

/// The start, and the case that the stored session can't be checked because there is no connection.
class StartScreen extends ConsumerWidget {
  const StartScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(sessionProvider);
    return Scaffold(
      body: session.phase == SessionPhase.unreachable
          ? ErrorView(const ApiException.network(), onRetry: ref.read(sessionProvider.notifier).start)
          : const Center(child: CircularProgressIndicator(semanticsLabel: 'Starting')),
    );
  }
}

/// The app is too old (`update: forced`). Nothing else can be reached.
class UpdateRequiredScreen extends ConsumerWidget {
  const UpdateRequiredScreen({super.key, required this.storeUrl});
  final String storeUrl;
  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    body: EmptyView(
      'This version of CrowdRaise is too old to use safely. Update the app to continue.',
      icon: Icons.system_update_outlined,
      action: storeUrl.isEmpty
          ? null
          : FilledButton(
              onPressed: () => ref.read(linksProvider).openStore(storeUrl),
              child: const Text('Update the app'),
            ),
    ),
  );
}
