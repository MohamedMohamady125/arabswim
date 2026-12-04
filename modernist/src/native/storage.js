import { Preferences } from '@capacitor/preferences'
import { isNative } from './platform'

// Token storage shim.
//
// Web: delegates straight to localStorage, byte-for-byte identical to the
// original behaviour — tokens read/written synchronously on every call.
//
// Native: localStorage inside a WebView is not reliably durable across app
// restarts, so the source of truth is @capacitor/preferences. Preferences is
// async, but the axios REQUEST interceptor must stay synchronous — so on boot
// we mirror Preferences into an in-memory cache (initTokenCache, awaited before
// first render in main.jsx) and serve sync reads from it, writing through to
// Preferences on every change. The cache is updated synchronously before the
// async persistence promise, so a read right after a write is always correct.

const ACCESS = 'access_token'
const REFRESH = 'refresh_token'

const cache = { [ACCESS]: null, [REFRESH]: null }

// Native only: load persisted tokens into the sync cache. No-op on web.
export async function initTokenCache() {
  if (!isNative) return
  const [a, r] = await Promise.all([
    Preferences.get({ key: ACCESS }),
    Preferences.get({ key: REFRESH }),
  ])
  cache[ACCESS] = a.value ?? null
  cache[REFRESH] = r.value ?? null
}

export function getToken() {
  return isNative ? cache[ACCESS] : localStorage.getItem(ACCESS)
}

export function getRefresh() {
  return isNative ? cache[REFRESH] : localStorage.getItem(REFRESH)
}

// Update just the access token (used by the refresh interceptor).
export function setAccess(access) {
  if (isNative) {
    cache[ACCESS] = access
    return Preferences.set({ key: ACCESS, value: access })
  }
  localStorage.setItem(ACCESS, access)
  return Promise.resolve()
}

export function setTokens(access, refresh) {
  if (isNative) {
    cache[ACCESS] = access
    cache[REFRESH] = refresh
    return Promise.all([
      Preferences.set({ key: ACCESS, value: access }),
      Preferences.set({ key: REFRESH, value: refresh }),
    ])
  }
  localStorage.setItem(ACCESS, access)
  localStorage.setItem(REFRESH, refresh)
  return Promise.resolve()
}

export function clearTokens() {
  if (isNative) {
    cache[ACCESS] = null
    cache[REFRESH] = null
    return Promise.all([
      Preferences.remove({ key: ACCESS }),
      Preferences.remove({ key: REFRESH }),
    ])
  }
  localStorage.removeItem(ACCESS)
  localStorage.removeItem(REFRESH)
  return Promise.resolve()
}
