import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  getMe, isChallenge, refreshSession, setRefreshable, setRefreshedHandler, setUnauthorizedHandler, signIn as apiSignIn,
  signInDemo, signOutServer, type Me, type MfaChallenge, type Session,
} from "../shared/api/client";

export type Console = "app" | "admin";

export interface AuthState {
  token: string | null;
  me: Me | null;
  /** loading: reading a kept session; ready: signed in; signed_out: show the sign-in page. */
  status: "loading" | "ready" | "signed_out";
  /** Why the last session ended ("expired"), so the sign-in page can say it. */
  ended: "expired" | null;
  error: unknown;
  /** A session, or the second step the server asks for first (an app code, or setting the app up). */
  signIn: (username: string, password: string, console: Console) => Promise<MfaChallenge | null | void>;
  signInDemo: (key: string, space?: "sample" | "own") => Promise<void>;
  /** A session the server already gave (an accepted invitation). Optional: tests build the context by hand. */
  startWith?: (session: Session) => Promise<void>;
  /** A Teriaq support session opened from the owner console: kept in this tab only (sessionStorage). */
  startSupport?: (token: string, expiresIn: number) => Promise<void>;
  signOut: () => void;
}

export const AuthContext = createContext<AuthState>({
  token: null,
  me: null,
  status: "loading",
  ended: null,
  error: null,
  signIn: async () => {},
  signInDemo: async () => {},
  startWith: async () => {},
  startSupport: async () => {},
  signOut: () => {},
});

/** The organization's admin and a branch admin both manage people (a branch admin only their branches'). */
export const isManager = (role?: string | null) => role === "admin" || role === "branch_admin";
/** Staff and managers may save and delete name mappings and upload; viewers only look. */
export const canMapNames = (role?: string | null) => role === "operator" || isManager(role);
/** The admin console is shown only to a manager's session that came through the admin sign-in. */
export const inAdminConsole = (me?: Me | null) => me?.console === "admin" && isManager(me.role);

export const useAuth = () => useContext(AuthContext);

const STORAGE_KEY = import.meta.env.VITE_TARGET === "control" ? "teriaq.control.session" : "rcm.session";
// a support session belongs to the tab it was opened in: the owner's own session (localStorage) stays as it was
const SUPPORT_KEY = "rcm.support";

interface Kept {
  token: string;
  expires: number; // epoch milliseconds
}

function readKept(): (Kept & { support: boolean }) | null {
  try {
    const support = window.sessionStorage.getItem(SUPPORT_KEY);
    const tab = support ? (JSON.parse(support) as Kept) : null;
    if (tab && typeof tab.token === "string" && tab.expires > Date.now()) return { ...tab, support: true };
    const raw = window.localStorage.getItem(STORAGE_KEY);
    const kept = raw ? (JSON.parse(raw) as Kept) : null;
    return kept && typeof kept.token === "string" && kept.expires > Date.now() ? { ...kept, support: false } : null;
  } catch {
    return null;
  }
}

/** A support session lives in this tab only and is never renewed from the owner's own refresh cookie. */
function inSupportTab(): boolean {
  try {
    return window.sessionStorage.getItem(SUPPORT_KEY) != null;
  } catch {
    return false;
  }
}

function keep(session: Session | null, support = false): void {
  try {
    if (session) {
      const kept: Kept = { token: session.access_token, expires: Date.now() + session.expires_in * 1000 };
      window[support ? "sessionStorage" : "localStorage"].setItem(support ? SUPPORT_KEY : STORAGE_KEY, JSON.stringify(kept));
    } else if (window.sessionStorage.getItem(SUPPORT_KEY)) {
      window.sessionStorage.removeItem(SUPPORT_KEY);  // ending a support tab never signs the owner out elsewhere
    } else {
      window.localStorage.removeItem(STORAGE_KEY);
    }
  } catch {
    // Storage can be blocked (private mode, policy); the session then lasts until the page is closed.
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [ended, setEnded] = useState<AuthState["ended"]>(null);
  const [error, setError] = useState<unknown>(null);
  const live = useRef(true);

  const signOut = useCallback(() => {
    if (!inSupportTab()) void signOutServer();  // ending a support tab never signs the owner out
    setRefreshable(null);
    keep(null);
    setToken(null);
    setMe(null);
    setEnded(null);
    setStatus("signed_out");
  }, []);

  const start = useCallback(async (session: Session, support = false) => {
    const who = await getMe(session.access_token);
    keep(session, support);
    // a demo session is never renewed (the server holds no refresh cookie for it); a support tab's never here
    setRefreshable(support ? null : session.access_token);
    if (!live.current) return;
    setToken(session.access_token);
    setMe(who);
    setEnded(null);
    setError(null);
    setStatus("ready");
  }, []);

  useEffect(() => {
    live.current = true;
    const kept = readKept();
    if (kept && !kept.support) setRefreshable(kept.token);
    // a kept session that ended (yesterday's shift) is renewed from the refresh cookie before the sign-in page shows
    const opening: Promise<string | null> = kept ? Promise.resolve(kept.token)
      : inSupportTab() ? Promise.resolve(null)
      : refreshSession().then((session) => {
        if (!session) return null;
        keep(session);
        setRefreshable(session.access_token);
        return session.access_token;
      });
    opening
      .then(async (opened) => {
        if (!opened) {
          if (live.current) setStatus("signed_out");
          return;
        }
        const who = await getMe(opened);  // a 401 here is renewed by the client (the handler below keeps the new one)
        if (!live.current) return;
        setToken((current) => current ?? opened);
        setMe(who);
        setStatus("ready");
      })
      .catch(() => {
        if (!live.current) return;
        keep(null);
        setStatus("signed_out");
      });
    return () => {
      live.current = false;
    };
  }, []);

  useEffect(() => {
    // a call renewed the session on its own (rcm.api.grants): keep the new one and use it from now on
    setRefreshedHandler((session) => {
      keep(session);
      if (live.current) setToken(session.access_token);
    });
    return () => setRefreshedHandler(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      keep(null);
      setToken(null);
      setMe(null);
      setEnded("expired");
      setStatus("signed_out");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  const signIn = useCallback(async (username: string, password: string, console: Console) => {
    setError(null);
    try {
      const answer = await apiSignIn(username, password, console);
      if (isChallenge(answer)) return answer;  // the second step (or setting it up) comes first
      await start(answer);
      return null;
    } catch (e) {
      setError(e);
      throw e;
    }
  }, [start]);

  const demo = useCallback(async (key: string, space: "sample" | "own" = "sample") => {
    setError(null);
    try {
      await start(await signInDemo(key, space));
    } catch (e) {
      setError(e);
      throw e;
    }
  }, [start]);

  const startWith = useCallback(async (session: Session) => { await start(session); }, [start]);
  const startSupport = useCallback(async (supportToken: string, expiresIn: number) => {
    await start({ access_token: supportToken, token_type: "bearer", expires_in: expiresIn, role: "admin", console: "admin" }, true);
  }, [start]);

  const value = useMemo<AuthState>(
    () => ({ token, me, status, ended, error, signIn, signInDemo: demo, startWith, startSupport, signOut }),
    [token, me, status, ended, error, signIn, demo, startWith, startSupport, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
