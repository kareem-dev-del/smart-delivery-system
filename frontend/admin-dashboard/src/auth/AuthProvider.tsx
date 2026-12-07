import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { SESSION_EXPIRED_EVENT } from '../api/client';
import { getCurrentUser, isAdminUser, isLoginResponse, isUser, postLogin, tokensFromResponse } from './api-client';
import type { AuthState, AuthTokens, User } from './types';

const STORAGE_KEY = 'smartdrop.auth.v1';
interface StoredAuth { tokens: AuthTokens; user?: User }
interface AuthContextValue extends AuthState {
  ready: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  updateUser: (user: User) => void;
  replaceSession: (user: User, tokens: AuthTokens) => void;
}
const AuthContext = createContext<AuthContextValue | null>(null);

function readStoredAuth(): StoredAuth | null {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null') as Partial<StoredAuth> | null;
    if (parsed?.tokens && typeof parsed.tokens.access === 'string') {
      return {
        tokens: parsed.tokens,
        ...(isUser(parsed.user) ? { user: parsed.user } : {}),
      };
    }
  } catch {
    localStorage.removeItem(STORAGE_KEY);
  }
  return null;
}

function persist(tokens: AuthTokens | null, user?: User) {
  if (!tokens) {
    localStorage.removeItem(STORAGE_KEY);
    return;
  }
  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify({ tokens, ...(user ? { user } : {}) }),
  );
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<AuthState>({ user: null, tokens: null, isAdmin: false });
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const handleExpiredSession = () => {
      persist(null);
      setAuth({ user: null, tokens: null, isAdmin: false });
      setReady(true);
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleExpiredSession);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleExpiredSession);
  }, []);

  useEffect(() => {
    let active = true;
    const stored = readStoredAuth();
    if (!stored) {
      setReady(true);
      return () => { active = false; };
    }
    if (stored.user) {
      setAuth({
        user: stored.user,
        tokens: stored.tokens,
        isAdmin: isAdminUser(stored.user),
      });
      setReady(true);
    }
    const hydrate = async () => {
      let user: User;
      try {
        user = await getCurrentUser(stored.tokens.access);
      } catch {
        if (active) {
          const current = readStoredAuth();
          if (current?.user) {
            setAuth({
              user: current.user,
              tokens: current.tokens,
              isAdmin: isAdminUser(current.user),
            });
          } else if (!current) {
            setAuth({ user: null, tokens: null, isAdmin: false });
          }
          setReady(true);
        }
        return;
      }
      if (active) {
        const currentTokens = readStoredAuth()?.tokens ?? stored.tokens;
        persist(currentTokens, user);
        setAuth({ user, tokens: currentTokens, isAdmin: isAdminUser(user) });
        setReady(true);
      }
    };
    void hydrate();
    return () => { active = false; };
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const payload: unknown = await postLogin(username, password);
    if (!isLoginResponse(payload)) throw new Error('The sign-in response did not include an access token.');
    const tokens = tokensFromResponse(payload);
    const user = isUser(payload.user)
      ? payload.user
      : await getCurrentUser(tokens.access, {
          useStoredSession: false,
          refreshSession: false,
        });
    persist(tokens, user);
    setAuth({ user, tokens, isAdmin: isAdminUser(user) });
  }, []);

  const logout = useCallback(() => {
    persist(null);
    setAuth({ user: null, tokens: null, isAdmin: false });
  }, []);

  const updateUser = useCallback((user: User) => {
    setAuth((current) => ({ ...current, user, isAdmin: isAdminUser(user) }));
  }, []);

  const replaceSession = useCallback((user: User, tokens: AuthTokens) => {
    persist(tokens);
    setAuth({ user, tokens, isAdmin: isAdminUser(user) });
  }, []);

  const value = useMemo(() => ({ ...auth, ready, login, logout, updateUser, replaceSession }), [auth, ready, login, logout, updateUser, replaceSession]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider.');
  return value;
}
