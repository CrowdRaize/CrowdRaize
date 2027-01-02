import 'dart:async';

import 'package:flutter/foundation.dart';

import '../../../core/api/api_exception.dart';
import '../../../core/uploads.dart';

enum UploadStep { running, done, failed }

class EvidenceItem {
  EvidenceItem(this.file);
  final UploadFile file;
  UploadStep step = UploadStep.running;
  String? documentId;
  String? error;
}

/// The files of one form. Each uploads on its own and can be tried again on its own.
class EvidenceUploads extends ChangeNotifier {
  EvidenceUploads(this._uploads);
  final Uploads _uploads;
  static const limit = 10;
  final items = <EvidenceItem>[];
  bool _closed = false;

  int get free => limit - items.length;
  bool get ready => items.every((item) => item.step == UploadStep.done);
  List<String> get documentIds => [for (final item in items) ?item.documentId];

  void add(List<UploadFile> files) {
    for (final file in files.take(free)) {
      final item = EvidenceItem(file);
      items.add(item);
      unawaited(send(item));
    }
    notifyListeners();
  }

  Future<void> send(EvidenceItem item) async {
    item
      ..step = UploadStep.running
      ..error = null;
    notifyListeners();
    try {
      item
        ..documentId = await _uploads.send(UploadKind.evidence, 'milestone_evidence', item.file)
        ..step = UploadStep.done;
    } on Exception catch (error) {
      item
        ..error = errorText(error)
        ..step = UploadStep.failed;
    }
    if (!_closed) notifyListeners();
  }

  void remove(EvidenceItem item) {
    items.remove(item);
    notifyListeners();
  }

  @override
  void dispose() {
    _closed = true;
    super.dispose();
  }
}
