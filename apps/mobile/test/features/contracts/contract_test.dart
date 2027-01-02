import 'dart:typed_data';

import 'package:crowdraise_mobile/app/router.dart';
import 'package:crowdraise_mobile/core/api/json.dart';
import 'package:crowdraise_mobile/core/uploads.dart';
import 'package:crowdraise_mobile/core/widgets/widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/answers.dart';
import '../../support/fakes.dart';

void main() {
  const path = '/contracts/$contractId';
  const mPath = '$path/milestones/$milestoneId';
  late Harness app;

  setUp(() {
    app = Harness();
    app.server
      ..on('GET $path', (_) => contract())
      ..give(
        'GET $path/history',
        page([
          {'label': 'Contract created', 'created_at': iso(const Duration(days: -9)), 'reason': ''},
          {'label': 'Contract is active', 'created_at': iso(const Duration(days: -2)), 'reason': ''},
        ]),
      )
      ..give('GET $path/phases', page([phase()]))
      ..give('GET $path/held-payment', {'balance_minor': 9000000})
      ..give('GET $path/fees', {
        'platform_fee_investor_pct': '2.00',
        'platform_fee_founder_pct': '1.00',
        'investor_fees_minor': 200000,
        'founder_fees_minor': 100000,
        'investor_fees_paid_minor': 0,
        'founder_fees_taken_minor': 0,
      })
      ..give('GET $path/refunds', page([]))
      ..give('GET $path/milestones', page([milestone()]))
      ..give('GET $path/signatures', page([]))
      ..give('GET $path/disputes', page([]));
  });

  Future<void> open(WidgetTester tester, Json user, [String at = path]) =>
      app.start(tester, user: user, at: at, size: wholePage);
  Future<void> tab(WidgetTester tester, String name) async {
    app.container.read(routerProvider).go('$path?tab=$name');
    await settle(tester);
  }

  group('MOB-T54', () {
    for (final (status, text) in [
      ('DRAFT', 'Draft'),
      ('PENDING_SIGNATURES', 'Waiting for signatures'),
      ('AWAITING_FUNDING', 'Awaiting funding'),
      ('PARTIALLY_FUNDED', 'Partially funded'),
      ('COOLING_OFF', 'Cooling-off'),
      ('ACTIVE', 'Active'),
      ('DISPUTED', 'Disputed'),
      ('COMPLETED', 'Completed'),
      ('TERMINATED', 'Terminated'),
    ]) {
      for (final user in [founder, investor]) {
        testWidgets('$status as ${user['role']}', (tester) async {
          final isInvestor = user == investor;
          app.server.on(
            'GET $path',
            (_) => contract(
              status: status,
              coolingOff: status == 'COOLING_OFF' ? const Duration(days: 2, hours: 1) : null,
            ),
          );
          await open(tester, user);
          expect(find.text(text), findsOneWidget);
          expect(find.text('Withdraw').evaluate().isNotEmpty, isInvestor && status == 'COOLING_OFF');
          expect(find.text(LegalDisclaimer.standard, skipOffstage: false), findsOneWidget);
          await tab(tester, 'payments');
          final payable = isInvestor && !{'DRAFT', 'PENDING_SIGNATURES', 'COMPLETED', 'TERMINATED'}.contains(status);
          expect(find.text('Pay by bank transfer', skipOffstage: false).evaluate().isNotEmpty, payable);
          await tab(tester, 'disputes');
          final canRaise = status == 'ACTIVE' || status == 'COOLING_OFF';
          expect(find.text('Raise a dispute').evaluate().isNotEmpty, canRaise);
          app.container.read(routerProvider).go(mPath);
          await settle(tester);
          expect(find.text('Approve', skipOffstage: false).evaluate().isNotEmpty, isInvestor && status == 'ACTIVE');
          expect(find.text('Submit for review', skipOffstage: false), findsNothing);
        });
      }
    }
  });

  testWidgets('MOB-T55 every line of a payment, then the trusted page', (tester) async {
    app.server.give('POST $path/phases/1/funding-instructions', {'checkout_url': 'https://checkout.stripe.com/c/1'});
    await open(tester, investor, '$path?tab=payments');
    expect(find.text('Held payment'), findsOneWidget);
    await tester.ensureVisible(find.text('Pay by bank transfer'));
    for (final text in [r'$100,000.00', r'$2,000.00', r'$5.00', r'$102,005.00']) {
      expect(find.text(text, skipOffstage: false), findsWidgets, reason: text);
    }
    await tester.tapOn('Pay by bank transfer');
    expect(app.opened, [Uri.parse('https://checkout.stripe.com/c/1')]);
  });

  testWidgets('MOB-T62 a payment page on an unknown host is not opened', (tester) async {
    await open(tester, investor, '$path?tab=payments');
    for (final url in ['https://checkout.stripe.com.evil.test/c', 'javascript:alert(1)']) {
      app.server.give('POST $path/phases/1/funding-instructions', {'checkout_url': url});
      await tester.tapOn('Pay by bank transfer');
      expect(find.textContaining('not on the list of trusted sites'), findsOneWidget);
    }
    expect(app.opened, isEmpty);
  });

  testWidgets('a blocked investor reads why', (tester) async {
    app.server.give('GET $path/phases', page([phase(blocked: 'accreditation_required')]));
    await open(tester, investor, '$path?tab=payments');
    expect(find.textContaining('accredited-investor verification', skipOffstage: false), findsOneWidget);
    await tester.tapOn('Pay by bank transfer');
    expect(app.server.to('POST $path/phases/1/funding-instructions'), isEmpty);
  });

  testWidgets('MOB-T56 approving twice and after a lost answer uses one key', (tester) async {
    await open(tester, investor, mPath);
    await tester.tapOn('Approve');
    for (final text in [r'$50,000.00', r'$500.00', r'$49,500.00']) {
      expect(find.descendant(of: find.byType(AlertDialog), matching: find.text(text)), findsOneWidget);
    }
    app.server.on('POST /milestones/$milestoneId/approve', (_) async {
      await Future<void>.delayed(const Duration(milliseconds: 100));
      throw const NoNetwork();
    });
    final button = find.text('Approve and release');
    await tester.tap(button);
    await tester.tap(button, warnIfMissed: false); // a double tap
    await settle(tester);
    expect(app.server.to('POST /milestones/$milestoneId/approve'), hasLength(1));
    expect(find.byType(AlertDialog), findsOneWidget);
    app.server
      ..give('POST /milestones/$milestoneId/approve', <String, Object?>{})
      ..give(
        'GET $path/milestones',
        page([
          milestone(status: 'approved', release: {'id': 'r', 'status': 'pending', 'waiting_reason': ''}),
        ]),
      );
    await tester.tapOn('Approve and release');
    final calls = app.server.to('POST /milestones/$milestoneId/approve');
    expect(calls.map((c) => c.key).toSet(), hasLength(1));
    expect(calls, hasLength(2));
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text('The release is being prepared.'), findsOneWidget);
  });

  testWidgets('MOB-T57 sending back needs a reason', (tester) async {
    await open(tester, investor, mPath);
    await tester.tapOn('Request changes');
    await tester.write('What is missing?', 'short');
    await tester.tapOn('Send back');
    expect(app.server.to('POST /milestones/$milestoneId/reject'), isEmpty);
    app.server.give('POST /milestones/$milestoneId/reject', <String, Object?>{});
    await tester.write('What is missing?', 'The screenshots are missing.');
    await tester.tapOn('Send back');
    expect(app.server.to('POST /milestones/$milestoneId/reject').single.json, {
      'reason': 'The screenshots are missing.',
    });
  });

  testWidgets('MOB-T58 at most ten files, and only the failed one is sent again', (tester) async {
    app.server
      ..give('GET $path/milestones', page([milestone(status: 'pending')]))
      ..on('POST /files/presign', (call) {
        final name = call.json.str('filename');
        return {
          'document_id': 'doc-$name',
          'upload_url': 'http://storage.test/$name',
          'fields': {'key': 'k'},
        };
      })
      ..give('POST /milestones/$milestoneId/submit', <String, Object?>{});
    for (var i = 1; i <= 11; i++) {
      app.server
        ..give('POST /f$i.pdf', const Answer(204, ''))
        ..give('POST /files/doc-f$i.pdf/complete', <String, Object?>{})
        ..give('GET /files/doc-f$i.pdf', {'scan_status': 'clean'});
    }
    app.server.on('POST /f4.pdf', (_) => throw const NoNetwork());
    app.picked = [for (var i = 1; i <= 11; i++) UploadFile('f$i.pdf', Uint8List(5))];
    await open(tester, founder, mPath);
    await tester.write('What did you complete?', 'The beta is live for 120 users.');
    await tester.tapOn('Add photos or files');
    await tester.tapOn('Choose a file');
    expect(find.text('f10.pdf', skipOffstage: false), findsOneWidget);
    expect(find.text('f11.pdf', skipOffstage: false), findsNothing);
    expect(find.text('Add photos or files', skipOffstage: false), findsNothing);
    await tester.tapOn('Submit for review');
    expect(app.server.to('POST /milestones/$milestoneId/submit'), isEmpty, reason: 'one file is missing');
    app.server.give('POST /f4.pdf', const Answer(204, ''));
    final before = app.server.to('POST /files/presign').length;
    await tester.tapOn(find.byTooltip('Try f4.pdf again'));
    expect(app.server.to('POST /files/presign'), hasLength(before + 1));
    await tester.tapOn('Submit for review');
    final sent = app.server.to('POST /milestones/$milestoneId/submit').single;
    expect(sent.json['document_ids'], [for (var i = 1; i <= 10; i++) 'doc-f$i.pdf']);
    expect(sent.key, isNotNull);
  });

  group('MOB-T59 signing', () {
    var signed = false;
    setUp(() {
      signed = false;
      app.server
        ..on(
          'GET $path',
          (_) => contract(status: signed ? 'AWAITING_FUNDING' : 'PENDING_SIGNATURES', version: signed ? 6 : 5),
        )
        ..on(
          'GET $path/signatures',
          (_) => page([
            {'party': 'founder', 'status': signed ? 'signed' : 'sent', 'signed_at': signed ? iso(Duration.zero) : null},
            {'party': 'investor', 'status': 'sent', 'signed_at': null},
          ]),
        )
        ..give('POST $path/signing-url', {'url': 'https://app.boldsign.com/sign/1'});
    });

    Future<void> signAndReturn(WidgetTester tester) async {
      await open(tester, founder, '$path?tab=documents');
      await tester.tapOn('Sign');
      expect(app.opened.single.host, 'app.boldsign.com');
      expect(app.server.to('POST $path/signing-url').single.json, {'return_url': 'crowdraise://contracts/$contractId'});
      for (final state in [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.paused,
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await settle(tester);
    }

    testWidgets('confirmed after 20 seconds', (tester) async {
      await signAndReturn(tester);
      expect(find.textContaining('Checking your signature'), findsOneWidget);
      await tester.pump(const Duration(seconds: 18));
      signed = true;
      await tester.pump(const Duration(seconds: 3));
      await settle(tester);
      expect(find.textContaining('Signed'), findsWidgets);
      expect(find.text('Sign'), findsNothing);
    });

    testWidgets('MOB-T60 not confirmed within a minute stays unsigned', (tester) async {
      await signAndReturn(tester);
      for (var i = 0; i < 21; i++) {
        await tester.pump(const Duration(seconds: 3));
      }
      await settle(tester);
      expect(find.textContaining("We'll notify you"), findsOneWidget);
      expect(find.text('Not signed yet'), findsNWidgets(2));
      expect(find.text('Sign'), findsOneWidget);
      final asked = app.server.to('GET $path/signatures').length;
      await tester.pump(const Duration(minutes: 2));
      expect(app.server.to('GET $path/signatures'), hasLength(asked), reason: 'it stops asking');
    });
  });

  testWidgets('MOB-T61 a conflict reloads the screen and explains', (tester) async {
    await open(tester, investor, mPath);
    app.server
      ..on('POST /milestones/$milestoneId/approve', (_) => Answer.error(409, 'milestone_escalated'))
      ..give('GET $path/milestones', page([milestone(status: 'escalated')]));
    await tester.tapOn('Approve');
    await tester.tapOn('Approve and release');
    expect(find.textContaining('administrator is now deciding'), findsOneWidget);
    await tester.tapOn('Cancel');
    expect(find.text('With CrowdRaise'), findsOneWidget);
    expect(find.text('Approve'), findsNothing);
  });

  testWidgets('MOB-T63 a missing briefing says so', (tester) async {
    await open(tester, founder, '$path/briefing');
    expect(find.textContaining('not ready yet'), findsOneWidget);
  });

  testWidgets('MOB-T63 the briefing is labelled', (tester) async {
    app.server.give('GET $path/briefing', {
      'contract_version': 1,
      'protections': ['The money is released in steps.'],
      'obligations': ['Report every month.'],
      'risks': <String>[],
      'deadlines': <Object>[],
      'scenarios': [
        {'if': 'You miss a date', 'then': 'The investor can ask for changes.'},
      ],
      'disclaimer': 'Not legal advice.',
    });
    await app.start(tester, user: founder, at: '$path/briefing');
    expect(find.text('• Report every month.'), findsOneWidget);
    expect(find.text('Not legal advice.'), findsOneWidget);
    expect(find.byType(AiLabel), findsOneWidget);
    expect(find.text('Risks'), findsNothing);
  });

  for (final (name, answer, shown) in [
    ('missing', accreditation(status: 'none', daysLeft: null), true),
    ('ends in 10 days', accreditation(daysLeft: 10), true),
    ('valid', accreditation(), false),
  ]) {
    testWidgets('MOB-T64 accreditation $name', (tester) async {
      app.server.give('GET /onboarding/accreditation', answer);
      await app.start(tester, user: investor);
      await tester.tapOn('Contracts');
      expect(find.textContaining('ccredit').evaluate().isNotEmpty, shown);
    });
  }

  testWidgets('MOB-T65 raising a dispute', (tester) async {
    app.server
      ..give(
        'GET $path/milestones',
        page([milestone(status: 'rejected', decided: const Duration(days: -2), reason: 'No.')]),
      )
      ..give('POST /disputes', <String, Object?>{});
    await open(tester, founder, mPath);
    await tester.tapOn('Raise a dispute');
    await tester.write('What happened?', 'The evidence was complete and correct.');
    await tester.tapOn('Raise the dispute');
    final sent = app.server.to('POST /disputes').single;
    expect(sent.key, isNotNull);
    expect(sent.json, {
      'subject_type': 'milestone',
      'subject_id': milestoneId,
      'reason': 'The evidence was complete and correct.',
      'evidence': <String>[],
    });
  });

  testWidgets('MOB-T65 a dispute after 15 days is not offered', (tester) async {
    app.server.give('GET $path/milestones', page([milestone(status: 'rejected', decided: const Duration(days: -15))]));
    await open(tester, founder, mPath);
    expect(find.text('Raise a dispute', skipOffstage: false), findsNothing);
  });

  testWidgets('MOB-T65 the dispute page shows the deadline and what it is', (tester) async {
    app.server.give('GET /disputes/$disputeId', dispute());
    await open(tester, investor, '/disputes/$disputeId');
    expect(find.text('Dispute decisions are platform decisions, not legal rulings.'), findsOneWidget);
    expect(find.textContaining('in 4 days'), findsOneWidget);
    expect(find.text('Refund'), findsOneWidget);
    expect(find.textContaining('cannot answer in the app yet', skipOffstage: false), findsOneWidget);
  });

  testWidgets('MOB-T67 on hold: the banner, and payments are off', (tester) async {
    app.server.on('GET $path', (_) => contract(onHold: true));
    await open(tester, investor, '$path?tab=payments');
    expect(find.text('This contract is on hold'), findsOneWidget);
    await tester.tapOn('Pay by bank transfer');
    expect(app.server.to('POST $path/phases/1/funding-instructions'), isEmpty);
  });

  testWidgets('a newer state on the channel reloads the contract, a repeat does not', (tester) async {
    await open(tester, founder);
    int loads() => app.server.to('GET $path').length;
    final before = loads();
    app.sockets.last('contract:$contractId').event('contract.state', {'status_version': 5});
    await settle(tester);
    expect(loads(), before);
    app.server.on('GET $path', (_) => contract(status: 'COMPLETED', version: 6));
    app.sockets.last('contract:$contractId').event('contract.state', {'status_version': 6});
    await settle(tester);
    expect(find.text('Completed'), findsOneWidget);
  });

  testWidgets('withdrawing needs a real reason and one key', (tester) async {
    app.server
      ..on('GET $path', (_) => contract(status: 'COOLING_OFF', coolingOff: const Duration(days: 2)))
      ..give('POST $path/withdraw', <String, Object?>{});
    await open(tester, investor);
    await tester.tapOn('Withdraw');
    await tester.write('Why do you withdraw?', 'My plans for this year have changed.');
    await tester.tapOn(find.widgetWithText(FilledButton, 'Withdraw'));
    final sent = app.server.to('POST $path/withdraw').single;
    expect((sent.json['reason'], sent.key != null), ('My plans for this year have changed.', true));
  });
}
