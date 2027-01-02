import 'package:crowdraise_mobile/core/api/json.dart';

/// Answers in the shape of the real API. Dates are relative to now, so countdowns stay true.
const founderId = '11111111-1111-4111-8111-111111111111';
const investorId = '22222222-2222-4222-8222-222222222222';
const engineerId = '33333333-3333-4333-8333-333333333333';
const dealId = '44444444-4444-4444-8444-444444444444';
const contractId = '55555555-5555-4555-8555-555555555555';
const milestoneId = '66666666-6666-4666-8666-666666666666';
const disputeId = '77777777-7777-4777-8777-777777777777';

String iso(Duration fromNow) => DateTime.now().toUtc().add(fromNow).toIso8601String();
Json page(List<Json> rows, [String? next]) => {'results': rows, 'next_cursor': next};

Json person(String role, {String status = 'active', String? next, String? id}) => {
  'id': id ?? {'founder': founderId, 'investor': investorId}[role] ?? engineerId,
  'email': '$role@example.com',
  'full_name': role.isEmpty ? 'New Person' : 'Test ${role[0].toUpperCase()}${role.substring(1)}',
  'role': role,
  'status': status,
  'next_step': next,
  'has_password': true,
};

final founder = person('founder');
final investor = person('investor');

var _session = 0;
Json sessionFor(Json user) {
  _session++;
  return {'access_token': 'access-$_session', 'refresh_token': 'refresh-$_session', 'user': user};
}

const Json mobileConfig = {
  'update': 'none',
  'latest_version': '1.2.3',
  'store_url': 'https://play.google.com/store/apps/details?id=com.crowdraise.app',
  'web_url': 'https://app.crowdraise.test',
  'link_hosts': ['.stripe.com', '.boldsign.com', 'app.crowdraise.test', 'files.crowdraise.test'],
  'feature_flags': <String, Object?>{},
};

Json accreditation({String status = 'verified', int? daysLeft = 200}) => {
  'status': status,
  'expires_at': iso(Duration(days: daysLeft ?? 0)),
  'days_left': daysLeft,
};

final Json founderDashboard = {
  'metrics': {
    'total_raised': {'USD': 25000000},
    'held_balance': {'USD': 18000000},
    'released': {'USD': 7000000},
    'fees_deducted': {'USD': 70000},
    'refunded': <String, Object?>{},
    'deals': {'open': 2, 'summary_pending': 1, 'agreed': 0, 'contracting': 3},
  },
  'milestones_timeline': [
    {
      'id': milestoneId,
      'contract_id': contractId,
      'title': 'Beta launch',
      'status': 'pending',
      'due_at': iso(const Duration(days: 3, hours: 1)),
      'release_amount_minor': 5000000,
      'currency': 'USD',
      'overdue': false,
    },
  ],
  'startups': [
    {
      'name': 'Solar Roofs',
      'status': 'published',
      'currency': 'USD',
      'funding_ask_minor': 50000000,
      'raised_minor': 25000000,
      'held_minor': 18000000,
      'funding_progress_pct': '50.00',
      'offers_total': 4,
      'round': {'days_remaining': 21},
    },
  ],
  'contracts': [
    {
      'id': contractId,
      'status': 'ACTIVE',
      'on_hold': false,
      'amount_minor': 25000000,
      'held_minor': 18000000,
      'currency': 'USD',
      'startup': {'name': 'Solar Roofs'},
      'investor': {'full_name': 'Test Investor'},
      'current_milestone': {'title': 'Beta launch', 'due_at': iso(const Duration(days: 3))},
    },
  ],
  'activity': [
    {'text': 'Milestone 1 was released', 'at': iso(const Duration(hours: -2))},
  ],
};

final Json investorDashboard = {
  'metrics': {
    'deployed': {'USD': 12500000},
    'held_balance': {'USD': 9000000},
    'released': {'USD': 3500000},
    'total_returns': {'USD': 125050},
    'fees_paid': {'USD': 250000},
    'roi_pct': {'USD': '1.00'},
    'startups_count': 2,
    'awaiting_my_review': 1,
    'deals': {'open': 1, 'summary_pending': 0, 'agreed': 0, 'contracting': 1},
  },
  'portfolio_health': {'worst': 'at_risk'},
  'investments': [
    {
      'contract_id': contractId,
      'status': 'ACTIVE',
      'on_hold': true,
      'indicator': 'at_risk',
      'amount_minor': 12500000,
      'held_minor': 9000000,
      'currency': 'USD',
      'startup': {'name': 'Solar Roofs'},
      'next_deadline': {'kind': 'phase', 'seq': 2, 'due_at': iso(const Duration(days: 2, hours: 1)), 'overdue': false},
      'next_milestone': {'title': 'Beta launch', 'due_at': iso(const Duration(days: 3))},
    },
  ],
};

