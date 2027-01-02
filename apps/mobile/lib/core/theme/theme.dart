import 'package:flutter/material.dart';

/// The web app's colours (`apps/web/tailwind.config.ts`).
abstract final class Brand {
  static const navy = Color(0xFF0B2850);
  static const royal = Color(0xFF174A80);
  static const electric = Color(0xFF2878D0);
  static const sky = Color(0xFF8DB5EA);
}

/// The colour of a status: what it means, not which status it is.
enum Tone { neutral, info, good, warning, bad }

extension ToneColors on Tone {
  (Color background, Color text) colors(BuildContext context) {
    final dark = Theme.of(context).brightness == Brightness.dark;
    return switch (this) {
      Tone.neutral =>
        dark ? (const Color(0xFF26364D), const Color(0xFFC3CEDF)) : (const Color(0xFFE6EBF5), const Color(0xFF40526E)),
      Tone.info =>
        dark ? (const Color(0xFF123A66), const Color(0xFFD3E4FF)) : (const Color(0xFFDFE9FF), const Color(0xFF00315D)),
      Tone.good =>
        dark ? (const Color(0xFF12432F), const Color(0xFFBDF0D4)) : (const Color(0xFFDDF4E7), const Color(0xFF0B4A2D)),
      Tone.warning =>
        dark ? (const Color(0xFF553000), const Color(0xFFFFDCC0)) : (const Color(0xFFFFEDE3), const Color(0xFF4D2600)),
      Tone.bad =>
        dark ? (const Color(0xFF7A1014), const Color(0xFFFFDAD6)) : (const Color(0xFFFFEDEA), const Color(0xFF690004)),
    };
  }
}

ThemeData appTheme(Brightness brightness) {
  final dark = brightness == Brightness.dark;
  final scheme = dark
      ? ColorScheme.fromSeed(seedColor: Brand.royal, brightness: brightness).copyWith(
          primary: Brand.sky,
          onPrimary: Brand.navy,
          surface: const Color(0xFF0B1626),
          onSurface: const Color(0xFFE4EAF4),
          onSurfaceVariant: const Color(0xFFB4C1D6),
          surfaceContainerLow: const Color(0xFF132239),
          surfaceContainer: const Color(0xFF132239),
          outlineVariant: const Color(0xFF2B3C56),
        )
      : ColorScheme.fromSeed(seedColor: Brand.royal).copyWith(
          primary: Brand.royal,
          onPrimary: Colors.white,
          surface: const Color(0xFFF5F7FB),
          onSurface: const Color(0xFF172B45),
          onSurfaceVariant: const Color(0xFF4C5F7C),
          surfaceContainerLow: Colors.white,
          surfaceContainer: Colors.white,
          outlineVariant: const Color(0xFFDFE2ED),
          error: const Color(0xFFBA1A1A),
        );
  final shape = RoundedRectangleBorder(borderRadius: BorderRadius.circular(8));
  const buttonSize = Size(64, 48);
  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: scheme.surface,
    appBarTheme: AppBarTheme(backgroundColor: scheme.surface, scrolledUnderElevation: 0, centerTitle: false),
    cardTheme: CardThemeData(
      elevation: 0,
      margin: EdgeInsets.zero,
      color: scheme.surfaceContainerLow,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: scheme.outlineVariant),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(minimumSize: buttonSize, shape: shape),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(minimumSize: buttonSize, shape: shape),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: scheme.surfaceContainerLow,
      errorMaxLines: 4,
      helperMaxLines: 4,
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(8),
        borderSide: BorderSide(color: scheme.outline),
      ),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: scheme.surfaceContainerLow,
      labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
    ),
  );
}
