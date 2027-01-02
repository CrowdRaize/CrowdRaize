import 'dart:async';

import 'package:crowdraise_mobile/core/widgets/widgets.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/answers.dart';
import '../../support/fakes.dart';

void main() {
  const path = '/deals/$dealId';
  late Harness app;

  setUp(() {
    app = Harness();
    app.server
      ..on('GET $path', (_) => deal())
      ..on('GET $path/messages', (_) => messages([for (var i = 1; i <= 5; i++) message(i)], latest: 5))
      ..give('POST $path/read', null)
      ..give('GET $path/terms', {'terms': <Object>[]})
      ..give('GET $path/terms/allowed', {
        'allowed_term_keys': ['equity_pct', 'board_seat'],
      })
      ..give('GET $path/offers', {'offers': <Object>[]})
      ..give('GET $path/agent/outputs', page([]));
  });

  Future<void> open(WidgetTester tester) => app.start(tester, user: founder, at: path);
  FakeSocket room() => app.sockets.last('room:$dealId');
  double y(WidgetTester tester, String text) => tester.getTopLeft(find.text(text)).dy;

  testWidgets('MOB-T49 opens the shared channel and only the own private one', (tester) async {
    await open(tester);
    expect(app.sockets.all.map((s) => s.channel).where((c) => c.startsWith('room')).toSet(), {
      'room:$dealId',
      'room:$dealId:party:founder',
    });
    expect(app.server.to('POST $path/read').last.json, {'seq': 5});
  });

  testWidgets('MOB-T45 loads 6 to 8 before it shows 9', (tester) async {
    await open(tester);
    final gate = Completer<void>();
    app.server.on('GET $path/messages', (call) async {
      await gate.future;
      return messages([for (var i = 6; i <= 9; i++) message(i)], latest: 9);
    });
    room().event('message.new', {'message': message(9)});
    await settle(tester);
    expect(find.text('Message 9'), findsNothing);
    gate.complete();
    await settle(tester);
    expect(app.server.to('GET $path/messages').last.query, {'after_seq': 5});
    expect(y(tester, 'Message 8'), lessThan(y(tester, 'Message 9')));
  });

  testWidgets('MOB-T46 after a lost connection all missed pages come in order', (tester) async {
    await open(tester);
    app.server.on('GET $path/messages', (call) {
      final after = call.query['after_seq']! as int;
      return messages([for (var i = after + 1; i <= 35 && i <= after + 20; i++) message(i)], latest: 35);
    });
    room().drop();
    await tester.pump(const Duration(seconds: 2));
    await settle(tester);
    expect([for (final call in app.server.to('GET $path/messages').skip(1)) call.query['after_seq']], [5, 25]);
    expect(find.text('Message 35'), findsOneWidget);
    expect(app.server.to('POST $path/read').last.json, {'seq': 35});
  });

  testWidgets('MOB-T42 scrolling up loads older pages', (tester) async {
    app.server.on('GET $path/messages', (call) {
      final before = call.query['before_seq'] as int?;
      return before == null
          ? messages([for (var i = 21; i <= 40; i++) message(i)], latest: 40, before: true)
          : messages([for (var i = 1; i < before; i++) message(i)], latest: 40);
    });
    await open(tester);
    await tester.drag(find.byType(ListView).last, const Offset(0, 1500));
    await settle(tester);
    await tester.drag(find.byType(ListView).last, const Offset(0, 3000));
    await settle(tester);
    expect(app.server.to('GET $path/messages').last.query, {'before_seq': 21});
    expect(find.text('Message 1'), findsOneWidget);
  });

  testWidgets('MOB-T47 a failed message is sent again with the same id and shown once', (tester) async {
    await open(tester);
    app.server.on('POST $path/messages', (_) => throw const NoNetwork());
    await tester.write('Message', 'Hello there');
    await tester.tapOn(find.byTooltip('Send'));
    expect(find.text('Not sent. Try again'), findsOneWidget);
    app.server.on('POST $path/messages', (call) {
      final saved = message(6, from: 'founder', body: 'Hello there', clientId: call.json['client_id']! as String);
      room().event('message.new', {'message': saved}); // MOB-T43: the same message from both sides
      return saved;
    });
    await tester.tapOn('Not sent. Try again');
    final sent = app.server.to('POST $path/messages');
    expect(sent, hasLength(2));
    expect(sent[0].json['client_id'], sent[1].json['client_id']);
    expect(find.text('Hello there'), findsOneWidget);
    expect(find.textContaining('Not sent'), findsNothing);
  });

  testWidgets('a message that the server refuses says why', (tester) async {
    await open(tester);
    app.server.on('POST $path/messages', (_) => Answer.error(409, 'deal_read_only'));
    await tester.write('Message', 'Hello');
    await tester.tapOn(find.byTooltip('Send'));
    expect(find.textContaining('read-only'), findsOneWidget);
  });

  testWidgets('MOB-T48 "Use" fills the message field and sends nothing', (tester) async {
    app.server
      ..give(
        'GET $path/agent/outputs',
        page([
          {
            'id': 'o1',
            'kind': 'suggestion',
            'status': 'new',
            'content': {'text': 'Ask for 8 percent.', 'rationale': 'Similar deals.'},
            'created_at': iso(Duration.zero),
          },
        ]),
      )
      ..give('POST $path/agent/outputs/o1/use', {'text': 'Ask for 8 percent.'});
    await open(tester);
    await tester.tapOn('Agent');
    expect(find.byType(AiLabel), findsOneWidget);
    expect(find.text(AiInfoDisclaimer.text), findsOneWidget);
    await tester.tapOn('Use');
    await tester.pump(const Duration(seconds: 1));
    final field = tester.widget<TextField>(find.widgetWithText(TextField, 'Message'));
    expect(field.controller!.text, 'Ask for 8 percent.');
    expect(app.server.to('POST $path/messages'), isEmpty);
  });

  testWidgets('MOB-T50 the agree dialog closes when the other party changes the term', (tester) async {
    app.server.give('GET $path/terms', {
      'terms': [term('equity_pct', 'Equity offered', '7.50', investor: true)],
    });
    await open(tester);
    await tester.tapOn('Terms');
    await tester.tapOn('Agree');
    expect(find.text('Agree to Equity offered?'), findsOneWidget);
    app.server.give('GET $path/terms', {
      'terms': [term('equity_pct', 'Equity offered', '9.00', version: 2, investor: true)],
    });
    room().event('term.updated');
    await settle(tester);
    await tester.pump(const Duration(seconds: 1));
    expect(find.text('Agree to Equity offered?'), findsNothing);
    expect(find.textContaining('was just changed'), findsOneWidget);
    expect(find.text('9.00%'), findsOneWidget);
    expect(app.server.to('POST $path/terms/equity_pct/agree'), isEmpty);
  });

  testWidgets('agreeing sends the version that was read', (tester) async {
    app.server
      ..give('GET $path/terms', {
        'terms': [term('equity_pct', 'Equity offered', '7.50', version: 3, investor: true)],
      })
      ..give('POST $path/terms/equity_pct/agree', <String, Object?>{});
    await open(tester);
    await tester.tapOn('Terms');
    await tester.tapOn('Agree');
    await tester.tapOn('Agree');
    expect(app.server.to('POST $path/terms/equity_pct/agree').single.json, {'version': 3});
  });

  testWidgets('proposing a term', (tester) async {
    app.server.give('POST $path/terms', <String, Object?>{});
    await open(tester);
    await tester.tapOn('Terms');
    await tester.tapOn('Propose a term');
    await tester.tapOn('Equity offered');
    await tester.write('Equity offered', '12.5');
    await tester.tapOn('Propose');
    expect(app.server.to('POST $path/terms').single.json, {'key': 'equity_pct', 'value': '12.5'});
  });

  testWidgets('MOB-T51 a removed message, and the same one restored', (tester) async {
    await open(tester);
    room().event('message.hidden', {'seq': 3});
    await settle(tester);
    expect(find.text('Message 3'), findsNothing);
    expect(find.text('Message removed'), findsOneWidget);
    room().event('message.restored', {'message': message(3)});
    await settle(tester);
    expect(find.text('Message 3'), findsOneWidget);
  });

  testWidgets('MOB-T52 a closed deal is read-only, and nothing is sent offline', (tester) async {
    await open(tester);
    app.goOffline();
    await settle(tester);
    expect(tester.widget<IconButton>(find.widgetWithIcon(IconButton, Icons.send)).onPressed, isNull);
    app.goOnline();
    app.server.on('GET $path', (_) => deal(status: 'abandoned'));
    room().event('deal.updated');
    await settle(tester);
    expect(find.textContaining('You can only read it'), findsOneWidget);
    expect(find.byTooltip('Send'), findsNothing);
  });

  testWidgets('MOB-T53 nothing of the room is stored on the phone', (tester) async {
    await open(tester);
    expect('${app.cache.saved?.data}', isNot(contains('Message 1')));
    expect([for (final key in app.prefs.getKeys()) '${app.prefs.get(key)}'].join(), isNot(contains('Message 1')));
  });
}
