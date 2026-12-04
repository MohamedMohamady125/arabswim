import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { AuthProvider } from './context/AuthContext'
import { FeaturesProvider } from './context/FeaturesContext'
import { isNative, platform } from './native/platform'
import { initTokenCache } from './native/storage'
import { installExternalLinkHandler } from './native/externalLinks'
import './theme.css'
import './audit-chrome.css'
import './audit-meets.css'
import './audit-profiles.css'
import './audit-tables.css'
import './audit-live.css'
import './audit-calendar.css'
import './audit-qt.css'
import './audit-predictions.css'

const BRAND_NAVY = '#102e56'

function renderApp() {
  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <AuthProvider>
        <FeaturesProvider>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </FeaturesProvider>
      </AuthProvider>
    </StrictMode>,
  )
}

async function bootNative() {
  document.documentElement.dataset.native = ''
  installExternalLinkHandler()
  // Load persisted tokens into the sync cache BEFORE first render, so
  // AuthProvider's getToken() sees a logged-in session on a cold start, and
  // load the native-only CSS layer (a separate chunk the web never loads).
  // A failure here must NEVER brick the launch: render anyway (worst case the
  // user starts logged out / unstyled) rather than leave a frozen splash.
  try {
    await initTokenCache()
    await import('./app-native.css')
  } catch (e) {
    console.error('[native boot] setup failed, rendering anyway', e)
  }
  renderApp()
  // After first paint: brand the status bar and dismiss the splash so the
  // user never sees a white flash. Best-effort and isolated so a plugin hiccup
  // can't keep the splash up.
  try {
    const [{ StatusBar, Style }, { SplashScreen }] = await Promise.all([
      import('@capacitor/status-bar'),
      import('@capacitor/splash-screen'),
    ])
    try {
      await StatusBar.setStyle({ style: Style.Dark }) // light text on navy
      if (platform === 'android') {
        await StatusBar.setBackgroundColor({ color: BRAND_NAVY })
      }
    } catch { /* status bar unavailable */ }
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        SplashScreen.hide().catch(() => { /* no splash */ })
      })
    })
  } catch { /* status-bar / splash plugins unavailable */ }
}

if (isNative) {
  bootNative()
} else {
  renderApp()
}
