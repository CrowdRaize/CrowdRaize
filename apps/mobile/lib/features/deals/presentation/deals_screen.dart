import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/format.dart';
import '../../../core/labels.dart';
import '../../../core/paged.dart';
import '../../../core/theme/theme.dart';
import '../../../core/widgets/widgets.dart';
import '../application/deal_room.dart';

class DealsScreen extends ConsumerWidget {
  const DealsScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Deals')),
    body: PagedView(
      ref.watch(dealsProvider),
      empty: const EmptyView('You have no deals yet.', icon: Icons.handshake_outlined),
      onRefresh: () => ref.refresh(dealsProvider.future),
      onMore: ref.read(dealsProvider.notifier).more,
      row: (deal) => Panel(
        onTap: () async {
          await context.push('/deals/${deal.id}');
          ref.invalidate(dealsProvider); // unread counts
        },
        title: deal.startup,
        trailing: Pill(dealStatus(deal.status).$1, tone: dealStatus(deal.status).$2),
        children: [
          Muted('With ${deal.otherName}'),
          if (deal.lastMessage != null) Text(deal.lastMessage!, maxLines: 2, overflow: TextOverflow.ellipsis),
          smallGap,
          Wrap(
            spacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Muted(moment(deal.updatedAt)),
              if (deal.unread > 0) Pill('${deal.unread} new', tone: Tone.info),
            ],
          ),
        ],
      ),
    ),
  );
}
