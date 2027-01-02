import '../../../core/api/api_client.dart';
import '../../../core/api/api_exception.dart';
import '../../../core/api/json.dart';
import 'contract_models.dart';

/// The contract routes of CNTR, FUND, MILE, LEGAL and disputes. Everything that moves money or can't be undone takes
/// the [ActionKey] of its dialog.
class ContractRepository {
  ContractRepository(this._api);
  final ApiClient _api;

  Future<Contract> contract(String id) async => Contract(asJson(await _api.get('/contracts/$id')));
  Future<List<Json>> history(String id) => _rows('/contracts/$id/history');

  Future<List<Phase>> phases(String id) async => [for (final row in await _rows('/contracts/$id/phases')) Phase(row)];
  Future<Json> heldPayment(String id) async => asJson(await _api.get('/contracts/$id/held-payment'));
  Future<Json> fees(String id) async => asJson(await _api.get('/contracts/$id/fees'));
  Future<List<Json>> refunds(String id) => _rows('/contracts/$id/refunds');

  Future<String> payLink(String id, int seq) async {
    final url = asJson(await _api.post('/contracts/$id/phases/$seq/funding-instructions')).strOrNull('checkout_url');
    return url ?? (throw const UserMessage('The payment page is not ready yet. Try again in a moment.'));
  }

  Future<List<Milestone>> milestones(String id) async => [
    for (final row in await _rows('/contracts/$id/milestones')) Milestone(row),
  ];
  Future<void> submit(String milestoneId, String text, List<String> documents, ActionKey key) =>
      _api.idempotentPost('/milestones/$milestoneId/submit', body: {'text': text, 'document_ids': documents}, key: key);
  Future<void> approve(String milestoneId, ActionKey key) =>
      _api.idempotentPost('/milestones/$milestoneId/approve', body: const {}, key: key);
  Future<void> reject(String milestoneId, String reason, ActionKey key) =>
      _api.idempotentPost('/milestones/$milestoneId/reject', body: {'reason': reason}, key: key);

  Future<List<Json>> signatures(String id) => _rows('/contracts/$id/signatures');
  Future<String> signingLink(String id) async =>
      asJson(await _api.post('/contracts/$id/signing-url', body: {'return_url': 'crowdraise://contracts/$id'}))
          .str('url');
  Future<String> pdfLink(String id, {required bool signed}) async =>
      asJson(await _api.get('/contracts/$id/${signed ? 'signed-pdf' : 'pdf'}')).str('url');
  Future<String> fileLink(String documentId) async => asJson(await _api.get('/files/$documentId/download')).str('url');

  /// The user's own briefing. Null until it has been written.
  Future<Json?> briefing(String id) async {
    try {
      return asJson(await _api.get('/contracts/$id/briefing'));
    } on ApiException catch (error) {
      if (error.status == 404) return null;
      rethrow;
    }
  }

  Future<List<Dispute>> disputes(String id) async => [
    for (final row in await _rows('/contracts/$id/disputes')) Dispute(row),
  ];
  Future<Dispute> dispute(String disputeId) async => Dispute(asJson(await _api.get('/disputes/$disputeId')));
  Future<void> raise({
    required String subject,
    required String subjectId,
    required String reason,
    String? outcome,
    List<String> evidence = const [],
    required ActionKey key,
  }) => _api.idempotentPost(
    '/disputes',
    body: {
      'subject_type': subject,
      'subject_id': subjectId,
      'reason': reason,
      'requested_outcome': ?outcome,
      'evidence': evidence,
    },
    key: key,
  );
  Future<void> withdraw(String id, String reason, ActionKey key) =>
      _api.idempotentPost('/contracts/$id/withdraw', body: {'reason': reason}, key: key);

  /// Some of these routes answer with a page and some with a plain list.
  Future<List<Json>> _rows(String path) async => asPage(await _api.get(path)).rows;
}
