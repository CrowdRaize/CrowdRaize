import '../../../core/api/api_client.dart';
import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import '../application/message_store.dart';
import 'deal_models.dart';

/// `deals/api/urls.py`.
class DealRepository {
  DealRepository(this._api, this.id);
  final ApiClient _api;
  final String id;

  String get _path => '/deals/$id';

  Future<Deal> deal() async => Deal(asJson(await _api.get(_path)));

  Future<MessagePage> messages({int? after, int? before}) async {
    final body = asJson(await _api.get('$_path/messages', query: {'after_seq': after, 'before_seq': before}));
    return (
      rows: [for (final row in body.list('results')) Message(row)],
      latest: body.integer('latest_seq'),
      hasOlder: body.boolean('has_more_before'),
    );
  }

  Future<Message> send(Outgoing message) async =>
      Message(asJson(await _api.post('$_path/messages', body: {'body': message.body, 'client_id': message.clientId})));
  Future<void> read(int seq) => _api.post('$_path/read', body: {'seq': seq});

  Future<List<Term>> terms() async => [
    for (final row in asJson(await _api.get('$_path/terms')).list('terms')) Term(row),
  ];
  Future<List<String>> allowedTerms() async =>
      asJson(await _api.get('$_path/terms/allowed')).strings('allowed_term_keys');
  Future<void> propose(String key, Object? value, {int? baseVersion}) =>
      _api.post('$_path/terms', body: {'key': key, 'value': value, 'base_version': ?baseVersion});
  Future<void> agree(Term term) => _api.post('$_path/terms/${term.key}/agree', body: {'version': term.version});

  Future<List<Offer>> offers() async => [
    for (final row in asJson(await _api.get('$_path/offers')).list('offers')) Offer(row),
  ];
  Future<void> respond(Offer offer, {required bool accept, String reason = ''}) => _api.post(
    '$_path/offers/${offer.id}/respond',
    body: accept ? {'action': 'accept'} : {'action': 'reject', 'rejection_reason': reason},
  );

  Future<List<AgentOutput>> agentOutputs() async => [
    for (final row in asPage(await _api.get('$_path/agent/outputs')).rows) AgentOutput(row),
  ];
  Future<void> ask(String question) =>
      _api.post('$_path/agent', body: question.isEmpty ? const <String, Object?>{} : {'focus': question});
  Future<String> useOutput(AgentOutput output) async =>
      asJson(await _api.post('$_path/agent/outputs/${output.id}/use')).str('text');
  Future<void> dismissOutput(AgentOutput output) => _api.post('$_path/agent/outputs/${output.id}/dismiss');

  /// Null until somebody has written one.
  Future<DealSummary?> summary() async {
    try {
      return DealSummary(asJson(await _api.get('$_path/summary')));
    } on ApiException catch (error) {
      if (error.status == 404) return null;
      rethrow;
    }
  }

  /// Writes the agreed terms down. Both parties then confirm the same version.
  Future<void> createSummary() => _api.post('$_path/summary');
  Future<void> confirm(DealSummary summary) => _api.post('$_path/summary/${summary.version}/confirm');
  Future<void> requestChanges(DealSummary summary, String message) =>
      _api.post('$_path/summary/${summary.version}/request-changes', body: {'message': message});
}
