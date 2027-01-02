import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/config/mobile_config.dart';

/// Replaced in tests.
final shareProvider = Provider<Future<void> Function(String url, String name)>(
  (ref) => (url, name) async {
    final uri = Uri.tryParse(url);
    final config = await ref.read(mobileConfigProvider.future);
    if (uri == null || !config.allows(uri)) throw const UserMessage('This document comes from an unknown address.');
    final folder = await (await getTemporaryDirectory()).createTemp('share');
    try {
      final file = File('${folder.path}/$name');
      try {
        await Dio().download(url, file.path);
      } on DioException {
        throw const UserMessage('The document could not be loaded. Try again.');
      }
      await SharePlus.instance.share(ShareParams(files: [XFile(file.path, mimeType: 'application/pdf')]));
    } finally {
      await folder.delete(recursive: true); // nothing stays on the phone
    }
  },
);
