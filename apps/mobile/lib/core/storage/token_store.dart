import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// The refresh token, in the Keychain or Keystore. The access token is never stored.
class TokenStore {
  TokenStore([this._storage = const FlutterSecureStorage()]);
  final FlutterSecureStorage _storage;
  static const _key = 'refresh_token';

  Future<String?> read() async {
    try {
      return await _storage.read(key: _key);
    } on Exception {
      // The key can be lost, for example after restoring a phone. The user then signs in again.
      await clear();
      return null;
    }
  }

  Future<void> write(String token) => _storage.write(key: _key, value: token);
  Future<void> clear() => _storage.deleteAll();
}
