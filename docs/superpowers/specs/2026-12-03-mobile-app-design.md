# ArabSwim Mobile App — Design

**Date:** 2026-12-03
**Status:** Draft for review (no implementation until approved)
**Author:** Claude + Mohamed

## Goal

Ship a real native mobile app (iOS + Android) that **is** the ArabSwim website —
same theme, same features, same data — with mobile-native ergonomics (bottom
tab navigation, safe areas, touch-sized targets, tuned spacing/sizes) and
native niceties (branded status bar, splash screen, app icon, persistent
login). One codebase, published to the App Store and Google Play.

## Why these decisions (made, not asked — per your instruction)

### Approach: **Capacitor** wrapping the existing Vite SPA

The site is a React 19 + Vite single-page app (`modernist/`) that already talks
to the Railway API and is already heavily mobile-responsive (`.m-zoom`, phone
layouts, `show-mobile`/`hide-mobile`). Capacitor packages that exact built SPA
as a native iOS/Android binary with a native WebView plus a plugin bridge to
device APIs.

**Chosen because:** it gives 100% theme and feature parity for free (the app
*is* the site), reuses the entire codebase and API, and ships to both stores —
matching "create an app out of it … same theme … minor differences." Mobile
sizing/spacing/nav differences are CSS + a thin native-mode layer.

**Alternatives considered and rejected:**
- **React Native / Expo rewrite** — would re-implement ~45 pages and the whole
  theme system from scratch (months of work, two sources of truth, guaranteed
  drift from the website). Rejected: contradicts "match the same theme and
  everything."
- **PWA only (installable web)** — no App Store / Play Store presence, weaker
  native integration (push, store discovery). Rejected: "create an app" and
  store distribution are the intent. (We still keep PWA-friendliness as a bonus;
  Capacitor does not preclude it.)

### Platforms
iOS and Android, both from the one web build.

### Where the code lives
Inside `modernist/` — the app wraps this project's `dist/` build. Native
projects are generated at `modernist/ios/` and `modernist/android/`
(Capacitor-managed). No second repo, no second frontend.

