import '../../../core/api/json.dart';

extension type const Contract(Json json) {
  String get id => json.str('id');
  String get title => json.str('title');
  String get status => json.str('status');
  int get statusVersion => json.integer('status_version');
  bool get onHold => json.boolean('on_hold');
  String get holdSource => json.str('hold_source');
  String get currency => json.str('currency', 'USD');
  int? get amount => json.intOrNull('amount_minor');
  String get startup => json.obj('startup').str('name');
  String get otherName => json.obj('counterpart').str('full_name');
  DateTime? get updatedAt => json.date('updated_at');
  DateTime? get coolingOffEndsAt => json.obj('countdowns').date('cooling_off_ends_at');
  bool get hasOverdueMilestone => json.boolean('has_overdue_milestone');

  /// Only on the detail.
  Json? get openDispute => json.objOrNull('open_dispute');
  Json? get pendingTermination => json.objOrNull('pending_termination');
  String? get founderFeePct => json.obj('terms_snapshot').obj('fees').strOrNull('founder_pct');
  String? partyOf(String userId) => json.obj('founder').str('id') == userId
      ? 'founder'
      : json.obj('investor').str('id') == userId
      ? 'investor'
      : null;

  bool get hasEnded => status == 'COMPLETED' || status == 'TERMINATED';
  bool get isSigned => !const {'DRAFT', 'PENDING_SIGNATURES'}.contains(status);

  /// The server's own rules, so that a button only shows when it can work.
  bool canWithdraw(String? party) => party == 'investor' && status == 'COOLING_OFF' && openDispute == null;
  bool get canDispute => !hasEnded && isSigned && openDispute == null && status != 'DISPUTED';
  bool get milestonesLive => status == 'ACTIVE' && openDispute?.str('subject_type') != 'contract';
}

extension type const Phase(Json json) {
  int get seq => json.integer('seq');
  String get status => json.str('status');
  String get currency => json.str('currency', 'USD');
  int get amount => json.integer('amount_minor');
  int get fee => json.integer('investor_fee_minor');
  int get processingCost => json.integer('processing_cost_minor');
  int get due => json.integer('amount_due_minor');
  DateTime? get dueAt => json.date('due_at');
  DateTime? get opensAt => json.date('opens_at');
  String? get failureReason => json.strOrNull('failure_reason');
  String? get blockedReason => json.strOrNull('blocked_reason');

  bool get isPayable => const {'scheduled', 'instructions_sent', 'overdue', 'failed'}.contains(status);
  bool isOpen(DateTime now) => status != 'scheduled' || !(opensAt?.isAfter(now) ?? false);
}

extension type const Milestone(Json json) {
  String get id => json.str('id');
  int get seq => json.integer('seq');
  String get title => json.str('title');
  String get description => json.str('description');
  String get status => json.str('status');
  String get currency => json.str('currency', 'USD');
  int get amount => json.integer('release_amount_minor');
  int get released => json.integer('released_amount_minor');
  int get fee => json.integer('founder_fee_minor');
  int get net => json.integer('net_to_founder_minor');
  DateTime? get dueAt => json.date('due_at');
  DateTime? get reviewBy => json.date('review_deadline_at');
  DateTime? get decidedAt => json.date('decided_at');
  DateTime? get payoutHoldUntil => json.date('payout_hold_until');
  String get decisionReason => json.str('decision_reason');
  Json? get evidence => json.objOrNull('evidence');
  bool get isOverdue => json.boolean('is_overdue');
  Json? get release => json.objOrNull('release');

  bool get canSubmit => status == 'pending' || status == 'rejected';
  bool get canDecide => status == 'submitted';

  /// 14 days after the decision, or any time while an administrator has it (`milestones/dispute_subjects.py`).
  bool canDispute(DateTime now) =>
      status == 'escalated' ||
      (const {'approved', 'rejected', 'released', 'partially_released'}.contains(status) &&
          (decidedAt?.add(const Duration(days: 14)).isAfter(now) ?? false));
  bool get canDisputeRelease => release != null && !const {'pending', 'reversed'}.contains(release!.str('status'));
}

extension type const Dispute(Json json) {
  String get id => json.str('id');
  String get subject => json.str('subject_type');
  String get status => json.str('status');
  String get reason => json.str('reason');
  String get response => json.str('response');
  String get outcome => json.str('outcome');
  String get resolution => json.str('resolution_reason');
  String? get requestedOutcome => json.strOrNull('requested_outcome');
  String get raisedBy => json.str('raised_by_id');
  int get frozen => json.integer('frozen_amount_minor');
  String get currency => json.str('currency', 'USD');
  DateTime? get responseDueAt => json.date('response_due_at');
  DateTime? get decisionDueAt => json.date('decision_due_at');
  DateTime? get createdAt => json.date('created_at');
  List<String> get evidence => json.strings('evidence');
  List<String> get responseEvidence => json.strings('response_evidence');
}
