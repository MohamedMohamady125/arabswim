import axios from 'axios'
import { getToken, getRefresh, setAccess, setTokens, clearTokens } from '../native/storage'

// Public reads for everyone; JWT attached when the admin is signed in.
const API_BASE =
  import.meta.env.VITE_API_URL ||
  'https://arabswim-backend-production.up.railway.app/api/v1'

const api = axios.create({ baseURL: API_BASE })

api.interceptors.request.use((config) => {
  const token = getToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// One refresh in flight at a time. A page load fires many requests at once;
// when the access token has expired they all 401 together, and each used to
// POST /auth/refresh/ with the SAME refresh token. The first call rotates and
// blacklists that token, so every other call 401s, falls through, clears the
// tokens and logs the user out — a guaranteed logout every access-token
// expiry. All concurrent 401s must share one refresh request.
let refreshing = null

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401) {
      const refreshToken = getRefresh()
      if (refreshToken && !error.config._retry) {
        error.config._retry = true
        try {
          if (!refreshing) {
            refreshing = axios
              .post(`${API_BASE}/auth/refresh/`, { refresh: refreshToken })
              .finally(() => { refreshing = null })
          }
          const res = await refreshing
          // Backend rotates refresh tokens (ROTATE_REFRESH_TOKENS) and blacklists
          // the old one, so persist the new refresh token when one comes back —
          // otherwise the next refresh uses a blacklisted token and logs us out.
          if (res.data.refresh) setTokens(res.data.access, res.data.refresh)
          else setAccess(res.data.access)
          error.config.headers.Authorization = `Bearer ${res.data.access}`
          return api(error.config)
        } catch { /* fall through to the anonymous retry below */ }
      }
      // Refresh impossible (no/dead refresh token): the stored login is
      // dead. Without this, the stale Bearer header 401s EVERY request —
      // including public reads — and the whole site renders empty until
      // localStorage is cleared by hand. Drop the tokens and retry the
      // request anonymously; public pages work logged-out, and admin-only
      // calls surface their own errors.
      // Gate on the request's OWN header, not localStorage: a page load fires
      // many requests at once and the first anonymous retry clears the
      // tokens — the rest must still retry, not reject.
      if (error.config.headers?.Authorization && !error.config._retryAnon) {
        clearTokens()
        error.config._retryAnon = true
        delete error.config.headers.Authorization
        return api(error.config)
      }
    }
    return Promise.reject(error)
  }
)

export default api
export { API_BASE }
