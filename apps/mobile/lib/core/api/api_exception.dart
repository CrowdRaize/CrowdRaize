import 'json.dart';

/// Every failed call. `code` is the server's error code, or `network_error` when nothing came back.
class ApiException implements Exception {
  const ApiException({
    required this.status,
    required this.code,
    required this.message,
    this.details = const {},
    this.requestId,
    this.retryAfter,
  });

  const ApiException.network([this.message = 'No connection to CrowdRaise. Check your internet and try again.'])
    : status = 0,
      code = 'network_error',
      details = const {},
      requestId = null,
      retryAfter = null;

  final int status;
  final String code;
  final String message;
  final Json details;
  final String? requestId;
  final int? retryAfter;

  bool get isNetwork => status == 0;

  /// The first message about a form field, from `details.fields`.
  String? fieldError(String field) {
    final messages = details.objOrNull('fields')?[field];
    return messages is List && messages.isNotEmpty ? '${messages.first}' : null;
  }

  String? get firstFieldError {
    for (final messages in (details.objOrNull('fields') ?? const {}).values) {
      if (messages is List && messages.isNotEmpty) return '${messages.first}';
    }
    return null;
  }

  @override
  String toString() => 'ApiException($status $code)';
}

const _texts = <String, String>{
  'account_not_active': 'Finish setting up your account to use this.',
  'admin_web_only': 'Admin accounts use the web Admin Panel.',
  'agent_busy': 'Your agent is already working on this deal. Wait for its answer.',
  'agent_daily_limit': "You have reached today's limit of agent runs. It resets tomorrow.",
  'ai_paused': 'AI features are paused right now. You can keep negotiating without them.',
  'ai_unavailable': 'The AI assistant is unavailable right now. Try again in a moment.',
  'already_signed': 'Your signature is already recorded.',
  'accreditation_required': 'You need a current accredited-investor verification first. You can start it on the web.',
  'cannot_respond_own_offer': 'Wait for the other party to respond to your offer.',
  'contract_not_active': 'The contract is not active, so its milestones cannot change right now.',
  'contract_on_hold': 'This contract is on hold, so nothing can change right now. CrowdRaise will update you.',
  'country_not_supported': 'This is not available in your country yet.',
  'country_required': 'Add your country to your profile first. You can do this on the web.',
  'deal_locked': 'Terms can no longer be changed on this deal.',
  'deal_read_only': 'This deal was abandoned and is read-only.',
  'dispute_already_open': 'A dispute is already open on this contract.',
  'dispute_open': 'This contract has an open dispute, so its milestones are paused.',
  'dispute_window_closed': 'The time to raise this dispute has passed.',
  'duplicate_offer': 'The same offer is already waiting for an answer.',
  'file_not_ready': 'A file is still being checked. Try again in a moment.',
  'forbidden_role': 'You are not allowed to do this here.',
  'held_payment_missing': 'The account for this contract is still being set up. Try again in a few minutes.',
  'held_payments_disabled': 'Payments are not switched on yet. Nothing was charged.',
  'illegal_transition': 'This is not possible in the current state.',
  'internal_error': 'Something went wrong on our side. Try again.',
  'invalid_credentials': 'Email or password is incorrect.',
  'invalid_status_transition': 'This was changed somewhere else. You now see its current state.',
  'milestone_escalated': 'The review time ran out. A CrowdRaise administrator is now deciding this milestone.',
  'not_awaiting_signature': 'This contract is not waiting for signatures.',
  'not_found': 'This was not found, or you do not have access to it.',
  'offer_not_pending': 'This offer has already been answered.',
  'output_not_actionable': 'Only a suggestion can be used.',
  'review_pending': 'The final review is still running. Try again in a moment.',
  'startup_not_open': 'This startup is not open for new deals.',
  'state_required': 'Add your state to your profile first. You can do this on the web.',
  'summary_invalid': 'Both parties must agree on every required term first.',
  'term_not_in_template': 'This term is not part of the contract template for this deal.',
  'version_conflict': 'The other party changed this. You now see the latest version.',
};

/// Codes whose answer names a form field that says more than our own text.
const _fieldCodes = {'validation_error', 'term_invalid', 'invalid_offer'};

/// One clear sentence for any failure. An unknown code shows the server's own message.
String errorText(Object error) {
  if (error is! ApiException) return error is UserMessage ? error.text : 'Something went wrong. Try again.';
  if (error.code == 'rate_limited') {
    final wait = error.retryAfter;
    if (wait == null) return 'Too many requests. Wait a moment and try again.';
    return 'Too many requests. Try again in ${wait >= 120 ? '${(wait / 60).ceil()} minutes' : '$wait seconds'}.';
  }
  if (_fieldCodes.contains(error.code)) return error.firstFieldError ?? error.message;
  return _texts[error.code] ?? error.message;
}

/// A failure found in the app itself, with a text for the user.
class UserMessage implements Exception {
  const UserMessage(this.text);
  final String text;
  @override
  String toString() => text;
}
