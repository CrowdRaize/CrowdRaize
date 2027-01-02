import 'dart:async';

import 'package:crowdraise_mobile/app/app.dart';
import 'package:crowdraise_mobile/app/router.dart';
import 'package:crowdraise_mobile/core/api/json.dart';
import 'package:crowdraise_mobile/core/uploads.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/answers.dart';
import '../../support/fakes.dart';

void main() {
  late Harness app;
  setUp(() => app = Harness());

  Future<void> login(WidgetTester tester) async {
    await tester.write('Email', 'founder@example.com');
    await tester.write('Password', 'a long password');
    await tester.tapOn(find.widgetWithText(FilledButton, 'Sign in'));
  }

  testWidgets('MOB-T23 signing in opens the dashboard, MOB-T25 as a mobile client', (tester) async {
    app.server.on('POST /auth/login', (_) => sessionFor(founder));
    await app.start(tester);
    expect(app.path, '/login');
    await login(tester);
    expect(app.path, '/dashboard');
    final call = app.server.to('POST /auth/login').single;
    expect((call.headers['X-Client'], call.headers['X-App-Version']), ('mobile', '1.2.3'));
    expect(call.headers.containsKey('Authorization'), isFalse);
    expect(app.tokens.value, startsWith('refresh-'));
  });

  testWidgets('MOB-T23 wrong password and too many tries, MOB-T24 an admin', (tester) async {
    await app.start(tester);
    for (final (answer, text) in [
      (Answer.error(401, 'invalid_credentials'), 'Email or password is incorrect.'),
      (Answer.error(429, 'rate_limited', details: {'retry_after': 600}), 'Try again in 10 minutes'),
      (Answer.error(403, 'admin_web_only'), 'Admin accounts use the web Admin Panel'),
    ]) {
      app.server.on('POST /auth/login', (_) => answer);
      await login(tester);
      expect(find.textContaining(text), findsOneWidget);
      expect(app.path, '/login');
    }
  });

  testWidgets('MOB-T26 a stored session needs no form', (tester) async {
    await app.start(tester, user: founder);
    expect(app.path, '/dashboard');
    expect(app.server.to('POST /auth/token/refresh').single.json, {'refresh_token': 'refresh-0'});
  });

  group('MOB-T27 social sign-in', () {
    Future<Uri> begin(WidgetTester tester) async {
      await app.start(tester);
      expect(find.text('Continue with LinkedIn'), findsNothing, reason: 'this build has no id for it');
      await tester.tapOn('Continue with Google');
      return app.opened.single;
    }

    Future<void> comeBack(WidgetTester tester, Map<String, String> query) async {
      app.links.add(Uri.https('app.crowdraise.test', '/auth/mobile-callback', query));
      await settle(tester);
    }

    testWidgets('success', (tester) async {
      app.server.on('POST /auth/social/google', (_) => {...sessionFor(investor), 'needs_role': false});
      final page = await begin(tester);
      expect(page.host, 'accounts.google.com');
      expect(page.queryParameters['code_challenge_method'], 'S256');
      await comeBack(tester, {'code': 'c', 'state': page.queryParameters['state']!});
      expect(app.path, '/dashboard');
      final sent = app.server.to('POST /auth/social/google').single.json;
      expect(sent['redirect_uri'], page.queryParameters['redirect_uri']);
      expect('$page', isNot(contains(sent.str('code_verifier'))));
    });

    testWidgets('cancelled', (tester) async {
      final page = await begin(tester);
      await comeBack(tester, {'error': 'access_denied', 'state': page.queryParameters['state']!});
      expect(app.path, '/login');
      expect(app.server.to('POST /auth/social/google'), isEmpty);
    });

    testWidgets('another state is refused, and the flow is used up', (tester) async {
      final page = await begin(tester);
      await comeBack(tester, {'code': 'c', 'state': 'forged'});
      expect(find.textContaining('no longer valid'), findsOneWidget);
      await comeBack(tester, {'code': 'c', 'state': page.queryParameters['state']!});
      expect(app.server.to('POST /auth/social/google'), isEmpty);
    });

    testWidgets('a new user confirms the name', (tester) async {
      app.server
        ..give('POST /auth/social/google', {
          'needs_role': true,
          'signup_token': 'st',
          'email': 'new@example.com',
          'full_name': 'New Person',
        })
        ..on(
          'POST /auth/social/complete-role',
          (_) => sessionFor(person('', status: 'pending', next: 'choose_role', id: engineerId)),
        );
      final page = await begin(tester);
      await comeBack(tester, {'code': 'c', 'state': page.queryParameters['state']!});
      expect(app.path, '/signup');
      await tester.tapOn('Create account');
      expect(app.server.to('POST /auth/social/complete-role').single.json, {
        'signup_token': 'st',
        'full_name': 'New Person',
      });
      expect(app.path, '/onboarding-status');
      expect(find.text('How will you use CrowdRaise?'), findsOneWidget);
    });
  });

  for (final (name, status, next, text) in [
    ('pending', 'pending', 'identity', 'Verify your identity'),
    ('rejected', 'rejected', 'identity', 'Verify your identity'),
    ('suspended', 'suspended', 'suspended', 'This account is suspended'),
  ]) {
    testWidgets('MOB-T28 a $name user only reaches the status page', (tester) async {
      app.server.give('GET /onboarding/state', {'progress_pct': 0, 'steps': <Object>[]});
      await app.start(
        tester,
        user: person('founder', status: status, next: next),
      );
      for (final route in [
        '/dashboard',
        '/deals/$dealId',
        '/contracts/$contractId',
        '/disputes/$disputeId',
        '/login',
      ]) {
        app.container.read(routerProvider).go(route);
        await settle(tester);
        expect(app.path, '/onboarding-status', reason: route);
      }
      expect(find.text(text), findsOneWidget);
      expect(app.server.calls.where((c) => c.path.startsWith('/deals') || c.path.startsWith('/contracts')), isEmpty);
    });
  }

  group('MOB-T29 identity documents', () {
    late Json me;
    setUp(() {
      me = person('founder', status: 'pending', next: 'identity');
      app.server
        ..give('GET /onboarding/state', {'progress_pct': 20, 'steps': <Object>[]})
        ..give('GET /onboarding/verification', {
          'status': 'document_requested',
          'reason': 'The photo is too dark.',
          'requested_documents': ['id_front'],
        })
        ..give('POST /onboarding/documents', {
          'document_id': 'd1',
          'upload_url': 'http://storage.test/bucket',
          'fields': {'key': 'k'},
        })
        ..give('POST /bucket', const Answer(204, ''))
        ..give('POST /onboarding/documents/d1/complete', <String, Object?>{})
        ..give('GET /files/d1', {'scan_status': 'clean'})
        ..give('POST /onboarding/verification', <String, Object?>{});
    });

    Future<void> pick(WidgetTester tester, UploadFile file) async {
      app.picked = [file];
      await tester.pump(const Duration(seconds: 5)); // the last message goes away
      await settle(tester);
      await tester.tapOn('Add a photo');
      await tester.tapOn('Take a photo');
    }

    testWidgets('wrong type, too large, lost network, then sent', (tester) async {
      await app.start(tester, user: me);
      expect(find.text('The photo is too dark.'), findsOneWidget);
      await pick(tester, UploadFile('id.gif', Uint8List(10)));
      expect(find.textContaining('Use one of these file types'), findsOneWidget);
      await pick(tester, UploadFile('id.jpg', Uint8List(9 * 1024 * 1024)));
      expect(find.textContaining('larger than 8 MB'), findsOneWidget);
      expect(app.server.to('POST /onboarding/documents'), isEmpty);
      app.server.on('POST /bucket', (_) => throw const NoNetwork());
      await pick(tester, UploadFile('id.jpg', Uint8List(10)));
      expect(find.textContaining('The upload stopped'), findsOneWidget);
      app.server.give('POST /bucket', const Answer(204, ''));
      await pick(tester, UploadFile('id.jpg', Uint8List(10)));
      expect(find.textContaining('Received'), findsOneWidget);
      expect(app.server.to('POST /bucket').last.headers.containsKey('Authorization'), isFalse);
      app.server.on('GET /auth/me', (_) => person('founder', status: 'pending', next: 'wait'));
      await tester.tapOn('Send for verification');
      expect(app.server.to('POST /onboarding/verification').single.json, {'id_front': 'd1'});
    });
  });

  testWidgets('MOB-T31 a forced update blocks everything', (tester) async {
    await app.start(tester, user: founder, mobile: {'update': 'forced'});
    expect(find.textContaining('too old to use safely'), findsOneWidget);
    expect(find.text('Dashboard'), findsNothing);
    await tester.tapOn('Update the app');
    expect(app.opened.single.host, 'play.google.com');
  });

  testWidgets('MOB-T31 a soft update can be closed for that version', (tester) async {
    await app.start(tester, user: founder, mobile: {'update': 'soft', 'latest_version': '1.3.0'});
    expect(find.textContaining('Version 1.3.0'), findsOneWidget);
    await tester.tapOn('Later');
    expect(find.textContaining('Version 1.3.0'), findsNothing);
    expect(app.prefs.getString(UpdateGate.closedKey), '1.3.0');
  });

  testWidgets('MOB-T31 a newer version asks again', (tester) async {
    await app.start(
      tester,
      user: founder,
      mobile: {'update': 'soft', 'latest_version': '1.4.0'},
      saved: {UpdateGate.closedKey: '1.3.0'},
    );
    expect(find.textContaining('Version 1.4.0'), findsOneWidget);
  });

  testWidgets('MOB-T32 a switch is saved, and goes back when the server refuses', (tester) async {
    app.server
      ..give('GET /notifications/preferences', {
        'preferences': [
          {
            'event_type': 'deal.message',
            'title': 'New message',
            'category_title': 'Deals',
            'mandatory': false,
            'channels': ['push'],
            'in_app': true,
            'email': false,
            'push': true,
          },
        ],
      })
      ..give('PUT /notifications/preferences', <String, Object?>{});
    await app.start(tester, user: founder, at: '/settings/notifications');
    Switch control() => tester.widget<Switch>(find.byType(Switch));
    await tester.tapOn(find.byType(Switch));
    expect(control().value, isFalse);
    expect(app.server.to('PUT /notifications/preferences').single.json, {
      'preferences': [
        {'event_type': 'deal.message', 'in_app': true, 'email': false, 'push': false},
      ],
    });
    app.server.on('PUT /notifications/preferences', (_) => Answer.error(500, 'internal_error'));
    await tester.tapOn(find.byType(Switch));
    expect(control().value, isFalse, reason: 'it went back');
    expect(find.textContaining('Something went wrong on our side'), findsOneWidget);
  });

  testWidgets('MOB-T33 signing out removes the device, the session and the saved dashboard', (tester) async {
    app.push.available = true;
    app.server
      ..give('POST /mobile/devices', {'id': 'dev-1'})
      ..give('DELETE /mobile/devices/dev-1', null)
      ..give('POST /auth/logout', null);
    await app.start(tester, user: founder, size: wholePage);
    expect(app.cache.saved, isNotNull);
    await tester.tapOn('Settings');
    await tester.tapOn('Sign out');
    final order = [for (final c in app.server.calls.skip(app.server.calls.length - 2)) c.route];
    expect(order, ['DELETE /mobile/devices/dev-1', 'POST /auth/logout']);
    expect((app.path, app.tokens.value, app.cache.saved), ('/login', null, null));
  });

  for (final (name, next) in [('another role', founder), ('the same role', person('investor', id: engineerId))]) {
    testWidgets('MOB-T33 the next person never sees the dashboard of the last one: $name', (tester) async {
      final slow = Completer<Json>();
      app.server
        ..give('POST /auth/logout', null)
        ..on('POST /auth/login', (_) => sessionFor(next));
      await app.start(tester, user: investor, size: wholePage);
      expect(find.textContaining(r'$125,000.00'), findsWidgets);
      await tester.tapOn('Settings');
      await tester.tapOn('Sign out');
      app.server.on('GET /dashboards/${next['role']}', (_) => slow.future);
      await login(tester);
      expect(app.path, '/dashboard');
      expect(find.text('Held payment'), findsNothing, reason: 'nothing is known yet');
      slow.complete({
        'metrics': {
          (next['role'] == 'founder' ? 'total_raised' : 'deployed'): {'USD': 77700},
        },
      });
      await settle(tester);
      expect(find.textContaining(r'$777.00'), findsWidgets);
    });
  }

  testWidgets('MOB-T33 signing out works without a network', (tester) async {
    await app.start(tester, user: founder, size: wholePage);
    app.goOffline();
    await tester.tapOn('Settings');
    await tester.tapOn('Sign out');
    expect((app.path, app.tokens.value), ('/login', null));
  });

  testWidgets('MOB-T34 nothing secret is printed during a sign-in', (tester) async {
    final lines = <String>[];
    final before = debugPrint;
    debugPrint = (text, {wrapWidth}) => lines.add('$text');
    app.server.on('POST /auth/login', (_) => sessionFor(founder));
    await app.start(tester);
    await login(tester);
    debugPrint = before;
    expect(lines.join('\n'), isNot(matches('a long password|access-|refresh-')));
  });
}
