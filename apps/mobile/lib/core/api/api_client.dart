import 'dart:async';

import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';

import '../config/app_config.dart';
import '../storage/token_store.dart';
import 'api_exception.dart';
import 'json.dart';

/// 401 codes where one refresh and one repeat make sense.
const _refreshable = {'token_expired', 'unauthenticated', 'token_revoked'};

/// The only way to the API: adds the headers, renews the session and turns every failure into an [ApiException].
class ApiClient {
  ApiClient({
    required this.config,
    required this.tokens,
    this.appVersion = '0.0.0',
    this.language = 'en-US',
    Dio? dio,
    this.retryDelay = const Duration(milliseconds: 400),
  }) : _dio = dio ?? Dio() {
    _dio.options = BaseOptions(
      baseUrl: '${config.apiBaseUrl}/api/v1',
      connectTimeout: const Duration(seconds: 10),
      receiveTimeout: const Duration(seconds: 30),
      validateStatus: (_) => true,
    );
  }

  final AppConfig config;
  final TokenStore tokens;
  final String appVersion;
  final String language;
  final Duration retryDelay;
  final Dio _dio;

  /// Only in memory.
  String? accessToken;

  /// Called when the server ends the session.
  void Function()? onSessionLost;

  /// Called with the user of every new session, so the app follows role and status changes.
  void Function(Json user)? onUser;

  Future<String?>? _refreshing;
  int _session = 0; // changes with every sign-in and sign-out, so a late refresh cannot bring an old session back

  Future<Object?> get(String path, {Map<String, Object?>? query, bool auth = true}) =>
      _send('GET', path, query: query, auth: auth);
  Future<Object?> post(String path, {Object? body, bool auth = true}) => _send('POST', path, body: body, auth: auth);
  Future<Object?> put(String path, {Object? body}) => _send('PUT', path, body: body);
  Future<Object?> patch(String path, {Object? body}) => _send('PATCH', path, body: body);
  Future<Object?> delete(String path, {Map<String, Object?>? query}) => _send('DELETE', path, query: query);

  /// For money and decisions. Use one [ActionKey] per user action, so a repeat cannot act twice.
  Future<Object?> idempotentPost(String path, {Object? body, required ActionKey key}) async {
    try {
      final answer = await _send('POST', path, body: body, idempotencyKey: key.value);
      key.renew();
      return answer;
    } on ApiException catch (error) {
      // No answer, or a server failure: the action may have happened, so a repeat must carry the same key.
      if (!error.isNetwork && error.status < 500) key.renew();
      rethrow;
    }
  }

  Future<void> startSession(Json answer) async {
    _session++;
    await tokens.write(answer.str('refresh_token'));
    accessToken = answer.str('access_token');
  }

  Future<void> endSession() async {
    _session++;
    accessToken = null;
    await tokens.clear();
  }

  /// A new access token, or null when the server has ended the session. All callers share one refresh, because the
  /// refresh token changes with every use. Throws when the server can't be reached.
  Future<String?> refresh() => _refreshing ??= _refresh().whenComplete(() => _refreshing = null);

  Future<String?> _refresh() async {
    final session = _session;
    final token = await tokens.read();
    if (token == null) return null;
    final Object? answer;
    try {
      answer = await _send('POST', '/auth/token/refresh', body: {'refresh_token': token}, auth: false);
    } on ApiException catch (error) {
      if (error.status != 401 && error.status != 400 && error.status != 403) rethrow;
      if (session == _session) {
        await endSession();
        onSessionLost?.call();
      }
      return null;
    }
    if (session != _session) return null; // signed out meanwhile
    final body = asJson(answer);
    await tokens.write(body.str('refresh_token')); // first: the old one no longer works
    if (session != _session) {
      await tokens.clear();
      return null;
    }
    onUser?.call(body.obj('user'));
    return accessToken = body.str('access_token');
  }

  Future<Object?> _send(
    String method,
    String path, {
    Map<String, Object?>? query,
    Object? body,
    bool auth = true,
    String? idempotencyKey,
  }) async {
    if (auth && accessToken == null) {
      // After a start without a connection there is a session, but no access token yet.
      await refresh();
    }
    var token = auth ? accessToken : null;
    for (var refreshed = false; ; refreshed = true) {
      final response = await _once(method, path, query, body, token, idempotencyKey);
      final status = response.statusCode ?? 0;
      if (status >= 200 && status < 300) return response.data;
      final error = _error(response);
      if (status == 401 && token != null && !refreshed && _refreshable.contains(error.code)) {
        // Another call may have renewed the session while this one was on its way.
        token = accessToken != token && accessToken != null ? accessToken : await refresh();
        if (token != null) continue;
      }
      throw error;
    }
  }

  Future<Response<Object?>> _once(
    String method,
    String path,
    Map<String, Object?>? query,
    Object? body,
    String? token,
    String? idempotencyKey,
  ) async {
    for (var attempt = 0; ; attempt++) {
      try {
        return await _dio.request<Object?>(
          path,
          data: body,
          queryParameters: {...?query}..removeWhere((_, value) => value == null),
          options: Options(
            method: method,
            headers: {
              'Accept': 'application/json',
              'Accept-Language': language,
              'X-Client': 'mobile',
              'X-App-Version': appVersion,
              'X-Request-ID': const Uuid().v4(),
              if (token != null) 'Authorization': 'Bearer $token',
              'Idempotency-Key': ?idempotencyKey,
            },
          ),
        );
      } on DioException {
        // `validateStatus` accepts every answer, so this means that none came. Only reading is safe to repeat.
        if (method != 'GET' || attempt == 2) throw const ApiException.network();
        await Future<void>.delayed(retryDelay * (attempt + 1));
      }
    }
  }

  ApiException _error(Response<Object?> response) {
    final status = response.statusCode ?? 0;
    final data = response.data;
    final header = int.tryParse(response.headers.value('retry-after') ?? '');
    final requestId = response.headers.value('x-request-id');
    if (data is Map<String, dynamic> && data['error'] is Map<String, dynamic>) {
      final error = asJson(data['error']);
      final details = error['details'] is Map<String, dynamic> ? error.obj('details') : <String, Object?>{};
      final wait = details['retry_after'] ?? details['retry_after_s'];
      return ApiException(
        status: status,
        code: error.str('code'),
        message: error.str('message'),
        details: details,
        requestId: error.strOrNull('request_id') ?? requestId,
        retryAfter: header ?? (wait is num ? wait.ceil() : null),
      );
    }
    return ApiException(
      status: status,
      code: status >= 500 ? 'internal_error' : 'unexpected_response',
      message: 'Something went wrong on our side. Try again.',
      requestId: requestId,
      retryAfter: header,
    );
  }
}

/// The `Idempotency-Key` of one user action, made when its dialog opens. It stays the same until the server has
/// answered.
class ActionKey {
  String _value = const Uuid().v4();
  String get value => _value;
  void renew() => _value = const Uuid().v4();
}
