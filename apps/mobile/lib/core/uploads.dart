import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image/image.dart' as img;

import 'api/api_client.dart';
import 'api/api_exception.dart';
import 'api/json.dart';
import 'providers.dart';

/// A file the user chose, in memory. Nothing is copied to the phone's storage.
class UploadFile {
  const UploadFile(this.name, this.bytes);
  final String name;
  final Uint8List bytes;
}

/// Matches `files/policy.py`. The server checks the real content again; this is the early, friendly check.
enum UploadKind {
  identity(path: '/onboarding/documents', maxMb: 8, types: _images),
  evidence(path: '/files/presign', maxMb: 10, types: {..._images, ..._documents});

  const UploadKind({required this.path, required this.maxMb, required this.types});
  final String path;
  final int maxMb;
  final Map<String, String> types;

  static const _images = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png'};
  static const _documents = {
    'pdf': 'application/pdf',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'csv': 'text/csv',
  };

  String? mimeOf(String name) => types[name.split('.').last.toLowerCase()];
}

final uploadsProvider = Provider<Uploads>((ref) => Uploads(ref.watch(apiProvider)));

class Uploads {
  Uploads(this._api, {Dio? storage, this.pause = const Duration(milliseconds: 1500), this.strip = _inBackground})
    : _storage = storage ?? Dio();
  final ApiClient _api;

  /// Removes the metadata of a picture.
  final Future<Uint8List?> Function(Uint8List bytes) strip;
  static Future<Uint8List?> _inBackground(Uint8List bytes) => compute(withoutMetadata, bytes);

  /// Storage is another host. It gets the signed fields only, never our token.
  final Dio _storage;
  final Duration pause;

  /// Uploads one file and waits for its security check. Returns the document id.
  Future<String> send(UploadKind kind, String documentKind, UploadFile file) async {
    final mime = kind.mimeOf(file.name);
    if (mime == null) {
      throw UserMessage('Use one of these file types: ${kind.types.keys.join(', ').toUpperCase()}.');
    }
    if (file.bytes.isEmpty) throw const UserMessage('This file is empty.');
    final bytes = mime.startsWith('image/') ? await strip(file.bytes) : file.bytes;
    if (bytes == null) throw const UserMessage('This picture could not be read. Choose another one.');
    if (bytes.length > kind.maxMb * 1024 * 1024) throw UserMessage('This file is larger than ${kind.maxMb} MB.');

    final signed = asJson(
      await _api.post(
        kind.path,
        body: {'kind': documentKind, 'filename': file.name, 'size': bytes.length, 'mime': mime},
      ),
    );
    final id = signed.str('document_id');
    final form = FormData.fromMap({
      ...signed.obj('fields'),
      'file': MultipartFile.fromBytes(bytes, filename: file.name),
    });
    try {
      await _storage.post<Object?>(signed.str('upload_url'), data: form);
    } on DioException catch (error) {
      if (error.response == null) {
        throw const ApiException.network('The upload stopped. Check your internet and try again.');
      }
      throw const UserMessage('The file was not accepted. Try again.');
    }
    await _api.post(kind == UploadKind.identity ? '/onboarding/documents/$id/complete' : '/files/$id/complete');
    for (var i = 0; i < 40; i++) {
      switch (asJson(await _api.get('/files/$id')).str('scan_status')) {
        case 'clean':
          return id;
        case 'infected':
          throw const UserMessage('This file was blocked by the security check. Choose another one.');
        case 'error':
          throw const UserMessage('The security check failed. Try again.');
      }
      await Future<void>.delayed(pause);
    }
    throw const UserMessage('The security check takes longer than usual. Try again in a minute.');
  }
}

/// The same picture without its metadata: place, time and phone model. Null when it isn't a picture.
Uint8List? withoutMetadata(Uint8List bytes) {
  try {
    final png = img.PngDecoder().isValidFile(bytes);
    final decoded = img.decodeImage(bytes);
    if (decoded == null) return null;
    final image = img.bakeOrientation(decoded)
      ..exif = img.ExifData()
      ..textData = null
      ..iccProfile = null;
    return png ? img.encodePng(image) : img.encodeJpg(image, quality: 90);
  } on Exception {
    return null;
  }
}
