import 'dart:async';

import 'package:go_router/go_router.dart';

/// Turns links from outside (a push, an app link, a banner) into a route of the app.
///
/// Links are data. Only the scheme `crowdraise` and the web host are accepted, ids must be UUIDs and tabs must be known.
/// Everything else opens the notifications. A link only opens a screen; it never does anything.
abstract final class DeepLinkParser {
  static const fallback = '/notifications';
  static const _maxLength = 500;
  static final _uuid = RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', caseSensitive: false);

  static String parse(String link, {String? webUrl}) {
    if (link.length > _maxLength) return fallback;
    final uri = Uri.tryParse(link);
    if (uri == null || uri.userInfo.isNotEmpty || uri.hasFragment) return fallback;
    final List<String> parts;
    if (uri.scheme == 'crowdraise' && !uri.hasPort) {
      parts = [uri.host, ...uri.pathSegments];
    } else {
      final web = webUrl == null ? null : Uri.tryParse(webUrl);
      if (web == null || web.host.isEmpty || uri.scheme != web.scheme || uri.authority != web.authority) {
        return fallback;
      }
      parts = uri.pathSegments;
      // The page that the signing service returns to.
      if (parts case ['contracts', final id, 'signing-complete'] when _uuid.hasMatch(id)) {
        return '/contracts/$id?tab=documents';
      }
    }
    return switch (parts) {
      ['deals', final id] when _uuid.hasMatch(id) => '/deals/$id',
      ['contracts', final id] when _uuid.hasMatch(id) =>
        uri.queryParameters['tab'] == 'payments' ? '/contracts/$id?tab=payments' : '/contracts/$id',
      ['contracts', final id, 'milestones', final milestone] when _uuid.hasMatch(id) && _uuid.hasMatch(milestone) =>
        '/contracts/$id/milestones/$milestone',
      ['disputes', final id] when _uuid.hasMatch(id) => '/disputes/$id',
      ['onboarding'] => '/onboarding-status',
      ['settings'] => '/settings',
      _ => fallback,
    };
  }
}

/// A link that arrived while nobody could open it. Kept for ten minutes, for the user it was meant for.
class PendingLink {
  PendingLink({DateTime Function()? now}) : _now = now ?? DateTime.now;
  static const lifetime = Duration(minutes: 10);

  final DateTime Function() _now;
  ({String route, String? userId, DateTime at})? _kept;

  void keep(String route, {String? userId}) => _kept = (route: route, userId: userId, at: _now());

  /// The route, once, if it may still be opened by this user.
  String? take(String userId) {
    final kept = _kept;
    _kept = null;
    if (kept == null || _now().difference(kept.at) > lifetime) return null;
    return kept.userId == null || kept.userId == userId ? kept.route : null;
  }
}

/// Shows a route of this app: a tab is switched to, everything else opens on top, so that "back" returns. A screen that
/// is already open isn't opened twice, but a link to another tab of it switches there.
void openRoute(GoRouter router, String route) {
  const tabs = {'/dashboard', '/deals', '/contracts', '/notifications', '/settings', '/onboarding-status'};
  if (tabs.contains(route)) {
    router.go(route);
  } else if (router.state.uri.path != Uri.parse(route).path) {
    unawaited(router.push(route));
  } else if (Uri.parse(route).hasQuery && router.state.uri != Uri.parse(route)) {
    unawaited(router.replace(route));
  }
}
