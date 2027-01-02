import 'package:crowdraise_mobile/features/deals/application/message_store.dart';
import 'package:crowdraise_mobile/features/deals/application/terms.dart';
import 'package:flutter_test/flutter_test.dart';

import '../../support/answers.dart';

void main() {
  Message m(int seq, {bool hidden = false}) => Message(message(seq, hidden: hidden));
  MessageStore store(int from, int to) => MessageStore()..start([for (var i = from; i <= to; i++) m(i)], to);
  List<int> shown(MessageStore s) => [for (final row in s.visible) row.seq];

  test('MOB-T43 a message that comes twice is shown once', () {
    final s = store(1, 3);
    expect(s.add(m(4)), isFalse);
    expect(s.add(m(4)), isFalse);
    expect(shown(s), [1, 2, 3, 4]);
  });

  test('MOB-T44 5, 7, 6 is shown as 5, 6, 7', () {
    final s = store(4, 5);
    expect(s.add(m(7)), isTrue);
    expect(shown(s), [4, 5], reason: '7 waits for 6');
    expect(s.add(m(6)), isFalse);
    expect(shown(s), [4, 5, 6, 7]);
  });

  test('MOB-T42 older pages join without a repeat', () {
    final s = store(10, 12)..addOlder([m(8), m(9), m(10)]);
    expect(shown(s), [8, 9, 10, 11, 12]);
    expect(s.hasOlder, isTrue);
  });

  test('MOB-T51 a late copy does not bring a removed message back', () {
    final s = store(1, 2)
      ..hide(2)
      ..add(m(2));
    expect(s.visible.last.hidden, isTrue);
    s.restore(m(2));
    expect(s.visible.last.body, 'Message 2');
  });

  test('an empty room and a room whose page is empty', () {
    final s = MessageStore()..start([], 0);
    expect(s.visible, isEmpty);
    expect(s.add(m(1)), isFalse);
    expect(shown(s), [1]);
  });

  test('terms are typed as the API takes them', () {
    expect(parseTerm('investment_amount', '100,000'), 10000000);
    expect(parseTerm('equity_pct', '7.5'), '7.5');
    expect(parseTerm('equity_pct', '7.555'), isNull);
    expect(parseTerm('board_seat', 'false'), false);
    expect(parseTerm('governing_law', 'de'), 'DE');
    expect(parseTerm('cooling_off_days', '14'), 14);
    expect(parseTerm('milestones', 'x'), isNull);
    expect(termText('investment_amount', 10000000), r'$100,000.00');
    expect(termInput('investment_amount', 10000050), '100,000.50');
  });
}