### What differs in native mode (vs the browser site)
Detected with `Capacitor.isNativePlatform()`; the browser site is unchanged.
- **Bottom tab bar** replaces the top header + drawer menu as the primary
  navigation (the native convention — Jakob's Law). Tabs: Home · Meets ·
  Rankings · Swimmers · More. "More" opens the full section list (the current
  grouped NAV).
- **Safe-area insets** (notch / home indicator / status bar) honored via
  `env(safe-area-inset-*)`.
- **Spacing & sizing scale** tuned for touch: minimum 44x44pt targets, larger
  tap paddings, a slightly tighter type scale where the web uses desktop sizes.
  Driven by a `[data-native]` CSS layer on top of `theme.css` — **no second
  theme, no new colors**; brand tokens are reused verbatim.
- **Branded chrome:** status bar in brand navy (`--color-accent-800` #102e56),
  matching splash screen, app icon from the brand mark.
- **No browser affordances:** no URL bar; external links open in the system
  browser (`@capacitor/browser`); Android hardware **back** maps to router back.

### Auth / token storage
The web stores JWTs in `localStorage`. In a native WebView that is not reliably
durable, so tokens move to **`@capacitor/preferences`** (native persistent
store) behind a tiny async storage shim; the web keeps using `localStorage`.
Same login/refresh flow and same API otherwise.

### Data / API
Unchanged. The app calls the same Railway API (`VITE_API_URL`), honors the same
prelaunch gate, and admin login works. CORS already permits the app origin;
Capacitor's `server` scheme is configured and allow-listed.

### Out of scope for v1 (noted, not built)
- Offline caching / sync (app requires the live API in v1).
- Push notifications (needs APNs/FCM infra + backend; architecture leaves room).
- Native camera capture for uploads (keep the existing file input; camera is a
  later enhancement).

## Architecture

```
modernist/ (existing Vite SPA)
├─ src/                      # unchanged pages/components; small native-mode additions
│  ├─ native/               # NEW: native-only glue
│  │  ├─ platform.js        #   isNative(), safe-area + back-button setup
│  │  ├─ storage.js         #   token storage shim (Preferences native / localStorage web)
│  │  └─ MobileTabBar.jsx   #   native bottom tab bar
│  ├─ components/Layout.jsx # render tab bar + hide web header when native
│  ├─ api/client.js         # read token via the storage shim
│  └─ app-native.css        # NEW: [data-native] spacing/size/safe-area layer
├─ capacitor.config.ts      # NEW: appId, appName, webDir=dist, plugins
├─ ios/                     # NEW (generated): Xcode project
├─ android/                 # NEW (generated): Gradle project
└─ resources/               # NEW: icon.png + splash.png (brand) -> generated assets
```

Build flow: `vite build` -> `dist/` -> `npx cap sync` copies web assets + plugins
into `ios/` and `android/` -> run on simulator/device or archive for store.

### Native-mode detection & theming
- `src/native/platform.js` exports `isNative` (`Capacitor.isNativePlatform()`).
- On boot (native only): set `document.documentElement.dataset.native = ''`,
  style the status bar, hide the splash after first paint, wire Android back.
- `app-native.css` scopes every override under `html[data-native]` so the web
  build is byte-for-byte unaffected.

### Navigation in native mode
- Keep React Router. `Layout.jsx`: when `isNative`, render `<MobileTabBar/>`
  (fixed bottom, safe-area padded) and suppress the web top nav/drawer.
- Tabs map to routes; "More" routes to a section index built from the existing
  `NAV` groups (reused, not duplicated), respecting feature flags.
- Android hardware back -> `@capacitor/app` `backButton` -> `history.back()`, and
  exits the app at a root tab.

### Plugins (Capacitor official)
`@capacitor/status-bar`, `@capacitor/splash-screen`, `@capacitor/app`,
`@capacitor/keyboard`, `@capacitor/preferences`, `@capacitor/browser`.
Optional later: `@capacitor/haptics`, `@capacitor/share`, `@capacitor/push-notifications`.

### Icons & splash
`resources/icon.png` (1024^2, navy field + brand mark) and `resources/splash.png`
(2732^2, centered mark on navy) -> `@capacitor/assets` generates every iOS/Android
size. Colors from brand tokens only.

## Human-only prerequisites (cannot be automated — your action, documented)

These are required to **publish** (not to build/run on simulators/devices, which
the plan does end-to-end):
1. **Apple Developer Program** membership ($99/yr) + a Mac with Xcode (present)
   for signing, TestFlight and App Store submission.
2. **Google Play Console** account ($25 one-time) + an upload keystore (the plan
   generates the keystore; you hold the password) for Play submission.
3. Store listing content (screenshots the plan generates, description, privacy
   policy URL, category). The plan drafts these; you paste/submit.

The plan is split so everything up to "runs on a simulator/emulator and is
archive-ready" is done by me; the account/signing/submission steps are a
checklist you run (or hand me credentials for, your call).

## App identity
- **App name:** ArabSwim
- **Bundle / application id:** `app.arabswim.mobile` (final id confirmable at
  execute time; changing it later is costly, so it is fixed here).
- **Theme color / splash:** `#102e56` (brand navy).
- **Min OS:** iOS 14+, Android 7+ (Capacitor 6 defaults).

## Error handling & edge cases (Review Focus for the plan)
1. **No network / API down** -> the app shows the site's existing error/empty
   states, not a blank WebView; a native offline banner is acceptable but v1
   relies on existing in-page handling.
2. **Token persistence across app restarts** -> tokens in Preferences survive a
   cold start; a logged-in admin stays logged in.
3. **Safe areas on notched devices** -> no content under the status bar or home
   indicator; bottom tab bar sits above the home indicator.
4. **Android hardware back at a root tab** -> does not leave a blank screen;
   backs through history then backgrounds the app.
5. **Deep/external links** (results PDFs, social links) -> open in the system
   browser, never trap the WebView.
6. **The web build must stay identical** -> every native change is gated behind
   `isNative` / `[data-native]`; `vite build` output for the website is
   unchanged and still deploys to Firebase/Vercel as today.

## Testing
- Web regression: `vite build` clean; the deployed site behaves exactly as now
  (native code dormant off-device).
- Native smoke: app launches on iOS Simulator and Android emulator; tab bar
  navigates; a public page loads from the API; admin login persists across a
  cold restart; safe areas correct; Android back works; external link opens
  in-system.
- Icon/splash render on both platforms.

## Global constraints
- Brand tokens only (`theme.css`); no new colors, no second theme.
- The website (browser) experience is unchanged.
- No Claude attribution in commits/PRs.
- Standing deploy rule still applies to the website; the **native app is built,
  not auto-deployed** (store submission is gated on your accounts).
