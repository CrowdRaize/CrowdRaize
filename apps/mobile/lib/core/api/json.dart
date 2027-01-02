/// Typed reading of API answers.
///
/// The models are extension types over the decoded JSON: typed and checked when read, with no generated code and no
/// second copy of each field.
typedef Json = Map<String, Object?>;

extension JsonRead on Json {
  String str(String key, [String fallback = '']) => this[key] as String? ?? fallback;
  String? strOrNull(String key) => this[key] as String?;
  int integer(String key) => this[key] as int? ?? 0;
  int? intOrNull(String key) => this[key] as int?;
  bool boolean(String key) => this[key] as bool? ?? false;
  Json obj(String key) => objOrNull(key) ?? const {};
  Json? objOrNull(String key) => (this[key] as Map<String, dynamic>?)?.cast<String, Object?>();
  List<Json> list(String key) => [for (final row in this[key] as List<dynamic>? ?? const []) asJson(row)];
  List<String> strings(String key) => [for (final row in this[key] as List<dynamic>? ?? const []) '$row'];

  /// A moment in local time.
  DateTime? date(String key) => DateTime.tryParse(str(key))?.toLocal();
}

Json asJson(Object? value) => (value as Map<String, dynamic>).cast<String, Object?>();

/// One page of a list. `next` is the cursor of the next page.
typedef JsonPage = ({List<Json> rows, String? next});
JsonPage asPage(Object? value) {
  final body = asJson(value);
  return (rows: body.list('results'), next: body.strOrNull('next_cursor'));
}
