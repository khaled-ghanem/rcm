import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, devToken, errorMessage, getMe, type Me } from "./api/client";
import { useT } from "./i18n";

export interface AuthState {
  token: string | null;
  me: Me | null;
  status: "loading" | "ready" | "needs_token";
  error: string | null;
  setToken: (t: string) => void;
}

export const AuthContext = createContext<AuthState>({
  token: null,
  me: null,
  status: "loading",
  error: null,
  setToken: () => {},
});

/** Operators (and admins) may save and delete name mappings; other roles only look. */
export const canMapNames = (role?: string | null) => role === "operator" || role === "admin";

export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [rawError, setRawError] = useState<unknown>(null);
  const t = useT();
  // Keep the raw error so the message follows the current language.
  const error = useMemo(() => (rawError == null ? null : errorMessage(rawError, t)), [rawError, t]);

  const applyToken = useCallback(async (t: string) => {
    try {
      const m = await getMe(t);
      setTokenState(t);
      setMe(m);
      setRawError(null);
      setStatus("ready");
    } catch (e) {
      setRawError(e);
      setStatus("needs_token");
    }
  }, []);

  useEffect(() => {
    let alive = true;
    devToken()
      .then((r) => { if (alive) void applyToken(r.access_token); })
      .catch((e) => {
        if (!alive) return;
        if (!(e instanceof ApiError && e.status === 404)) setRawError(e);
        setStatus("needs_token");
      });
    return () => {
      alive = false;
    };
  }, [applyToken]);

  const value = useMemo<AuthState>(
    () => ({ token, me, status, error, setToken: (t) => void applyToken(t.trim()) }),
    [token, me, status, error, applyToken],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
