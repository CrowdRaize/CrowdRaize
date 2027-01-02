import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'api/api_client.dart';
import 'api/json.dart';
import 'providers.dart';
import 'widgets/widgets.dart';

class Paged<T> {
  const Paged(this.rows, this.next);
  final List<T> rows;
  final String? next;
}

/// A list that the API sends in pages.
abstract class PagedNotifier<T> extends AsyncNotifier<Paged<T>> {
  String get path;
  T read(Json row);

  bool _loading = false;

  @override
  Future<Paged<T>> build() => _load(userApi(ref), null);

  Future<Paged<T>> _load(ApiClient api, String? cursor) async {
    final page = asPage(await api.get(path, query: {'cursor': cursor}));
    return Paged([for (final row in page.rows) read(row)], page.next);
  }

  Future<void> more() async {
    final now = state.value;
    if (_loading || now?.next == null) return;
    _loading = true;
    try {
      final page = await _load(ref.read(apiProvider), now!.next);
      if (ref.mounted && identical(state.value, now)) state = AsyncData(Paged([...now.rows, ...page.rows], page.next));
    } finally {
      _loading = false;
    }
  }

  void updateRows(T Function(T row) change) {
    final now = state.value;
    if (now != null) state = AsyncData(Paged(now.rows.map(change).toList(), now.next));
  }
}

/// The list on screen, with a button for the next page.
class PagedView<T> extends StatelessWidget {
  const PagedView(
    this.value, {
    super.key,
    required this.empty,
    required this.onRefresh,
    required this.onMore,
    required this.row,
  });
  final AsyncValue<Paged<T>> value;
  final Widget empty;
  final Future<void> Function() onRefresh;
  final Future<void> Function() onMore;
  final Widget Function(T row) row;

  @override
  Widget build(BuildContext context) => AsyncView(
    value,
    onRetry: onRefresh,
    builder: (page) => page.rows.isEmpty
        ? empty
        : Column(
            children: [
              const OfflineBanner(),
              Expanded(
                child: RefreshIndicator(
                  onRefresh: onRefresh,
                  child: ListView.separated(
                    physics: const AlwaysScrollableScrollPhysics(),
                    padding: const EdgeInsets.all(16),
                    itemCount: page.rows.length + (page.next == null ? 0 : 1),
                    separatorBuilder: (_, _) => gap,
                    itemBuilder: (_, i) => i < page.rows.length
                        ? row(page.rows[i])
                        : ActionButton('Show more', secondary: true, onPressed: onMore),
                  ),
                ),
              ),
            ],
          ),
  );
}
