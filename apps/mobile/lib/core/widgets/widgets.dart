import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_client.dart';
import '../api/api_exception.dart';
import '../format.dart';
import '../providers.dart';
import '../theme/theme.dart';

const gap = SizedBox(height: 12, width: 12);
const smallGap = SizedBox(height: 6, width: 6);

/// The label of everything that AI has written.
class AiLabel extends StatelessWidget {
  const AiLabel({super.key});
  @override
  Widget build(BuildContext context) => const Pill('AI-generated', tone: Tone.info, icon: Icons.auto_awesome);
}

class AiInfoDisclaimer extends StatelessWidget {
  const AiInfoDisclaimer({super.key});
  static const text = 'AI output is informational only and is not investment advice.';
  @override
  Widget build(BuildContext context) => const _SmallPrint(text);
}

/// LI-1, on every contract, briefing and signing screen.
class LegalDisclaimer extends StatelessWidget {
  const LegalDisclaimer({super.key, this.text = standard});
  static const standard = 'This is not legal advice. Ask a lawyer before you sign or rely on a contract.';
  final String text;
  @override
  Widget build(BuildContext context) => _SmallPrint(text);
}

class _SmallPrint extends StatelessWidget {
  const _SmallPrint(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Icon(Icons.info_outline, size: 16, color: Theme.of(context).colorScheme.onSurfaceVariant),
      smallGap,
      Expanded(child: Muted(text)),
    ],
  );
}

class Muted extends StatelessWidget {
  const Muted(this.text, {super.key});
  final String text;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Text(text, style: theme.textTheme.bodySmall?.copyWith(color: theme.colorScheme.onSurfaceVariant));
  }
}

/// An amount in integer minor units.
class MoneyText extends StatelessWidget {
  const MoneyText(this.minor, {super.key, this.currency = 'USD', this.style});
  final int minor;
  final String currency;
  final TextStyle? style;
  @override
  Widget build(BuildContext context) => Text(
    money(minor, currency),
    style: (style ?? DefaultTextStyle.of(context).style).copyWith(fontFeatures: const [FontFeature.tabularFigures()]),
  );
}

class Pill extends StatelessWidget {
  const Pill(this.label, {super.key, this.tone = Tone.neutral, this.icon});
  final String label;
  final Tone tone;
  final IconData? icon;
  @override
  Widget build(BuildContext context) {
    final (background, text) = tone.colors(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
      decoration: BoxDecoration(color: background, borderRadius: BorderRadius.circular(99)),
      child: Text.rich(
        TextSpan(
          children: [
            if (icon != null)
              WidgetSpan(
                alignment: PlaceholderAlignment.middle,
                child: Padding(
                  padding: const EdgeInsets.only(right: 4),
                  child: Icon(icon, size: 14, color: text),
                ),
              ),
            TextSpan(text: label),
          ],
        ),
        style: Theme.of(context).textTheme.labelMedium?.copyWith(color: text, fontWeight: FontWeight.w600),
      ),
    );
  }
}

/// A message across the width of the screen or card.
class Notice extends StatelessWidget {
  const Notice(this.text, {super.key, this.title, this.tone = Tone.info, this.action});
  final String text;
  final String? title;
  final Tone tone;
  final Widget? action;
  @override
  Widget build(BuildContext context) {
    final (background, color) = tone.colors(context);
    return Semantics(
      container: true,
      liveRegion: tone == Tone.bad,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: background, borderRadius: BorderRadius.circular(8)),
        child: DefaultTextStyle.merge(
          style: TextStyle(color: color),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (title != null) Text(title!, style: const TextStyle(fontWeight: FontWeight.w700)),
              Text(text),
              if (action != null) ...[smallGap, action!],
            ],
          ),
        ),
      ),
    );
  }
}

/// A card with an optional heading.
class Panel extends StatelessWidget {
  const Panel({super.key, this.title, this.trailing, this.onTap, required this.children});
  final String? title;
  final Widget? trailing;
  final VoidCallback? onTap;
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => Card(
    clipBehavior: Clip.antiAlias,
    child: InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (title != null) ...[
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 8,
                runSpacing: 4,
                children: [
                  Semantics(header: true, child: Text(title!, style: Theme.of(context).textTheme.titleMedium)),
                  ?trailing,
                ],
              ),
              const SizedBox(height: 10),
            ],
            ...children,
          ],
        ),
      ),
    ),
  );
}

