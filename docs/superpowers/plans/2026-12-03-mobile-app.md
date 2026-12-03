# ArabSwim Mobile App Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Turn the existing `modernist/` web app into a native iOS + Android app via Capacitor, matching the site's theme with native navigation/spacing, built and archive-ready; store submission is a documented checklist gated on your developer accounts.

**Architecture:** Capacitor wraps the Vite `dist/` build as a native WebView app. All native behavior is gated behind `Capacitor.isNativePlatform()` / `html[data-native]`, so the browser site is unchanged. Same Railway API, same theme tokens.

**Tech Stack:** Capacitor 6, React 19 + Vite (existing), Xcode (iOS), Android Studio/Gradle (Android).

**Spec:** `docs/superpowers/specs/2026-12-03-mobile-app-design.md`

## Global Constraints
- Brand tokens only (`theme.css`); no new colors, no second theme.
- The browser site must build and behave exactly as today (`vite build` output unchanged; native code dormant off-device).
- App id `app.arabswim.mobile`; name `ArabSwim`; theme/splash `#102e56`; iOS 14+ / Android 7+.
- No Claude attribution in commits/PRs.
- The native app is **built, not auto-deployed**; store submission needs your accounts.
- GateGuard hook active: state facts before first-touch Edit/Write/new files.

## Review Focus (verify deliberately)
- **Web build unchanged** — every native change behind `isNative`/`[data-native]`; the site still deploys and looks/works identical (Tasks 2-4).
- **Token persistence across cold restart** — Preferences-backed login survives app kill (Task 2, verified Task 6/7).
- **Safe areas on notched devices** — no content under status bar / home indicator; tab bar above home indicator (Task 3/4).
- **Android hardware back at a root tab** — backs through history then backgrounds, never blanks (Task 4, verified Task 7).
- **External links** open in system browser, never trap the WebView (Task 8).

---

### Task 1: Install & initialise Capacitor

**Files:** `modernist/package.json`, `modernist/capacitor.config.ts` (create)

**Interfaces:**
- Produces: a Capacitor project with `webDir: 'dist'`, `appId: 'app.arabswim.mobile'`, `appName: 'ArabSwim'`; plugins installed.

- [ ] **Step 1:** In `modernist/`, install `@capacitor/core @capacitor/cli @capacitor/ios @capacitor/android` and plugins `@capacitor/status-bar @capacitor/splash-screen @capacitor/app @capacitor/keyboard @capacitor/preferences @capacitor/browser` and dev `@capacitor/assets`.
- [ ] **Step 2:** `npx cap init ArabSwim app.arabswim.mobile --web-dir dist`; edit `capacitor.config.ts` — set `appName`, `appId`, `webDir: 'dist'`, `backgroundColor: '#102e56'`, SplashScreen plugin (navy bg, launchAutoHide false), StatusBar style.
- [ ] **Step 3: Verify** `npx cap --version` works and `vite build` still succeeds (`dist/` present). Expected: both exit 0.
- [ ] **Step 4: Commit** (`modernist/package.json`, `package-lock.json`, `capacitor.config.ts`).

---

### Task 2: Storage shim + token storage; web unaffected

**Files:** Create `modernist/src/native/platform.js`, `modernist/src/native/storage.js`; modify `modernist/src/api/client.js`, `modernist/src/context/AuthContext.jsx`

**Interfaces:**
- Produces: `isNative` (bool); `tokenStore` with `get(key)`, `set(key,val)`, `remove(key)` — async, Preferences on native, `localStorage` on web; a synchronous cached read for the axios interceptor.
- Consumes: none.

