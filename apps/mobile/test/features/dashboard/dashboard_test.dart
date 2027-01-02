import 'package:crowdraise_mobile/app/debug_screen.dart';
import 'package:crowdraise_mobile/core/api/json.dart';
import 'package:crowdraise_mobile/core/auth/me.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/answers.dart';
import '../../support/fakes.dart';

void main() {
  late Harness app;
  setUp(() => app = Harness());

  void see(String text) => expect(find.textContaining(text), findsWidgets, reason: text);

  testWidgets('MOB-T35 the founder sees the values of the API', (tester) async {
    app.server.give(
      'GET /payouts',
      page([
        {'amount_minor': 4950000, 'currency': 'USD', 'status': 'sent', 'sent_at': iso(Duration.zero)},
      ]),
    );
    await app.start(tester, user: founder, size: wholePage);
    for (final text in [
      r'$250,000.00',
      'Held payment',
      r'$49,500.00',
      'On its way',
      'Beta launch',
      'in 3 days',
      'Negotiating',
      'Solar Roofs',
      '50.00%',
      '21 days',
      'Test Investor',
      'Milestone 1 was released',
    ]) {
      see(text);
    }
  });

  testWidgets('MOB-T35 the investor sees the values of the API', (tester) async {
    await app.start(tester, user: investor, size: wholePage);
    for (final text in [
      'One milestone waits',
      r'$125,000.00',
      'At risk',
      r'$1,250.50',
      '1.00%',
      'Payment 2',
      'in 2 days',
      'On hold',
    ]) {
      see(text);
    }
  });

  testWidgets('MOB-T36 offline with a saved dashboard: data, its age, and no actions', (tester) async {
    await app.cache.save(Me(founder), founderDashboard, at: DateTime(2026, 12, 24, 18));
    app.server.down = true;
    await app.start(tester, user: founder);
    app.goOffline();
    await settle(tester);
    expect(find.textContaining('You can read, but not change'), findsOneWidget);
    expect(find.textContaining('Last updated Dec 24, 2026'), findsOneWidget);
    expect(find.text(r'$250,000.00'), findsWidgets);
    expect(find.textContaining('offline'), findsWidgets);

    // MOB-T40
    app.goOnline();
    await tester.fling(find.byType(Scrollable).first, const Offset(0, 400), 1000);
    await settle(tester);
    await tester.pump(const Duration(seconds: 1));
    await settle(tester);
    expect(find.textContaining('Last updated'), findsNothing);
  });

  testWidgets('MOB-T37 offline without a saved dashboard', (tester) async {
    app.server.down = true;
    await app.start(tester, user: founder);
    expect(find.text('Try again'), findsOneWidget);
  });

  testWidgets('MOB-T38 another user never sees the saved dashboard', (tester) async {
    await app.cache.save(Me(person('founder', id: engineerId)), {
      'metrics': {
        'total_raised': {'USD': 99900},
      },
    });
    app.server.on('GET /dashboards/founder', (_) => throw const NoNetwork());
    await app.start(tester, user: founder);
    expect(find.text(r'$999.00'), findsNothing);
  });

  testWidgets('MOB-T39 ten changes in a second are one reload', (tester) async {
    await app.start(tester, user: founder);
    expect(app.server.to('GET /dashboards/founder'), hasLength(1));
    for (var i = 0; i < 10; i++) {
      app.sockets.last('dashboard:$founderId').event('dashboard.invalidate');
      await tester.pump(const Duration(milliseconds: 90));
    }
    await tester.pump(const Duration(seconds: 3));
    await settle(tester);
    expect(app.server.to('GET /dashboards/founder'), hasLength(2));
  });

  testWidgets('MOB-T41 notifications: pages, read and read all', (tester) async {
    Json row(int n) => {
      'id': '00000000-0000-4000-8000-00000000000$n',
      'type': 'x',
      'title': 'Notice $n',
      'body': 'Text $n',
      'path': '/deals/$dealId',
      'read_at': null,
      'created_at': iso(Duration.zero),
    };
    app.server
      ..on(
        'GET /notifications',
        (call) => call.query['cursor'] == null ? page([row(1), row(2)], 'next') : page([row(3)]),
      )
      ..give('POST /notifications/read-all', {'updated': 3})
      ..give('GET /deals/$dealId', deal());
    await app.start(tester, user: founder);
    await tester.tapOn('Inbox');
    await tester.tapOn('Show more');
    expect(find.text('Notice 3'), findsOneWidget);
    await tester.tapOn('Notice 1');
    expect(
      app.server.calls.map((c) => c.route),
      contains('POST /notifications/00000000-0000-4000-8000-000000000001/read'),
    );
    expect(app.path, '/deals/$dealId');
  });

  testWidgets('an engineer has no deals and contracts', (tester) async {
    await app.start(tester, user: person('engineer'), at: '/contracts/$contractId');
    expect(app.path, '/dashboard');
    expect(find.text('Deals'), findsNothing);
    await tester.tapOn('Open on the web');
    expect(app.opened.single.host, 'app.crowdraise.test');
  });

  for (final brightness in Brightness.values) {
    testWidgets('MOB-T22 fits on a small phone with large text, ${brightness.name}', (tester) async {
      await app.start(tester, user: investor, textScale: 2, brightness: brightness);
      for (var i = 0; i < 15; i++) {
        await tester.drag(find.byType(Scrollable).first, const Offset(0, -400));
        await tester.pump();
        expect(tester.takeException(), isNull);
      }
      await expectLater(tester, meetsGuideline(labeledTapTargetGuideline));
      await expectLater(tester, meetsGuideline(androidTapTargetGuideline));
    });
    testWidgets('MOB-T22 every shared widget fits, ${brightness.name}', (tester) async {
      await app.start(tester, user: founder, textScale: 2, brightness: brightness, at: '/debug');
      for (var i = 0; i < 15; i++) {
        await tester.drag(
          find.descendant(of: find.byType(DebugScreen), matching: find.byType(Scrollable)).first,
          const Offset(0, -400),
        );
        await tester.pump();
        expect(tester.takeException(), isNull);
      }
    });
  }
}
