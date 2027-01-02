import 'dart:async';

import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_riverpod/misc.dart' show ProviderOrFamily;

import '../../../core/api/json.dart';
import '../../../core/paged.dart';
import '../../../core/providers.dart';
import '../data/contract_models.dart';
import '../data/contract_repository.dart';

final contractRepositoryProvider = Provider<ContractRepository>((ref) => ContractRepository(userApi(ref)));

final contractsProvider = AsyncNotifierProvider.autoDispose<ContractsNotifier, Paged<Contract>>(ContractsNotifier.new);

class ContractsNotifier extends PagedNotifier<Contract> {
  @override
  String get path => '/contracts';
  @override
  Contract read(Json row) => Contract(row);
}

final contractProvider = FutureProvider.autoDispose.family<Contract, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).contract(id),
);

/// Keeps an open contract current through its channel. A newer `status_version` loads everything that depends on the
/// status. The screens of one contract watch it.
final contractLiveProvider = Provider.autoDispose.family<void, String>((ref, id) {
  var opened = false;
  var seen = 0;
  void reload() => scheduleMicrotask(() {
    if (ref.mounted) reloadContract(ref.invalidate, id);
  });
  final connection = ref
      .watch(realtimeProvider)
      .connect(
        'contract:$id',
        onEvent: (event) {
          final version = event.obj('data').intOrNull('status_version');
          if (version != null) {
            final known = ref.read(contractProvider(id)).value?.statusVersion ?? 0;
            if (version <= (known > seen ? known : seen)) return; // a repeat
            seen = version;
          }
          reload();
        },
        onOpen: () {
          if (opened) reload(); // something may have happened while the connection was down
          opened = true;
        },
      );
  ref.onDispose(connection.close);
});

/// After every action and every change of the status.
void reloadContract(void Function(ProviderOrFamily provider) invalidate, String id) {
  invalidate(contractProvider(id));
  invalidate(historyProvider(id));
  invalidate(moneyProvider(id));
  invalidate(milestonesProvider(id));
  invalidate(signaturesProvider(id));
  invalidate(disputesProvider(id));
  invalidate(contractsProvider);
}

final historyProvider = FutureProvider.autoDispose.family<List<Json>, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).history(id),
);

typedef ContractMoney = ({List<Phase> phases, Json held, Json fees, List<Json> refunds});
final moneyProvider = FutureProvider.autoDispose.family<ContractMoney, String>((ref, id) async {
  final repo = ref.watch(contractRepositoryProvider);
  final (phases, held, fees, refunds) = await (
    repo.phases(id),
    repo.heldPayment(id),
    repo.fees(id),
    repo.refunds(id),
  ).wait;
  return (phases: phases, held: held, fees: fees, refunds: refunds);
});

final milestonesProvider = FutureProvider.autoDispose.family<List<Milestone>, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).milestones(id),
);
final signaturesProvider = FutureProvider.autoDispose.family<List<Json>, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).signatures(id),
);
final disputesProvider = FutureProvider.autoDispose.family<List<Dispute>, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).disputes(id),
);
final disputeProvider = FutureProvider.autoDispose.family<Dispute, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).dispute(id),
);
final briefingProvider = FutureProvider.autoDispose.family<Json?, String>(
  (ref, id) => ref.watch(contractRepositoryProvider).briefing(id),
);

enum SigningStep { idle, waiting, checking, signed, later }

/// After the signing page closes: asks for the signatures every 3 seconds, for a minute at most. The server decides
/// whether the contract is signed; the way back from the page proves nothing. It lives longer than the screen, because
/// the link back can open the contract again.
final signingProvider = NotifierProvider.family<SigningWatch, SigningStep, String>(SigningWatch.new);

class SigningWatch extends Notifier<SigningStep> {
  SigningWatch(this._contractId);
  final String _contractId;
  static const interval = Duration(seconds: 3);
  static const tries = 20;
  late String _party;

  @override
  SigningStep build() {
    final lifecycle = AppLifecycleListener(onResume: () => unawaited(check()));
    ref
      ..watch(contractRepositoryProvider)
      ..onDispose(lifecycle.dispose);
    return SigningStep.idle;
  }

  void opened(String party) {
    _party = party;
    state = SigningStep.waiting;
  }

  Future<void> check() async {
    if (state != SigningStep.waiting) return;
    state = SigningStep.checking;
    for (var i = 0; i < tries; i++) {
      try {
        final rows = await ref.read(contractRepositoryProvider).signatures(_contractId);
        if (!ref.mounted) return;
        if (rows.any((row) => row['party'] == _party && row['status'] == 'signed')) {
          state = SigningStep.signed;
          reloadContract(ref.invalidate, _contractId);
          return;
        }
      } on Exception {
        // The next try may work.
      }
      await Future<void>.delayed(interval);
      if (!ref.mounted) return;
    }
    state = SigningStep.later;
  }
}
