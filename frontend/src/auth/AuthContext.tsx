import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { AxiosError } from 'axios';
import { api, tokenStore } from '../api/client';
import type { User } from '../api/types';

/** Reads iat/exp from a JWT without verifying it (the server verifies; this is only for timing). */
function tokenClaims(token: string | null): { iat: number; exp: number } | null {
  if (!token) return null;
  try {
    const b64 = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const p = JSON.parse(atob(b64.padEnd(b64.length + ((4 - (b64.length % 4)) % 4), '=')));
    return typeof p.exp === 'number' && typeof p.iat === 'number' ? { iat: p.iat, exp: p.exp } : null;
  } catch {
    return null;
  }
}

interface AuthState {
  user: User | null;
  loading: boolean;
  /** Signed in, but the server could not be reached to load the session (not a sign-out). */
  serverDown: boolean;
  mustChangePassword: boolean;
  login: (username: string, password: string, replaceSession?: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  can: (permission: string) => boolean;
  setMustChangePassword: (v: boolean) => void;
}

const AuthContext = createContext<AuthState | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [mustChangePassword, setMustChangePassword] = useState(sessionStorage.getItem('lrrms_mcp') === '1');

  const [serverDown, setServerDown] = useState(false);

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) {
      setUser(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setServerDown(false);
    // Only a 401 means the session is gone. Anything else (backend restarting, proxy error, network) is retried,
    // so a short outage does not sign the user out: waits of 1, 2, 4, 8 and 8 s cover a dev --reload or a deploy.
    for (let attempt = 0; ; attempt++) {
      try {
        const { data } = await api.get<User>('/auth/me');
        setUser(data);
        break;
      } catch (e) {
        if ((e as AxiosError).response?.status === 401) {
          tokenStore.clear();
          setUser(null);
          break;
        }
        if (attempt >= 5) {
          setServerDown(true);
          break;
        }
        await new Promise((r) => setTimeout(r, 1000 * 2 ** Math.min(attempt, 3)));
      }
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Sliding session: while the user is active, renew the token before it expires.
  // If the user is idle, no renewal happens and the session ends after the token lifetime.
  const lastActivity = useRef(Date.now());
  const lastRenewal = useRef(Date.now());
  useEffect(() => {
    if (!user) return;
    const markActive = () => {
      lastActivity.current = Date.now();
    };
    const events = ['mousedown', 'keydown', 'scroll', 'touchstart', 'mousemove'] as const;
    events.forEach((e) => window.addEventListener(e, markActive, { passive: true }));
    const checkOnReturn = () => {
      if (document.visibilityState === 'visible' && tokenStore.get()) {
        void api.get<User>('/auth/me').then(({ data }) => setUser(data))
          .catch(() => { /* the interceptor handles an ended session */ });
      }
    };
    document.addEventListener('visibilitychange', checkOnReturn);
    lastRenewal.current = Date.now();

    const timer = window.setInterval(async () => {
      const originalToken = tokenStore.get();
      const claims = tokenClaims(originalToken);
      if (!claims) return;
      const now = Date.now() / 1000;
      const lifetime = claims.exp - claims.iat;
      const activeSinceRenewal = lastActivity.current > lastRenewal.current;
      // Renew once past half the lifetime, if there was activity since the last renewal.
      if (activeSinceRenewal && claims.exp - now < lifetime / 2 && claims.exp > now) {
        try {
          const { data } = await api.post('/auth/refresh');
          if (tokenStore.get() !== originalToken) return;
          tokenStore.set(data.access_token);
          lastRenewal.current = Date.now();
        } catch {
          /* a 401 is handled by the api interceptor (redirects to login) */
        }
      }
    }, 30_000);

    return () => {
      events.forEach((e) => window.removeEventListener(e, markActive));
      document.removeEventListener('visibilitychange', checkOnReturn);
      window.clearInterval(timer);
    };
  }, [user]);

  const login = async (username: string, password: string, replaceSession?: string) => {
    const body = new URLSearchParams({ username, password });
    if (replaceSession) body.set('replace_session', replaceSession);
    const { data } = await api.post('/auth/login', body, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    });
    tokenStore.set(data.access_token);
    sessionStorage.setItem('lrrms_mcp', data.must_change_password ? '1' : '0');
    setMustChangePassword(Boolean(data.must_change_password));
    setUser(data.user);
  };

  const logout = async () => {
    try {
      await api.post('/auth/logout');
    } catch {
      /* token may already be expired */
    }
    tokenStore.clear();
    sessionStorage.removeItem('lrrms_mcp');
    setUser(null);
  };

  const can = (p: string) => Boolean(user?.permissions.includes(p));

  const setMcp = (v: boolean) => {
    sessionStorage.setItem('lrrms_mcp', v ? '1' : '0');
    setMustChangePassword(v);
  };

  return (
    <AuthContext.Provider
      value={{ user, loading, serverDown, mustChangePassword, login, logout, refresh, can, setMustChangePassword: setMcp }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