/// A name and its value. They go below each other when the text is large.
class Fact extends StatelessWidget {
  const Fact(this.name, this.value, {super.key, this.strong = false});
  final String name;
  final String value;
  final bool strong;
  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Wrap(
          alignment: WrapAlignment.spaceBetween,
          spacing: 16,
          children: [
            Text(name, style: TextStyle(color: theme.colorScheme.onSurfaceVariant)),
            Text(
              value,
              style: TextStyle(
                fontWeight: strong ? FontWeight.w700 : FontWeight.w500,
                fontFeatures: const [FontFeature.tabularFigures()],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class ErrorView extends StatelessWidget {
  const ErrorView(this.error, {super.key, this.onRetry});
  final Object error;
  final VoidCallback? onRetry;
  @override
  Widget build(BuildContext context) => _Centered(
    icon: Icons.cloud_off_outlined,
    text: errorText(error),
    action: onRetry == null ? null : OutlinedButton(onPressed: onRetry, child: const Text('Try again')),
  );
}

class EmptyView extends StatelessWidget {
  const EmptyView(this.text, {super.key, this.icon = Icons.inbox_outlined, this.action});
  final String text;
  final IconData icon;
  final Widget? action;
  @override
  Widget build(BuildContext context) => _Centered(icon: icon, text: text, action: action);
}

class _Centered extends StatelessWidget {
  const _Centered({required this.icon, required this.text, this.action});
  final IconData icon;
  final String text;
  final Widget? action;
  @override
  Widget build(BuildContext context) => Center(
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 40, color: Theme.of(context).colorScheme.onSurfaceVariant),
          gap,
          Text(text, textAlign: TextAlign.center),
          if (action != null) ...[gap, action!],
        ],
      ),
    ),
  );
}

/// Loading, failure and data of one provider. Data that is already on screen stays there during a reload.
class AsyncView<T> extends StatelessWidget {
  const AsyncView(this.value, {super.key, required this.onRetry, required this.builder});
  final AsyncValue<T> value;
  final VoidCallback onRetry;
  final Widget Function(T data) builder;
  @override
  Widget build(BuildContext context) {
    if (value.hasValue) return builder(value.requireValue);
    if (value.hasError) return ErrorView(value.error!, onRetry: onRetry);
    return const Center(
      child: Padding(
        padding: EdgeInsets.all(24),
        child: CircularProgressIndicator(semanticsLabel: 'Loading'),
      ),
    );
  }
}

class OfflineBanner extends ConsumerWidget {
  const OfflineBanner({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) => ref.watch(onlineProvider)
      ? const SizedBox.shrink()
      : const Padding(
          padding: EdgeInsets.fromLTRB(16, 4, 16, 4),
          child: Notice("You're offline. You can read, but not change anything.", tone: Tone.warning),
        );
}

/// The body of a screen: the offline banner above a list that can be pulled to reload.
class PageBody extends StatelessWidget {
  const PageBody({super.key, required this.children, this.onRefresh});
  final List<Widget> children;
  final Future<void> Function()? onRefresh;
  @override
  Widget build(BuildContext context) {
    final list = ListView.separated(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(16),
      itemCount: children.length,
      separatorBuilder: (_, _) => gap,
      itemBuilder: (_, i) => children[i],
    );
    return Column(
      children: [
        const OfflineBanner(),
        Expanded(
          child: onRefresh == null ? list : RefreshIndicator(onRefresh: onRefresh!, child: list),
        ),
      ],
    );
  }
}

/// A button for anything that talks to the server: one call at a time, off without a network, and failures are shown.
class ActionButton extends ConsumerStatefulWidget {
  const ActionButton(this.label, {super.key, required this.onPressed, this.icon, this.secondary = false, this.onError});
  final String label;
  final Future<void> Function()? onPressed;
  final IconData? icon;
  final bool secondary;

  /// Shows the failure somewhere else than in a snack bar.
  final void Function(Object error)? onError;

  @override
  ConsumerState<ActionButton> createState() => _ActionButtonState();
}

class _ActionButtonState extends ConsumerState<ActionButton> {
  bool _busy = false;

