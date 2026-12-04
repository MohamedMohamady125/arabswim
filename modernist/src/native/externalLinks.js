import { Browser } from '@capacitor/browser'

// In a native WebView, an external <a> (target=_blank, a different host, or a
// file download like a result PDF) would either do nothing or navigate the app
// itself out to the external site — trapping the user with no way back. Open all
// such links in the system in-app browser instead. Same-origin SPA links fall
// through to React Router untouched.
//
// Called once at native boot (src/main.jsx). No-op on web.
export function installExternalLinkHandler() {
  document.addEventListener(
    'click',
    (e) => {
      // respect modified clicks and already-handled events
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey) return
      const a = e.target?.closest?.('a[href]')
      if (!a) return
      const href = a.getAttribute('href')
      if (!href) return

      // mailto:/tel:/sms: → hand to the OS
      if (/^(mailto:|tel:|sms:)/i.test(href)) return

      let url
      try {
        url = new URL(href, window.location.href)
      } catch {
        return
      }
      if (url.protocol !== 'http:' && url.protocol !== 'https:') return

      // Same-host links are internal SPA navigation — leave them to React Router,
      // even when they declare target=_blank (a new browser tab is meaningless
      // inside the app, and opening http://localhost/... would show nothing).
      // Only a genuinely different host is external.
      if (url.host === window.location.host) return

      e.preventDefault()
      Browser.open({ url: url.href }).catch(() => {
        // last resort: let the OS try
        window.open(url.href, '_system')
      })
    },
    true, // capture, so we run before React Router's link handling
  )
}
