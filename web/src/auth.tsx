import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, devToken, errorMessage, getMe, type Me } from "./api/client";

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

export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [error, setError] = useState<string | null>(null);

  const applyToken = useCallback(async (t: string) => {
    try {
      const m = await getMe(t);
      setTokenState(t);
      setMe(m);
      setError(null);
      setStatus("ready");
    } catch (e) {
      setError(errorMessage(e));
      setStatus("needs_token");
    }
  }, []);

  useEffect(() => {
    let alive = true;
    devToken()
      .then((r) => { if (alive) void applyToken(r.access_token); })
      .catch((e) => {
        if (!alive) return;
        if (!(e instanceof ApiError && e.status === 404)) setError(errorMessage(e));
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
