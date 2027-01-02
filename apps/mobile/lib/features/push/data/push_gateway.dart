// The server sends to FCM tokens (`message.token`). The newer registration by installation id needs another field there
// and switches the token calls off, so both sides have to move together.
// ignore_for_file: deprecated_member_use
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';

/// A push as the server sends it (`notifications/services.py`).
class PushMessage {
  const PushMessage({this.title = '', this.body = '', this.data = const {}});
  final String title;
  final String body;
  final Map<String, Object?> data;
  String get link => '${data['link'] ?? ''}';
  String? get notificationId => data['notification_id'] as String?;
}

/// What the app needs from Firebase. Tests use their own.
abstract class PushGateway {
  /// False when this build has no Firebase files.
  Future<bool> start();

  /// Null when the user hasn't been asked yet.
  Future<bool?> allowed();
  Future<bool> ask();
  Future<String?> token();
  Future<void> forget();
  Stream<String> get newTokens;
  Stream<PushMessage> get foreground;
  Stream<PushMessage> get opened;

  /// The push that started the app.
  Future<PushMessage?> initial();
}

class FirebaseGateway implements PushGateway {
  FirebaseMessaging get _messaging => FirebaseMessaging.instance;

  @override
  Future<bool> start() async {
    try {
      await Firebase.initializeApp();
    } on Object {
      return false; // no google-services.json or GoogleService-Info.plist in this build
    }
    return true;
  }

  @override
  Future<bool?> allowed() async => _read(await _messaging.getNotificationSettings());
  @override
  Future<bool> ask() async => _read(await _messaging.requestPermission()) ?? false;

  bool? _read(NotificationSettings settings) => switch (settings.authorizationStatus) {
    AuthorizationStatus.authorized || AuthorizationStatus.provisional => true,
    AuthorizationStatus.notDetermined => null,
    _ => false,
  };

  @override
  Future<String?> token() => _messaging.getToken();
  @override
  Future<void> forget() => _messaging.deleteToken();
  @override
  Stream<String> get newTokens => _messaging.onTokenRefresh;
  @override
  Stream<PushMessage> get foreground => FirebaseMessaging.onMessage.map(_message);
  @override
  Stream<PushMessage> get opened => FirebaseMessaging.onMessageOpenedApp.map(_message);
  @override
  Future<PushMessage?> initial() async {
    final message = await _messaging.getInitialMessage();
    return message == null ? null : _message(message);
  }

  PushMessage _message(RemoteMessage message) =>
      PushMessage(title: message.notification?.title ?? '', body: message.notification?.body ?? '', data: message.data);
}
