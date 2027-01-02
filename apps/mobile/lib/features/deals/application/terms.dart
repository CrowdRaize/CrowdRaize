import '../../../core/format.dart';

enum TermKind { choice, money, percent, whole, yesNo, text, state, rows }

/// How each term is typed (`deals/terms.py`, TERM_SPECS). Terms with several rows are edited on the web.
const _kinds = <String, TermKind>{
  'instrument': TermKind.choice,
  'investment_amount': TermKind.money,
  'currency': TermKind.choice,
  'pre_money_valuation': TermKind.money,
  'equity_pct': TermKind.percent,
  'valuation_cap': TermKind.money,
  'discount_pct': TermKind.percent,
  'profit_share_pct': TermKind.percent,
  'funding_mode': TermKind.choice,
  'funding_phases': TermKind.rows,
  'milestones': TermKind.rows,
  'distribution_frequency': TermKind.choice,
  'distribution_ratio_pct': TermKind.percent,
  'board_seat': TermKind.yesNo,
  'information_rights': TermKind.yesNo,
  'pro_rata_rights': TermKind.yesNo,
  'liquidation_preference': TermKind.percent,
  'vesting': TermKind.text,
  'cooling_off_days': TermKind.whole,
  'governing_law': TermKind.state,
  'other_terms': TermKind.rows,
};

const termLabels = <String, String>{
  'instrument': 'Instrument',
  'investment_amount': 'Investment amount',
  'currency': 'Currency',
  'pre_money_valuation': 'Pre-money valuation',
  'equity_pct': 'Equity offered',
  'valuation_cap': 'Valuation cap',
  'discount_pct': 'Discount',
  'profit_share_pct': 'Profit share',
  'funding_mode': 'Funding mode',
  'funding_phases': 'Funding phases',
  'milestones': 'Milestones',
  'distribution_frequency': 'Distribution frequency',
  'distribution_ratio_pct': 'Distribution ratio',
  'board_seat': 'Board seat',
  'information_rights': 'Information rights',
  'pro_rata_rights': 'Pro rata rights',
  'liquidation_preference': 'Liquidation preference',
  'vesting': 'Vesting',
  'cooling_off_days': 'Cooling-off period (days)',
  'governing_law': 'Governing law',
  'other_terms': 'Other terms',
};

const _choices = <String, Map<String, String>>{
  'instrument': {
    'equity': 'Equity',
    'safe': 'SAFE',
    'convertible_note': 'Convertible note',
    'revenue_share': 'Revenue share',
  },
  'currency': {'USD': 'USD'},
  'funding_mode': {'lump_sum': 'Lump sum', 'phased': 'Phased'},
  'distribution_frequency': {'monthly': 'Monthly', 'quarterly': 'Quarterly', 'annually': 'Annually'},
};

TermKind kindOf(String key) => _kinds[key] ?? TermKind.text;
String termLabel(String key) => termLabels[key] ?? words(key);

/// The values to choose from, for choices and yes-or-no terms.
Map<String, String>? optionsOf(String key) =>
    kindOf(key) == TermKind.yesNo ? const {'true': 'Yes', 'false': 'No'} : _choices[key];

String termText(String key, Object? value) {
  if (value == null) return 'Not set';
  return switch (kindOf(key)) {
    TermKind.money when value is int => money(value),
    TermKind.percent => '$value%',
    TermKind.yesNo => value == true ? 'Yes' : 'No',
    TermKind.choice => _choices[key]?['$value'] ?? '$value',
    TermKind.whole => '$value',
    TermKind.rows when value is List => '${value.length} ${value.length == 1 ? 'entry' : 'entries'}',
    _ => '$value',
  };
}

/// What was typed, as the API takes it; null while it isn't valid.
Object? parseTerm(String key, String typed) {
  final text = typed.trim();
  return switch (kindOf(key)) {
    TermKind.money => parseMoney(text),
    TermKind.percent => RegExp(r'^\d{1,3}(\.\d{1,2})?$').hasMatch(text) ? text : null,
    TermKind.whole => RegExp(r'^\d{1,6}$').hasMatch(text) ? int.parse(text) : null,
    TermKind.yesNo => switch (text) {
      'true' => true,
      'false' => false,
      _ => null,
    },
    TermKind.state => RegExp(r'^[A-Za-z]{2}$').hasMatch(text) ? text.toUpperCase() : null,
    TermKind.choice || TermKind.text => text.isEmpty ? null : text,
    TermKind.rows => null,
  };
}

/// What the field shows when a term is changed.
String termInput(String key, Object? value) => switch (value) {
  null => '',
  final int amount when kindOf(key) == TermKind.money => money(amount).substring(1),
  _ => '$value',
};
