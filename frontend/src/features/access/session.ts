import type { Account } from '../../types/platform'

export interface AuthUser {
  user_id: string
  name: string
  email: string | null
}

export interface AuthSession {
  access_token: string
  token_type: string
  expires_in: number
  user: AuthUser
}

export interface AuthResponse extends AuthUser {
  access_token: string
  token_type?: string
  expires_in?: number
}

const AUTH_SESSION_KEY = 'stsd.auth.session.v1'

let unauthorizedHandler: (() => void) | null = null

function readSession(): AuthSession | null {
  try {
    const raw = localStorage.getItem(AUTH_SESSION_KEY)
    if (!raw) return null
    const value: unknown = JSON.parse(raw)
    if (!value || typeof value !== 'object') return null
    const session = value as Partial<AuthSession>
    const user = session.user as Partial<AuthUser> | undefined
    if (
      typeof session.access_token !== 'string' ||
      !session.access_token ||
      !user ||
      typeof user.user_id !== 'string' ||
      typeof user.name !== 'string' ||
      (user.email !== null && typeof user.email !== 'string')
    )
      return null
    return {
      access_token: session.access_token,
      token_type: typeof session.token_type === 'string' ? session.token_type : 'bearer',
      expires_in: typeof session.expires_in === 'number' ? session.expires_in : 0,
      user: { user_id: user.user_id, name: user.name, email: user.email ?? null },
    }
  } catch {
    return null
  }
}

export function readAuthSession(): AuthSession | null {
  return readSession()
}

export function getAccessToken(): string | null {
  return readSession()?.access_token ?? null
}

export function getStoredAuthUser(): AuthUser | null {
  return readSession()?.user ?? null
}

export function saveAuthSession(response: AuthResponse): void {
  const session: AuthSession = {
    access_token: response.access_token,
    token_type: response.token_type ?? 'bearer',
    expires_in: response.expires_in ?? 0,
    user: {
      user_id: response.user_id,
      name: response.name,
      email: response.email ?? null,
    },
  }
  try {
    localStorage.setItem(AUTH_SESSION_KEY, JSON.stringify(session))
  } catch {
    /* 本地存储不可用时仍保留内存中的登录态。 */
  }
}

export function clearAuthSession(): void {
  try {
    localStorage.removeItem(AUTH_SESSION_KEY)
  } catch {
    /* 本地存储不可用时无需清理。 */
  }
}

export function accountFromAuthUser(user: AuthUser): Account {
  return { id: user.user_id, name: user.name, email: user.email ?? '' }
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export function handleUnauthorized(): void {
  clearAuthSession()
  unauthorizedHandler?.()
}