Json deal({String party = 'founder', String status = 'open', String? contract}) => {
  'id': dealId,
  'status': status,
  'my_party': party,
  'startup': {'id': 's', 'name': 'Solar Roofs'},
  'counterpart': {'id': 'c', 'full_name': party == 'founder' ? 'Test Investor' : 'Test Founder'},
  'unread_count': 0,
  'contract_id': contract,
  'updated_at': iso(const Duration(minutes: -5)),
};

Json message(int seq, {String from = 'investor', String? body, String? clientId, bool hidden = false}) => {
  'seq': seq,
  'sender_kind': from,
  'body': hidden ? null : body ?? 'Message $seq',
  'hidden': hidden,
  'client_id': clientId,
  'created_at': iso(Duration(minutes: seq - 600)),
};

Json messages(List<Json> rows, {required int latest, bool before = false}) => {
  'results': rows,
  'latest_seq': latest,
  'has_more_before': before,
};

Json term(String key, String label, Object? value, {int version = 1, bool founder = false, bool investor = false}) => {
  'key': key,
  'label': label,
  'value': value,
  'version': version,
  'founder_agreed': founder,
  'investor_agreed': investor,
};

Json contract({String status = 'ACTIVE', bool onHold = false, int version = 5, Json? dispute, Duration? coolingOff}) =>
    {
      'id': contractId,
      'deal_id': dealId,
      'title': 'Investment in Solar Roofs',
      'status': status,
      'status_version': version,
      'on_hold': onHold,
      'hold_source': onHold ? 'admin' : null,
      'currency': 'USD',
      'amount_minor': 10000000,
      'startup': {'id': 's', 'name': 'Solar Roofs'},
      'founder': {'id': founderId, 'full_name': 'Test Founder'},
      'investor': {'id': investorId, 'full_name': 'Test Investor'},
      'counterpart': {'id': 'c', 'full_name': 'The Other', 'role': 'investor'},
      'countdowns': {'cooling_off_ends_at': coolingOff == null ? null : iso(coolingOff)},
      'terms_snapshot': {
        'fees': {'investor_pct': '2.00', 'founder_pct': '1.00'},
      },
      'open_dispute': dispute,
      'pending_termination': null,
      'has_overdue_milestone': false,
      'updated_at': iso(const Duration(hours: -1)),
    };

Json phase({int seq = 1, String status = 'instructions_sent', String? blocked}) => {
  'seq': seq,
  'amount_minor': 10000000,
  'investor_fee_minor': 200000,
  'processing_cost_minor': 500,
  'amount_due_minor': 10200500,
  'currency': 'USD',
  'due_at': iso(const Duration(days: 5)),
  'opens_at': iso(const Duration(days: -1)),
  'status': status,
  'paid_at': null,
  'failure_reason': null,
  'blocked_reason': blocked,
};

Json milestone({String status = 'submitted', Json? release, Json? evidence, Duration? decided, String reason = ''}) => {
  'id': milestoneId,
  'seq': 1,
  'title': 'Beta launch',
  'description': 'The app is live for 100 users.',
  'status': status,
  'currency': 'USD',
  'release_amount_minor': 5000000,
  'released_amount_minor': 0,
  'founder_fee_minor': 50000,
  'net_to_founder_minor': 4950000,
  'due_at': iso(const Duration(days: 3)),
  'review_deadline_at': iso(const Duration(days: 6, hours: 1)),
  'decided_at': decided == null ? null : iso(decided),
  'decision_reason': reason,
  'evidence': evidence,
  'is_overdue': false,
  'release': release,
  'payout_hold_until': null,
};

Json dispute({String raisedBy = founderId, String status = 'open', List<String> evidence = const []}) => {
  'id': disputeId,
  'subject_type': 'milestone',
  'subject_id': milestoneId,
  'contract_id': contractId,
  'kind': 'standard',
  'status': status,
  'raised_by_id': raisedBy,
  'requested_outcome': 'refund',
  'reason': 'The evidence does not show the launch.',
  'evidence': evidence,
  'response': '',
  'response_evidence': <String>[],
  'response_due_at': iso(const Duration(days: 4, hours: 1)),
  'decision_due_at': iso(const Duration(days: 14)),
  'frozen_amount_minor': 5000000,
  'currency': 'USD',
  'outcome': '',
  'outcome_amounts': <String, Object?>{},
  'resolution_reason': '',
  'created_at': iso(const Duration(days: -1)),
};
