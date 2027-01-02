import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import '../../../core/auth/session.dart';
import '../../../core/config/mobile_config.dart';
import '../../../core/links.dart';
import '../../../core/providers.dart';
import '../data/auth_repository.dart';

enum SocialProvider {
  google('Google', 'https://accounts.google.com/o/oauth2/v2/auth'),
  linkedin('LinkedIn', 'https://www.linkedin.com/oauth/v2/authorization');

  const SocialProvider(this.label, this.authorizeUrl);
  final String label;
  final String authorizeUrl;
}

/// The way back from the provider: an `https` address of the web app that the phone opens in this app (MOB-A11).
const callbackPath = '/auth/mobile-callback';

class SocialState {
  const SocialState({this.signup, this.error});

  /// Set when the person has no account yet.
  final SocialSignup? signup;
  final Object? error;
}

final socialProvider = NotifierProvider<SocialSignIn, SocialState>(SocialSignIn.new);

typedef _Flow = ({SocialProvider provider, String state, String verifier, String nonce, String redirect, DateTime at});

/// Sign-in with PKCE in the system browser. The secrets of a flow stay in memory and work once, for ten minutes.
class SocialSignIn extends Notifier<SocialState> {
  static const _lifetime = Duration(minutes: 10);
  final _random = Random.secure();
  _Flow? _flow;

  @override
  SocialState build() => const SocialState();

  String clientId(SocialProvider provider) {
    final config = ref.read(configProvider);
    return provider == SocialProvider.google ? config.googleClientId : config.linkedinClientId;
  }

  String _secret(int bytes) =>
      base64UrlEncode([for (var i = 0; i < bytes; i++) _random.nextInt(256)]).replaceAll('=', '');

  Future<void> start(SocialProvider provider) async {
    state = const SocialState();
    final web = (await ref.read(mobileConfigProvider.future)).webUrl;
    final flow = (
      provider: provider,
      state: _secret(24),
      verifier: _secret(48),
      nonce: _secret(16),
      redirect: '$web$callbackPath',
      at: DateTime.now(),
    );
    final challenge = base64UrlEncode(sha256.convert(ascii.encode(flow.verifier)).bytes).replaceAll('=', '');
    _flow = flow;
    final page = Uri.parse(provider.authorizeUrl).replace(
      queryParameters: {
        'response_type': 'code',
        'client_id': clientId(provider),
        'redirect_uri': flow.redirect,
        'scope': 'openid email profile',
        'state': flow.state,
        'nonce': flow.nonce,
        'code_challenge': challenge,
        'code_challenge_method': 'S256',
      },
    );
    if (!await ref.read(urlOpenerProvider)(page, inApp: false)) {
      _flow = null;
      throw const UserMessage('No browser could open the sign-in page.');
    }
  }

  /// The provider sent the user back to [callbackPath].
  Future<void> finish(Uri callback) async {
    final flow = _flow;
    _flow = null; // a flow works once
    final query = callback.queryParameters;
    if (flow == null || query['state'] != flow.state || DateTime.now().difference(flow.at) > _lifetime) {
      state = const SocialState(error: UserMessage('This sign-in is no longer valid. Start again.'));
      return;
    }
    final code = query['code'];
    if (code == null) {
      state = const SocialState(); // cancelled on the provider's page
      return;
    }
    try {
      final answer = await ref
          .read(authRepositoryProvider)
          .social(
            flow.provider.name,
            code: code,
            verifier: flow.verifier,
            redirectUri: flow.redirect,
            nonce: flow.nonce,
          );
      if (answer.boolean('needs_role')) {
        state = SocialState(signup: SocialSignup(answer));
      } else {
        await ref.read(sessionProvider.notifier).begin(answer);
      }
    } on Exception catch (error) {
      state = SocialState(error: error);
    }
  }

  Future<void> complete(String fullName) async {
    final answer = await ref.read(authRepositoryProvider).completeSocial(state.signup!, fullName);
    state = const SocialState();
    await ref.read(sessionProvider.notifier).begin(answer);
  }

  void cancel() => state = const SocialState();
}
