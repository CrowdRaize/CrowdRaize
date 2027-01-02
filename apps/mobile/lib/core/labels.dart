import 'format.dart';
import 'theme/theme.dart';

/// The words and colours of every status, the same as on the web (`constants.ts` of each feature there).
typedef Status = (String label, Tone tone);

Status _of(Map<String, Status> known, String value) => known[value] ?? (words(value), Tone.neutral);

Status dealStatus(String value) => _of(const {
  'open': ('Negotiating', Tone.warning),
  'summary_pending': ('Summary pending', Tone.info),
  'agreed': ('Agreed', Tone.good),
  'contracting': ('Contracting', Tone.info),
  'contracted': ('Contracted', Tone.good),
  'abandoned': ('Abandoned', Tone.neutral),
}, value);

Status contractStatus(String value) => _of(const {
  'DRAFT': ('Draft', Tone.neutral),
  'PENDING_SIGNATURES': ('Waiting for signatures', Tone.warning),
  'AWAITING_FUNDING': ('Awaiting funding', Tone.info),
  'PARTIALLY_FUNDED': ('Partially funded', Tone.info),
  'COOLING_OFF': ('Cooling-off', Tone.info),
  'ACTIVE': ('Active', Tone.good),
  'DISPUTED': ('Disputed', Tone.bad),
  'COMPLETED': ('Completed', Tone.good),
  'TERMINATED': ('Terminated', Tone.neutral),
}, value);

Status milestoneStatus(String value) => _of(const {
  'pending': ('Not started', Tone.neutral),
  'submitted': ('Waiting for review', Tone.info),
  'approved': ('Approved', Tone.good),
  'rejected': ('Changes requested', Tone.warning),
  'escalated': ('With CrowdRaise', Tone.info),
  'released': ('Released', Tone.good),
  'partially_released': ('Partly released', Tone.warning),
  'refunded': ('Refunded', Tone.neutral),
}, value);

Status phaseStatus(String value) => _of(const {
  'scheduled': ('Scheduled', Tone.neutral),
  'instructions_sent': ('Ready to pay', Tone.info),
  'paid': ('Paid', Tone.good),
  'overdue': ('Overdue', Tone.bad),
  'failed': ('Failed', Tone.bad),
  'cancelled': ('Cancelled', Tone.neutral),
  'refunded': ('Refunded', Tone.warning),
}, value);

Status payoutStatus(String value) => _of(const {
  'pending': ('Waiting', Tone.neutral),
  'sent': ('On its way', Tone.info),
  'paid': ('Paid', Tone.good),
  'failed': ('Failed', Tone.bad),
  'reversed': ('Returned', Tone.warning),
}, value);

Status disputeStatus(String value) => _of(const {
  'open': ('Open', Tone.warning),
  'awaiting_response': ('Waiting for a response', Tone.warning),
  'under_review': ('Under review', Tone.info),
  'awaiting_second_approval': ('Under review', Tone.info),
  'applying': ('Applying the decision', Tone.info),
  'resolved': ('Resolved', Tone.good),
  'rejected_out_of_window': ('Rejected: too late', Tone.neutral),
}, value);

Status health(String value) => _of(const {
  'on_track': ('On track', Tone.good),
  'at_risk': ('At risk', Tone.warning),
  'off_track': ('Off track', Tone.bad),
  'unknown': ('No data yet', Tone.neutral),
}, value);

const outcomes = {
  'full_release': 'Release the full amount',
  'partial_release': 'Release part of the amount',
  'refund': 'Refund',
  'extension': 'Extend the deadline',
  'continue': 'Continue the contract',
  'terminate': 'Terminate the contract',
};

const holdReasons = {
  'ai_review': 'an automated review',
  'admin': 'a CrowdRaise administrator',
  'suspension': 'an account suspension',
  'payout_challenge': 'a payout challenge',
};
