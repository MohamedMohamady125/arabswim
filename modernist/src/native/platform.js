import { Capacitor } from '@capacitor/core'

// True only inside the native iOS/Android WebView (Capacitor). In a normal
// browser this is false, so every native-only branch stays dormant on the web.
export const isNative = Capacitor.isNativePlatform()

// 'ios' | 'android' | 'web'
export const platform = Capacitor.getPlatform()
