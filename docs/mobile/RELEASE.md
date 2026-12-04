# ArabSwim Mobile — Build & Release Guide

The mobile app is the ArabSwim web app (`modernist/`) wrapped with **Capacitor 7**
as a native **iOS + Android** app. Same theme, same features, same Railway API.
Native behaviour is gated behind `Capacitor.isNativePlatform()` / `html[data-native]`,
so the browser site is unchanged.

- **App name:** ArabSwim
- **Bundle / application id:** `app.arabswim.mobile`
- **Brand / splash / status bar:** navy `#102e56`
- **Min OS:** iOS 14+, Android 7+ (Capacitor 7 defaults)
- API calls go through **CapacitorHttp** (native HTTP), so there is no CORS
  dependency on the backend.

> **Data visibility:** the backend gates all data behind auth until launch
> (pre-launch lock). Until the site launches, or until an **admin signs in**,
> the app shows the "launching soon" screen and list pages show empty/error
> states — exactly like the website. This is expected, not an app bug.

---

## 0. One-time tooling (already set up on this machine)

- **iOS:** macOS + Xcode (26.x), CocoaPods. Run on a Mac.
- **Android:** Android Studio + SDK (API 35), JDK 21. `ANDROID_HOME` =
  `~/Library/Android/sdk`.
- Node 20+ (23 here). From `modernist/`: `npm install` already run; Capacitor
  and plugins are in `package.json`.

## 1. Rebuild the app after any web change

From `modernist/`:

```bash
npx vite build            # build the web app into dist/
npx cap sync              # copy dist/ + plugins into ios/ and android/
```

To refresh the app icon / splash after changing `assets/`:

```bash
npx capacitor-assets generate        # both platforms (or --ios / --android)
```

## 2. Run on a simulator / emulator (no account needed)

```bash
# iOS
npx cap run ios            # pick a simulator, or --target <udid>

# Android  (emulator must be running, or a device plugged in)
npx cap run android --target <emulator-id>
```

Smoke checklist (both platforms): launches to the bottom tab bar
(Home · Meets · Rankings · Swimmers · More); tabs navigate; status bar is navy
with light icons; content clears the notch and the home indicator; Android
hardware back walks history then backgrounds the app; an external link opens in
the system browser; after an admin login, killing and relaunching the app keeps
you logged in.

---

## 3. iOS — App Store submission (YOUR account + signing)

**Prerequisite:** Apple Developer Program membership (**$99/yr**) at
<https://developer.apple.com/programs/>.

1. **Open the project:** `npx cap open ios` (opens `ios/App/App.xcworkspace` in Xcode).
2. **Signing:** select the `App` target → *Signing & Capabilities* → check
   *Automatically manage signing* → choose your Team. Xcode provisions the
   `app.arabswim.mobile` bundle id.
3. **Version/build:** set *Marketing Version* (e.g. `1.0.0`) and *Build* (e.g. `1`).
4. **Archive:** Xcode → *Product ▸ Destination ▸ Any iOS Device*, then
   *Product ▸ Archive*.
5. **Upload:** in the Organizer, *Distribute App ▸ App Store Connect ▸ Upload*.
6. **TestFlight:** at <https://appstoreconnect.apple.com> the build appears under
   TestFlight after processing; add yourself/testers to try it on a real device.
7. **App Store listing:** create the app record (name *ArabSwim*, bundle id
   `app.arabswim.mobile`), fill description, keywords, category *Sports*,
   support URL, **privacy policy URL** (required), and upload screenshots
   (see §5). Submit for review.

## 4. Android — Google Play submission (YOUR account + keystore)

**Prerequisite:** Google Play Console account (**$25 one-time**) at
<https://play.google.com/console>.

1. **Generate an upload keystore (once — keep the password safe, never commit it):**
   ```bash
   keytool -genkey -v -keystore ~/arabswim-upload.keystore \
     -alias arabswim -keyalg RSA -keysize 2048 -validity 10000
   ```
2. **Point Gradle at it** — create `android/keystore.properties` (git-ignored):
   ```properties
   storeFile=/Users/you/arabswim-upload.keystore
   storePassword=********
   keyAlias=arabswim
   keyPassword=********
   ```
   and wire it into `android/app/build.gradle` `signingConfigs`/`release`
   (standard Capacitor/Android signing setup — Android Studio can do this via
   *Build ▸ Generate Signed Bundle*).
3. **Set version** in `android/app/build.gradle` (`versionCode`, `versionName`).
4. **Build the release bundle:**
   ```bash
   cd android && ./gradlew bundleRelease
   # output: android/app/build/outputs/bundle/release/app-release.aab
   ```
   (or Android Studio → *Build ▸ Generate Signed App Bundle*.)
5. **Play Console:** create the app, upload the `.aab` to *Internal testing*
   first, add testers, verify on a device.
6. **Listing:** short/long description, category *Sports*, screenshots (§5),
   **privacy policy URL** (required), content rating questionnaire, data-safety
   form. Promote to Production when ready.

## 5. Store listing assets

- **Screenshots:** capture from the simulator/emulator once data is live
  (post-launch, or signed in as admin):
  - iOS: `xcrun simctl io <udid> screenshot shot.png`
  - Android: `adb exec-out screencap -p > shot.png`
  Provide the sizes each store requests (iPhone 6.7"/6.5", a 7"/10" Android set).
- **Icon:** generated from `modernist/assets/icon-only.png` (navy + brand roundel).
- **Description (draft):** "ArabSwim — results, records and rankings for Arab
  swimming. Every meet, every swimmer, one home. Browse championships, live
  results, records, medal tables, rankings and swimmer profiles across the Arab
  world."
- **Privacy policy:** host a short policy (the app stores only a login token on
  the device and talks to the ArabSwim API) and use its URL in both stores.

## 6. Notes & gotchas

- **Keep the web and app in sync:** every app build starts from `vite build`, so
  shipping a web change to the app is just §1 + the store upload. The website
  itself deploys as usual (Firebase/Vercel) and is unaffected by the native code.
- **Never commit** the keystore or `keystore.properties` (both git-ignored).
- **`capacitor://localhost`** is the iOS WebView origin; CapacitorHttp means the
  backend does **not** need a CORS entry for it. If you ever disable CapacitorHttp,
  add `capacitor://localhost` and `https://localhost` to the backend CORS allowlist.
- **Bundle id is fixed** at `app.arabswim.mobile`; changing it after first
  submission means a new app record in both stores.
