import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, setToken, getToken } from "../lib/api";
import type { User } from "../lib/types";

interface AuthContextValue {
  user: User | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<User>;
  register: (payload: { username: string; password: string; display_name?: string }) => Promise<User>;
  logout: (message?: string) => void;
  refresh: () => Promise<void>;
  setUser: (u: User | null) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setUser(null);
      setLoading(false);
      return;
    }
    try {
      const res = await api<{ user: User }>("/api/auth/me", { skipAuthEvent: true });
      setUser(res.user);
    } catch {
      setToken(null);
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const onUnauthorized = () => {
      setToken(null);
      setUser(null);
    };
    window.addEventListener("atp:unauthorized", onUnauthorized);
    return () => window.removeEventListener("atp:unauthorized", onUnauthorized);
  }, [refresh]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await api<{ token: string; user: User }>("/api/auth/login", { method: "POST", body: { username, password }, skipAuthEvent: true });
    setToken(res.token);
    setUser(res.user);
    return res.user;
  }, []);

  const register = useCallback(async (payload: { username: string; password: string; display_name?: string }) => {
    const res = await api<{ token: string; user: User }>("/api/auth/register", { method: "POST", body: payload, skipAuthEvent: true });
    setToken(res.token);
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback((message?: string) => {
    setToken(null);
    setUser(null);
    try {
      sessionStorage.setItem("atp_login_notice", message || "");
    } catch {
      /* ignore */
    }
  }, []);

  const value = useMemo(() => ({ user, loading, login, register, logout, refresh, setUser }), [user, loading, login, register, logout, refresh]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
