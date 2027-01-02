import 'package:intl/intl.dart';

/// Integer minor units to text, without ever using a fraction.
String money(int minor, [String currency = 'USD']) {
  final value = minor.abs();
  final whole = NumberFormat('#,##0', 'en_US').format(value ~/ 100);
  final text = '$whole.${(value % 100).toString().padLeft(2, '0')}';
  final sign = minor < 0 ? '-' : '';
  return currency == 'USD' ? '$sign\$$text' : '$sign$text $currency';
}

/// A money map (currency to minor units), as the dashboards send it.
String moneyMap(Map<String, Object?> amounts) =>
    amounts.isEmpty ? money(0) : amounts.entries.map((e) => money(e.value as int? ?? 0, e.key)).join(' + ');

/// Typed dollars to cents, or null when it isn't an amount.
int? parseMoney(String text) {
  final match = RegExp(r'^\$?(\d{1,3}(?:,\d{3})+|\d{1,12})(?:\.(\d{1,2}))?$').firstMatch(text.trim());
  if (match == null) return null;
  return int.parse(match[1]!.replaceAll(',', '')) * 100 + int.parse((match[2] ?? '').padRight(2, '0'));
}

String day(DateTime? date) => date == null ? 'No date' : DateFormat.yMMMd().format(date);
String moment(DateTime? date) => date == null ? '' : DateFormat.yMMMd().add_jm().format(date);
String clock(DateTime date) => DateFormat.jm().format(date);

/// "in 3 days", "in 5 hours", "2 days ago".
String countdown(DateTime due, DateTime now) {
  final left = due.difference(now);
  final size = left.abs();
  final text = size.inDays >= 1
      ? _count(size.inDays, 'day')
      : size.inHours >= 1
      ? _count(size.inHours, 'hour')
      : _count(size.inMinutes, 'minute');
  return left.isNegative ? '$text ago' : 'in $text';
}

String _count(int n, String unit) => '$n $unit${n == 1 ? '' : 's'}';

/// "phase_due" to "Phase due", for values without their own label.
String words(String value) {
  final text = value.toLowerCase().replaceAll(RegExp(r'[_.]'), ' ');
  return text.isEmpty ? text : text[0].toUpperCase() + text.substring(1);
}
