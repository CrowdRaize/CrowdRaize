import 'dart:io';

import 'package:crowdraise_mobile/core/api/json.dart';
import 'package:crowdraise_mobile/core/auth/me.dart';
import 'package:crowdraise_mobile/core/config/app_config.dart';
import 'package:crowdraise_mobile/core/config/mobile_config.dart';
import 'package:crowdraise_mobile/core/format.dart';
import 'package:crowdraise_mobile/core/storage/dashboard_cache.dart';
import 'package:crowdraise_mobile/core/uploads.dart';
import 'package:crowdraise_mobile/main.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:image/image.dart' as img;

import '../support/answers.dart';

void main() {
  test('MOB-T20 money is exact', () {
    expect(money(0), r'$0.00');
    expect(money(1), r'$0.01');
    expect(money(100000), r'$1,000.00');
    expect(money(-123456), r'-$1,234.56');
    expect(money(9007199254740993), r'$90,071,992,547,409.93');
    expect(moneyMap({'USD': 100, 'EUR': 250}), r'$1.00 + 2.50 EUR');
    expect(parseMoney(r'$1,234.5'), 123450);
    expect(parseMoney('0.29'), 29);
    for (final wrong in ['', '1.234', '12,34', '-5', 'abc']) {
      expect(parseMoney(wrong), isNull, reason: wrong);
    }
  });

  AppConfig parse({
    String api = 'https://api.x.com',
    String rt = 'wss://rt.x.com',
    String flavor = 'prod',
    bool release = true,
  }) => AppConfig.parse(apiBaseUrl: api, rtUrl: rt, flavor: flavor, release: release);

  test('MOB-T21 refuses a build without settings or with open connections', () {
    expect(parse().isDev, isFalse);
    expect(
      () => parse(api: ''),
      throwsA(isA<ConfigError>().having((e) => e.message, 'message', contains('API_BASE_URL'))),
    );
    expect(() => parse(flavor: 'test'), throwsA(isA<ConfigError>()));
    const local = 'http://10.0.2.2:8000';
    expect(() => parse(api: local, flavor: 'dev'), throwsA(isA<ConfigError>()));
    expect(() => parse(api: local, release: false), throwsA(isA<ConfigError>()));
    expect(() => parse(api: 'http://evil.com', flavor: 'dev', release: false), throwsA(isA<ConfigError>()));
    expect(parse(api: local, rt: 'ws://10.0.2.2:8002', flavor: 'dev', release: false).apiBaseUrl, local);
  });

  testWidgets('MOB-T21 shows a readable message instead of starting', (tester) async {
    await tester.pumpWidget(const ConfigErrorApp('Missing settings: API_BASE_URL.'));
    expect(find.text('Missing settings: API_BASE_URL.'), findsOneWidget);
  });

  test('MOB-T62 only links to known hosts are allowed', () {
    const config = MobileConfig(mobileConfig);
    bool allows(String url) => config.allows(Uri.parse(url));
    expect(allows('https://checkout.stripe.com/c/pay'), isTrue);
    expect(allows('https://app.crowdraise.test/x'), isTrue);
    for (final bad in [
      'https://stripe.com.evil.com/x',
      'https://evilstripe.com/x',
      'http://checkout.stripe.com/x',
      'https://checkout.stripe.com@evil.com/x',
      'https://user@checkout.stripe.com/x',
      'javascript:alert(1)',
      'intent://checkout.stripe.com',
      'file:///etc/hosts',
    ]) {
      expect(allows(bad), isFalse, reason: bad);
    }
  });

  test('MOB-T30 a photo loses its place and keeps its direction', () {
    final photo = img.Image(width: 4, height: 2);
    photo.exif.gpsIfd.setGpsLocation(latitude: 52.5, longitude: 13.4);
    photo.exif.imageIfd
      ..['Make'] = 'SecretPhone'
      ..orientation = 6;
    final bytes = img.encodeJpg(photo);
    expect(img.decodeJpg(bytes)!.exif.gpsIfd.isEmpty, isFalse, reason: 'the test photo has a place');
    final clean = img.decodeJpg(withoutMetadata(bytes)!)!;
    expect(clean.exif.gpsIfd.isEmpty, isTrue);
    expect(String.fromCharCodes(withoutMetadata(bytes)!), isNot(contains('SecretPhone')));
    expect((clean.width, clean.height), (2, 4));
    expect(withoutMetadata(img.encodeJpg(photo).sublist(0, 10)), isNull);
  });

  test('MOB-T38 the saved dashboard belongs to one user and one version', () async {
    final folder = await Directory.systemTemp.createTemp('cache');
    addTearDown(() => folder.delete(recursive: true));
    final cache = DashboardCache(() async => folder);
    expect(await cache.read(), isNull);
    await cache.save(Me(founder), {'a': 1});
    final saved = (await cache.read())!;
    expect((saved.user.id, saved.data.integer('a')), (founderId, 1));
    final file = File('${folder.path}/dashboard.json');
    await file.writeAsString((await file.readAsString()).replaceFirst('"version":1', '"version":0'));
    expect(await cache.read(), isNull);
    await file.writeAsString('{broken');
    expect(await cache.read(), isNull);
    await cache.clear();
    expect(folder.listSync(), isEmpty);
  });
}
