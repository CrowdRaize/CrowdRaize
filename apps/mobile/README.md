# CrowdRaise mobile app

The Flutter app for founders and investors: dashboard, deal room, contracts, payments, milestones, signing, disputes and push. Engineers see their notifications and settings and use the web for everything else. Specification: `docs/19-mob/`.

## Tools

- Flutter **3.47.5** stable (Dart 3.13.4), JDK 17, Android SDK platform 36. iOS needs macOS and Xcode.
- From the repository root: `make test-mobile` (format, analyzer, tests) and `make mobile-run` (the `dev` app on a running emulator).

## Start it against the local stack

```
flutter run --flavor dev \
  --dart-define=FLAVOR=dev \
  --dart-define=API_BASE_URL=http://10.0.2.2:8000 \
  --dart-define=RT_URL=ws://10.0.2.2:8002
```

`10.0.2.2` is your computer as the Android emulator sees it. The iOS simulator uses `localhost`. On a real phone use your computer's address in the same network.

| Setting | Meaning |
|---|---|
| `API_BASE_URL`, `RT_URL`, `FLAVOR` | Needed. Without them the app stops with a message. `prod` and every release build refuse `http` and `ws`. |
| `GOOGLE_CLIENT_ID`, `LINKEDIN_CLIENT_ID` | The public client ids. A button only shows when its id is set. |
| `MOBILE_WEB_HOST` (environment variable of the Android build) | The host of the web app whose links open in this app. |

## Flavours

| | `dev` | `prod` |
|---|---|---|
| App id | `com.crowdraise.app.dev` | `com.crowdraise.app` |
| Debug page (Settings) | yes | no |
| Plain `http` | local addresses only | never |

iOS has one scheme so far: the two flavours have to be added in Xcode.

## Push

The Firebase files are not in the repository. Put them here, then build again:

- Android: `android/app/src/dev/google-services.json` and `android/app/src/prod/google-services.json`
- iOS: `ios/Runner/GoogleService-Info.plist`, plus the capabilities "Push Notifications" and "Background Modes: Remote notifications" in Xcode, and the APNs key in the Firebase project

Without them the app runs with push switched off, and the settings say so. The server needs `FCM_PROJECT_ID` and `FCM_SERVICE_ACCOUNT_JSON`.

## Links that open the app

`crowdraise://…` works at once. For `https` links, the web host must serve the two files of `deploy/` under `/.well-known/`, as JSON and without a redirect, with the real key fingerprint and team id filled in. On iOS, add the capability "Associated Domains" with `applinks:<host>`. Social sign-in needs these links, because its way back is `https://<web host>/auth/mobile-callback`; that address must also be registered with Google and LinkedIn.

To try a link: `adb shell am start -a android.intent.action.VIEW -d "crowdraise://contracts/<id>"`

## Release

Create `android/key.properties` with `storeFile`, `storePassword`, `keyAlias` and `keyPassword`. Then `flutter build appbundle --flavor prod --dart-define=…`. Without that file the build is signed with the debug key, which the store does not accept.

## Where things are

- `lib/core/`: API client, session, realtime, theme, shared widgets. Screens never call the API client's transport themselves.
- `lib/features/<name>/`: `data` (API), `application` (state), `presentation` (screens).
- `lib/app/`: router, start-up, update check.
- `test/support/`: a fake server, sockets and push. `Harness.start` runs the whole app on them.

What is on the phone: the refresh token (Keychain or Keystore) and the last dashboard. Nothing else.
