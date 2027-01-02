import '../../../core/api/json.dart';
import '../application/message_store.dart';

extension type const Deal(Json json) {
  String get id => json.str('id');
  String get status => json.str('status');
  String get myParty => json.str('my_party');
  String get startup => json.obj('startup').str('name');
  String get otherName => json.obj('counterpart').str('full_name');
  int get unread => json.integer('unread_count');
  String? get contractId => json.strOrNull('contract_id');
  String? get lastMessage => json.objOrNull('last_message')?.strOrNull('preview');
  DateTime? get updatedAt => json.date('updated_at');
  bool get hasSummary => json['has_summary'] != false;

  bool get isReadOnly => status == 'abandoned';
  bool get termsLocked => status != 'open' && status != 'summary_pending';
}

extension type const Term(Json json) {
  String get key => json.str('key');
  String get label => json.str('label');
  Object? get value => json['value'];
  int get version => json.integer('version');
  bool get founderAgreed => json.boolean('founder_agreed');
  bool get investorAgreed => json.boolean('investor_agreed');
  bool agreedBy(String party) => party == 'founder' ? founderAgreed : investorAgreed;
}

extension type const Offer(Json json) {
  String get id => json.str('id');
  String get proposedBy => json.str('proposed_by');
  int get amount => json.integer('investment_amount_minor');
  String get currency => json.str('currency');
  String get equity => json.str('equity_pct');
  String get note => json.str('note');
  String get status => json.str('status');
  DateTime? get createdAt => json.date('created_at');
}

/// Something that the user's own agent wrote. The other party never sees it.
extension type const AgentOutput(Json json) {
  String get id => json.str('id');
  String get kind => json.str('kind');
  String get status => json.str('status');
  String get text => _content.strOrNull('text') ?? _content.str('reason');
  String get rationale => _content.str('rationale');
  DateTime? get createdAt => json.date('created_at');
  Json get _content => json.obj('content');
}

extension type const DealSummary(Json json) {
  int get version => json.integer('version');
  String get status => json.str('status');
  Json get terms => json.obj('terms');
  Json? get fees => json.objOrNull('fees');
  bool get founderConfirmed => json.boolean('founder_confirmed');
  bool get investorConfirmed => json.boolean('investor_confirmed');
  bool get myConfirmed => json.boolean('my_confirmed');
  String get reviewStatus => json.str('review_status');
  List<Json> get findings => json.list('review_findings');
  bool get aiGenerated => json.boolean('ai_generated');
}

typedef MessagePage = ({List<Message> rows, int latest, bool hasOlder});