- [ ] **Step 1:** `platform.js` -> `export const isNative = Capacitor.isNativePlatform()`.
- [ ] **Step 2:** `storage.js` -> a token store that, on native, mirrors Preferences into an in-memory cache at boot (so the axios interceptor stays synchronous) and writes through to Preferences; on web, delegates to `localStorage`. Expose `initTokenCache()` (await before first render on native) + sync `getToken()/getRefresh()` and async `setTokens()/clearTokens()`.
- [ ] **Step 3:** `api/client.js` -> read the access/refresh token via the shim's sync getters instead of `localStorage.getItem` directly; write refreshed token via the shim. Web path identical behavior.
- [ ] **Step 4:** `AuthContext.jsx` -> login/logout use `setTokens`/`clearTokens`; initial token read uses the shim (web unchanged).
- [ ] **Step 5: Verify** `vite build` exit 0; on web, login/refresh/logout still use localStorage (grep the shim's web branch). Commit.

---

### Task 3: Native boot + `[data-native]` CSS layer

**Files:** Modify `modernist/src/main.jsx`; create `modernist/src/app-native.css`

**Interfaces:**
- Consumes: `isNative`, `initTokenCache` (Task 2).
- Produces: on native boot — `document.documentElement.dataset.native` set, token cache initialised before render, StatusBar styled navy, SplashScreen hidden after first paint; a CSS layer scoped to `html[data-native]`.

- [ ] **Step 1:** `main.jsx` -> if `isNative`, `await initTokenCache()`, set `dataset.native`, import `app-native.css`, then render; after mount call `StatusBar` navy + `SplashScreen.hide()`. Web path unchanged.
- [ ] **Step 2:** `app-native.css` -> under `html[data-native]`: apply `env(safe-area-inset-*)` padding to the app shell and bottom tab bar; bump tap targets to >=44px; tuned spacing/type scale for touch. No color changes.
- [ ] **Step 3: Verify** `vite build` exit 0; without native, `[data-native]` rules never apply (grep: every selector is scoped). Commit.

---

### Task 4: Mobile bottom tab bar + Layout integration

**Files:** Create `modernist/src/native/MobileTabBar.jsx`; modify `modernist/src/components/Layout.jsx`

**Interfaces:**
- Consumes: `isNative`; existing `NAV` groups + `FEATURE_PATHS` + features.
- Produces: `<MobileTabBar/>` (Home, Meets, Rankings, Swimmers, More) fixed bottom, safe-area padded, active-route aware; a "More" index view from `NAV`.

- [ ] **Step 1:** `MobileTabBar.jsx` -> 5 tabs (lucide icons + labels, brand tokens), `NavLink` active state, feature-flag aware; "More" -> `/more`.
- [ ] **Step 2:** `Layout.jsx` -> when `isNative`: render `<MobileTabBar/>`, hide the web header/drawer, add bottom padding so content clears the bar; a `/more` route/section listing the full grouped `NAV` (reuse the existing group data, filtered by features). Web layout unchanged.
- [ ] **Step 3:** Wire Android back via `@capacitor/app` `backButton` -> router back; at a root tab, minimize app.
- [ ] **Step 4: Verify** `vite build` exit 0; web nav unchanged (header still renders when not native). Commit.

---

### Task 5: App icon & splash from brand

**Files:** Create `modernist/resources/icon.png`, `modernist/resources/splash.png`; generated native assets

**Interfaces:** Produces iOS/Android icon + splash sets.

- [ ] **Step 1:** Create `resources/icon.png` (1024^2, navy `#102e56` field + brand mark) and `resources/splash.png` (2732^2, centered mark on navy). Source the mark from the existing favicon/logo asset.
- [ ] **Step 2:** `npx @capacitor/assets generate` -> populates iOS/Android icon + splash.
- [ ] **Step 3: Verify** generated asset catalogs exist for both platforms. Commit (resources + generated sets).

---

### Task 6: iOS project — add, configure, simulator smoke

**Files:** `modernist/ios/` (generated), `Info.plist`

- [ ] **Step 1:** `npx cap add ios`; `vite build && npx cap sync ios`.
- [ ] **Step 2:** `Info.plist` -> display name "ArabSwim", status bar style, allow the Railway API domain (scoped App Transport Security exception, not arbitrary loads).
- [ ] **Step 3: Run** on an iOS Simulator (`npx cap run ios` or open Xcode). Expected: app launches to the native tab bar; a public page loads from the API; splash shows then hides; safe areas correct.
- [ ] **Step 4:** Smoke: admin login, kill app, relaunch -> still logged in (Preferences). External link opens in Safari.
- [ ] **Step 5: Commit** (ios project; signing is set at submission).

---

### Task 7: Android project — add, configure, emulator smoke

**Files:** `modernist/android/` (generated), `AndroidManifest.xml`, network security config

- [ ] **Step 1:** `npx cap add android`; `vite build && npx cap sync android`.
- [ ] **Step 2:** Configure app label "ArabSwim", status bar color navy, a network security config permitting the Railway API over HTTPS; set `android:scheme`.
- [ ] **Step 3: Run** on an Android emulator (`npx cap run android`). Expected: launches to tab bar; public page loads; splash; safe areas.
- [ ] **Step 4:** Smoke: admin login persists across cold restart; **hardware back** backs through history then backgrounds at a root tab; external link opens in Chrome.
- [ ] **Step 5: Commit** (android project).

---

### Task 8: Native polish + full smoke

**Files:** `modernist/src/native/*`, `app-native.css` as needed

- [ ] **Step 1:** External links (`<a target="_blank">`, result PDFs, socials) open via `@capacitor/browser` in native; keyboard inset handling; status-bar overlap fixes found in Task 6/7.
- [ ] **Step 2: Verify** both platforms: navigation across all five tabs; a meet page, a swimmer page, rankings load; admin-only actions reachable when logged in; no WebView-trapping links; no safe-area regressions.
- [ ] **Step 3: Commit.**

---

### Task 9: Web regression + store-submission checklist (human steps drafted, not run)

**Files:** Create `docs/mobile/RELEASE.md`

- [ ] **Step 1: Web regression:** `cd modernist && vite build` clean; deploy the site as usual (Firebase + push) and confirm it is unchanged — native code is dormant in the browser.
- [ ] **Step 2:** Write `docs/mobile/RELEASE.md`: the exact human steps — Apple Developer enrolment + signing + TestFlight + App Store Connect listing; Google Play Console + keystore generation command + internal testing + Play listing; screenshot set (generated from simulator/emulator), description draft, privacy-policy URL, category. Each build: `vite build && npx cap sync && open ios / ./gradlew bundleRelease`.
- [ ] **Step 3:** Final report: what runs on simulators/emulators now, and the precise remaining human actions to publish. Commit.

---

## Notes on verification
Native tasks can't use the Django/JS unit runners; their gate is **`vite build` clean + the app running on a simulator/emulator with the smoke checks above**, each observed in-session. The web build staying identical is the hard guard that the site is untouched.

## Execution method
Recommended: **Native (inline, superpowers:executing-plans)** — the tasks are sequential infrastructure setup with tight interfaces (each builds on the Capacitor project), cheaper to keep coherent in one context; the risk (breaking the web build) is caught by `vite build` at every task.
