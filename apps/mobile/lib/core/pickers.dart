import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';

import 'uploads.dart';

enum PickSource { camera, gallery, files }

typedef Picker = Future<List<UploadFile>> Function(PickSource source, {List<String> extensions, int limit});

/// Replaced in tests.
final pickerProvider = Provider<Picker>((_) => _pick);

Future<List<UploadFile>> _pick(PickSource source, {List<String> extensions = const [], int limit = 1}) async {
  final pictures = ImagePicker();
  final List<XFile> files;
  switch (source) {
    case PickSource.camera:
      final photo = await pictures.pickImage(source: ImageSource.camera, maxWidth: 3000, requestFullMetadata: false);
      files = [?photo];
    case PickSource.gallery when limit > 1:
      files = await pictures.pickMultiImage(maxWidth: 3000, limit: limit, requestFullMetadata: false);
    case PickSource.gallery:
      final photo = await pictures.pickImage(source: ImageSource.gallery, maxWidth: 3000, requestFullMetadata: false);
      files = [?photo];
    case PickSource.files:
      final chosen = await FilePicker.pickFiles(type: FileType.custom, allowedExtensions: extensions);
      return [for (final file in chosen) UploadFile(file.name, await file.readAsBytes())];
  }
  return [for (final file in files) UploadFile(file.name, await file.readAsBytes())];
}

Future<PickSource?> askSource(BuildContext context, {bool files = false}) => showModalBottomSheet<PickSource>(
  context: context,
  showDragHandle: true,
  builder: (context) => SafeArea(
    child: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final (source, icon, label) in [
          (PickSource.camera, Icons.photo_camera_outlined, 'Take a photo'),
          (PickSource.gallery, Icons.photo_library_outlined, 'Choose from photos'),
          if (files) (PickSource.files, Icons.attach_file, 'Choose a file'),
        ])
          ListTile(leading: Icon(icon), title: Text(label), onTap: () => Navigator.pop(context, source)),
      ],
    ),
  ),
);
