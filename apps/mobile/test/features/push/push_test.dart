import 'package:crowdraise_mobile/features/push/application/deep_link.dart';
import 'package:crowdraise_mobile/features/push/data/push_gateway.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/answers.dart';
import '../../support/fakes.dart';

void main() {
  const web = 'https://app.crowdraise.test';
  String parse(String link) => DeepLinkParser.parse(link, webUrl: web);

  test('MOB-T68 every link of the table', () {
    for (final (link, route) in [
      ('crowdraise://deals/$dealId', '/deals/$dealId'),
      ('crowdraise://contracts/$contractId', '/contracts/$contractId'),
      ('crowdraise://contracts/$contractId?tab=payments', '/contracts/$contractId?tab=payments'),
      ('crowdraise://contracts/$contractId/milestones/$milestoneId', '/contracts/$contractId/milestones/$milestoneId'),
      ('crowdraise://disputes/$disputeId', '/disputes/$disputeId'),
      ('crowdraise://onboarding', '/onboarding-status'),
      ('crowdraise://settings', '/settings'),
      ('crowdraise://notifications', '/notifications'),
      ('$web/contracts/$contractId/signing-complete', '/contracts/$contractId?tab=documents'),
      ('$web/deals/$dealId', '/deals/$dealId'),
    ]) {
      expect(parse(link), route, reason: link);
    }
  });

  test('MOB-T69 everything else opens the notifications', () {
    for (final link in [
      '',
      'https://evil.com/deals/$dealId',
      '$web.evil.com/deals/$dealId',
      'http://app.crowdraise.test/deals/$dealId',
      'javascript:alert(1)',
      'other://deals/$dealId',
      'crowdraise://deals/123',
      'crowdraise://deals/$dealId/accept',
      'crowdraise://deals/../settings',
      'crowdraise://user@deals/$dealId',
      'crowdraise://deals/$dealId#x',
      'crowdraise://admin/$dealId',
      'crowdraise://deals/$dealId?x=${'a' * 600}',
      '::not a link::',
    ]) {
      expect(parse(link), '/notifications', reason: link);
    }
    expect(parse('crowdraise://contracts/$contractId?tab=evil'), '/contracts/$contractId');
  });

  test('MOB-T72 a kept link is for one user, for ten minutes, once', () {
    var now = DateTime(2027);
    final pending = PendingLink(now: () => now)..keep('/a', userId: 'u1');
    expect(pending.take('u2'), isNull);
    expect(pending.take('u1'), isNull, reason: 'it was dropped');
    pending.keep('/a', userId: 'u1');
    now = now.add(const Duration(minutes: 11));
    expect(pending.take('u1'), isNull);
    pending.keep('/a', userId: 'u1');
    now = now.add(const Duration(minutes: 9));
    expect(pending.take('u1'), '/a');
    expect(pending.take('u1'), isNull);
  });

  late Harness app;
  PushMessage push(String link, {String title = 'New message'}) =>
      PushMessage(title: title, body: 'From the investor', data: {'link': link});

  setUp(() {
    app = Harness();
    app.push.available = true;
    app.server
      ..give('POST /mobile/devices', {'id': 'dev-1'})
      ..give('GET /deals/$dealId', deal())
      ..give('GET /deals/$dealId/messages', messages([message(1)], latest: 1));
  });

  testWidgets('MOB-T70 a banner while the app is open, and its tap', (tester) async {
    await app.start(tester, user: founder);
    app.push.front.add(push('crowdraise://deals/$dealId'));
    await settle(tester);
    expect(find.textContaining('From the investor'), findsOneWidget);
    await tester.tapOn('Open');
    expect(app.path, '/deals/$dealId');
  });

  testWidgets('MOB-T73 no banner for the room that is open', (tester) async {
    await app.start(tester, user: founder, at: '/deals/$dealId');
    app.push.front.add(push('crowdraise://deals/$dealId'));
    await settle(tester);
    expect(find.textContaining('From the investor'), findsNothing);
    app.push.front.add(push('crowdraise://contracts/$contractId'));
    await settle(tester);
    expect(find.textContaining('From the investor'), findsOneWidget);
  });

  testWidgets('MOB-T71 a tap from the background and one that starts the app', (tester) async {
    app.push.first = push('crowdraise://deals/$dealId');
    await app.start(tester, user: founder);
    expect(app.path, '/deals/$dealId');
    app.push.taps.add(push('crowdraise://deals/$dealId'));
    await settle(tester);
    expect(app.server.to('GET /deals/$dealId'), hasLength(1), reason: 'the open screen is not opened twice');
    app.push.taps.add(push('crowdraise://disputes/$disputeId'));
    await settle(tester);
    expect(app.path, '/disputes/$disputeId');
    // MOB-T76: the API says 404 to somebody who may not see it.
    expect(find.textContaining('not found, or you do not have access'), findsOneWidget);
  });

  testWidgets('MOB-T72 a tap while signed out opens after the same user signs in', (tester) async {
    app.server.on('POST /auth/login', (_) => sessionFor(founder));
    await app.start(tester, saved: {'last_user': founderId});
    app.push.taps.add(push('crowdraise://deals/$dealId'));
    await settle(tester);
    expect(app.path, '/login');
    await tester.write('Email', 'founder@example.com');
    await tester.write('Password', 'a long password');
    await tester.tapOn('Sign in');
    expect(app.path, '/deals/$dealId');
  });

  testWidgets('MOB-T72 and not when somebody else signs in', (tester) async {
    app.server.on('POST /auth/login', (_) => sessionFor(investor));
    await app.start(tester, saved: {'last_user': founderId});
    app.push.taps.add(push('crowdraise://deals/$dealId'));
    await settle(tester);
    await tester.write('Email', 'investor@example.com');
    await tester.write('Password', 'a long password');
    await tester.tapOn('Sign in');
    expect(app.path, '/dashboard');
  });

  testWidgets('MOB-T74 a new token is registered', (tester) async {
    await app.start(tester, user: founder);
    app.push.tokens.add('token-2');
    await settle(tester);
    expect([
      for (final c in app.server.to('POST /mobile/devices')) c.json['fcm_token'],
    ], containsAllInOrder(['token-1', 'token-2']));
  });

  testWidgets('MOB-T74 a refusal is not asked again', (tester) async {
    app.push
      ..permission = null
      ..answer = false;
    await app.start(tester, user: founder, saved: {'push_asked': false});
    await tester.tapOn('Turn on notifications');
    expect(app.push.asked, 1);
    expect(find.text('Turn on notifications'), findsNothing);
    expect(app.server.to('POST /mobile/devices'), isEmpty);
    await tester.tapOn('Settings');
    expect(find.textContaining("Turn them on in your phone's settings"), findsOneWidget);
  });

  testWidgets('MOB-T75 a build without Firebase works and says so', (tester) async {
    app.push.available = false;
    await app.start(tester, user: founder);
    await tester.tapOn('Settings');
    expect(find.text('Push is not available in this build of the app.'), findsOneWidget);
  });

  testWidgets('a link to another tab of the open contract switches there', (tester) async {
    const path = '/contracts/$contractId';
    app.server
      ..give('GET $path', contract())
      ..give('GET $path/history', page([]));
    await app.start(tester, user: investor, at: path);
    expect(app.server.to('GET $path/phases'), isEmpty);
    app.push.taps.add(push('crowdraise://contracts/$contractId?tab=payments'));
    await settle(tester);
    expect(app.server.to('GET $path/phases'), isNotEmpty);
    await tester.tapOn(find.byType(BackButton));
    expect(app.path, '/dashboard');
  });
}
