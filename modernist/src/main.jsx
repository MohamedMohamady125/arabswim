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
  // Load persisted tokens into the sync cache BEFORE first render, so
  // AuthProvider's getToken() sees a logged-in session on a cold start.
  await initTokenCache()
  document.documentElement.dataset.native = ''
  // Native-only CSS layer (safe areas, touch sizing); a separate chunk the
  // web build never loads.
  await import('./app-native.css')
  installExternalLinkHandler()
  renderApp()
  // After first paint: brand the status bar and dismiss the splash so the
  // user never sees a white flash.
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
}

if (isNative) {
  bootNative()
} else {
  renderApp()
}
