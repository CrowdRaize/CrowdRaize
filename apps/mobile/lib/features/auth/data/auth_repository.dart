import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_client.dart';
import '../../../core/api/json.dart';
import '../../../core/providers.dart';

final authRepositoryProvider = Provider<AuthRepository>((ref) => AuthRepository(ref.watch(apiProvider)));

/// A first-time Google or LinkedIn user: the account is created when they confirm their name.
extension type const SocialSignup(Json json) {
  String get token => json.str('signup_token');
  String get email => json.str('email');
  String get fullName => json.str('full_name');
}

class AuthRepository {
  AuthRepository(this._api);
  final ApiClient _api;

  Future<Json> login(String email, String password) async =>
      asJson(await _api.post('/auth/login', body: {'email': email, 'password': password}, auth: false));

  /// The role is chosen after the e-mail address is confirmed.
  Future<void> register({required String email, required String password, required String fullName}) =>
      _api.post('/auth/register', body: {'email': email, 'password': password, 'full_name': fullName}, auth: false);

  Future<void> resendVerification(String email) =>
      _api.post('/auth/verify-email/resend', body: {'email': email}, auth: false);

  Future<void> requestPasswordReset(String email) =>
      _api.post('/auth/password/reset', body: {'email': email}, auth: false);

  Future<void> changePassword(String current, String next) =>
      _api.post('/auth/password/change', body: {'current_password': current, 'new_password': next});

  Future<Json> social(
    String provider, {
    required String code,
    required String verifier,
    required String redirectUri,
    required String nonce,
  }) async => asJson(
    await _api.post(
      '/auth/social/$provider',
      body: {'code': code, 'code_verifier': verifier, 'redirect_uri': redirectUri, 'nonce': nonce},
      auth: false,
    ),
  );

  Future<Json> completeSocial(SocialSignup signup, String fullName) async => asJson(
    await _api.post(
      '/auth/social/complete-role',
      body: {'signup_token': signup.token, 'full_name': fullName},
      auth: false,
    ),
  );

  Future<List<Json>> sessions() async => asPage(await _api.get('/auth/sessions')).rows;
  Future<void> endSession(String id) => _api.delete('/auth/sessions/$id');
}
