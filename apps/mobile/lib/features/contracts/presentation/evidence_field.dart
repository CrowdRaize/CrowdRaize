import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/pickers.dart';
import '../../../core/uploads.dart';
import '../../../core/widgets/widgets.dart';
import '../application/evidence.dart';

/// Photos and files that go with a milestone or a dispute.
class EvidenceField extends ConsumerWidget {
  const EvidenceField(this.uploads, {super.key});
  final EvidenceUploads uploads;

  @override
  Widget build(BuildContext context, WidgetRef ref) => ListenableBuilder(
    listenable: uploads,
    builder: (context, _) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final item in uploads.items)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: switch (item.step) {
              UploadStep.running => const SizedBox.square(
                dimension: 24,
                child: CircularProgressIndicator(strokeWidth: 2, semanticsLabel: 'Uploading'),
              ),
              UploadStep.done => const Icon(Icons.check_circle_outline, semanticLabel: 'Uploaded'),
              UploadStep.failed => const Icon(Icons.error_outline, semanticLabel: 'Not uploaded'),
            },
            title: Text(item.file.name, overflow: TextOverflow.ellipsis),
            subtitle: item.error == null ? null : Text(item.error!),
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (item.step == UploadStep.failed)
                  IconButton(
                    tooltip: 'Try ${item.file.name} again',
                    onPressed: () => uploads.send(item),
                    icon: const Icon(Icons.refresh),
                  ),
                IconButton(
                  tooltip: 'Remove ${item.file.name}',
                  onPressed: () => uploads.remove(item),
                  icon: const Icon(Icons.close),
                ),
              ],
            ),
          ),
        if (uploads.free > 0)
          ActionButton(
            'Add photos or files',
            secondary: true,
            icon: Icons.attach_file,
            onPressed: () async {
              final source = await askSource(context, files: true);
              if (source == null) return;
              final files = await ref.read(pickerProvider)(
                source,
                extensions: UploadKind.evidence.types.keys.toList(),
                limit: uploads.free,
              );
              if (context.mounted) uploads.add(files);
            },
          ),
        smallGap,
        const Muted('Up to 10 files: PDF, PNG, JPG, XLSX or CSV, 10 MB each.'),
      ],
    ),
  );
}
