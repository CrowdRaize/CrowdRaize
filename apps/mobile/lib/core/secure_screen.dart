import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// Keeps screenshots and the list of recent apps from showing what is typed here (Android; see `MainActivity.kt`).
class SecureScreen extends StatefulWidget {
  const SecureScreen({super.key, required this.child});
  final Widget child;
  @override
  State<SecureScreen> createState() => _SecureScreenState();
}

class _SecureScreenState extends State<SecureScreen> {
  static const _channel = MethodChannel('crowdraise/secure_screen');
  static int _open = 0;

  void _set(bool on) => unawaited(_channel.invokeMethod<void>('set', on).catchError((_) {}));

  @override
  void initState() {
    super.initState();
    if (_open++ == 0) _set(true);
  }

  @override
  void dispose() {
    if (--_open == 0) _set(false);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}