  Future<void> _run() async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await widget.onPressed!();
    } on Exception catch (error) {
      if (!mounted) return;
      widget.onError != null ? widget.onError!(error) : showMessage(context, errorText(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final online = ref.watch(onlineProvider);
    final onPressed = widget.onPressed == null || _busy || !online ? null : _run;
    final label = Text(widget.label, textAlign: TextAlign.center);
    final icon = _busy
        ? SizedBox.square(
            dimension: 18,
            child: CircularProgressIndicator(strokeWidth: 2, semanticsLabel: '${widget.label}, working'),
          )
        : widget.icon == null
        ? null
        : Icon(widget.icon, size: 20);
    final button = widget.secondary
        ? OutlinedButton.icon(onPressed: onPressed, icon: icon, label: label)
        : FilledButton.icon(onPressed: onPressed, icon: icon, label: label);
    return online ? button : Tooltip(message: 'Connect to the internet first', child: button);
  }
}

void showMessage(BuildContext context, String text) => ScaffoldMessenger.of(context)
  ..hideCurrentSnackBar()
  ..showSnackBar(SnackBar(content: Text(text)));

/// What the user must type before an action.
class ReasonRule {
  const ReasonRule({required this.label, required this.min, this.max = 2000});
  final String label;
  final int min;
  final int max;
}

/// Asks before an action, with a reason when `reason` is set. It stays open until the server has accepted, and a repeat
/// after a failure uses the same [ActionKey], so the action can't happen twice. Returns true when it was done.
Future<bool> askAction(
  BuildContext context, {
  required String title,
  required String confirm,
  String? text,
  Widget? content,
  ReasonRule? reason,
  required Future<void> Function(String reason, ActionKey key) onConfirm,
}) async =>
    await showDialog<bool>(
      context: context,
      builder: (_) => ReasonDialog(
        title: title,
        confirm: confirm,
        text: text,
        content: content,
        reason: reason,
        onConfirm: onConfirm,
      ),
    ) ??
    false;

class ReasonDialog extends StatefulWidget {
  const ReasonDialog({
    super.key,
    required this.title,
    required this.confirm,
    required this.onConfirm,
    this.text,
    this.content,
    this.reason,
    this.canConfirm = true,
  });
  final String title;
  final String confirm;
  final String? text;
  final Widget? content;
  final ReasonRule? reason;

  /// For content that has to be complete first.
  final bool canConfirm;
  final Future<void> Function(String reason, ActionKey key) onConfirm;
  @override
  State<ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<ReasonDialog> {
  final _reason = TextEditingController();
  final _key = ActionKey();
  Object? _error;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final rule = widget.reason;
    return ListenableBuilder(
      listenable: _reason,
      builder: (context, _) {
        final text = _reason.text.trim();
        final ready = rule == null || text.length >= rule.min;
        final canConfirm = ready && widget.canConfirm;
        return AlertDialog(
          title: Text(widget.title),
          scrollable: true,
          content: SizedBox(
            width: 400,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_error != null) ...[Notice(errorText(_error!), tone: Tone.bad), gap],
                if (widget.text != null) Text(widget.text!),
                ?widget.content,
                if (rule != null) ...[
                  gap,
                  TextField(
                    controller: _reason,
                    minLines: 3,
                    maxLines: 6,
                    maxLength: rule.max,
                    textCapitalization: TextCapitalization.sentences,
                    decoration: InputDecoration(
                      labelText: rule.label,
                      helperText: ready ? null : 'At least ${rule.min} characters',
                    ),
                  ),
                ],
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
            ActionButton(
              widget.confirm,
              onPressed: !canConfirm
                  ? null
                  : () async {
                      await widget.onConfirm(text, _key);
                      if (context.mounted) Navigator.pop(context, true);
                    },
              onError: (error) => setState(() => _error = error),
            ),
          ],
        );
      },
    );
  }
}

/// Rebuilds its child every minute, for countdowns.
class EveryMinute extends StatefulWidget {
  const EveryMinute({super.key, required this.builder});
  final Widget Function(DateTime now) builder;
  @override
  State<EveryMinute> createState() => _EveryMinuteState();
}

class _EveryMinuteState extends State<EveryMinute> {
  late final _timer = Timer.periodic(const Duration(minutes: 1), (_) => setState(() {}));

  @override
  void initState() {
    super.initState();
    _timer; // starts it
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.builder(DateTime.now());
}
