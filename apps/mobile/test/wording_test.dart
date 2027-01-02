import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('MOB-T81 the app never says "escrow" or "custody"', () {
    for (final file in Directory('lib').listSync(recursive: true).whereType<File>()) {
      expect(file.readAsStringSync().toLowerCase(), isNot(matches('escrow|custod')), reason: file.path);
    }
  });
}
