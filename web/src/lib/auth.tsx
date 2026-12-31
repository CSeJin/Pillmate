"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { ApiError, api, setCsrfToken, type Member } from "@/lib/api";

type AuthState =
  | { status: "loading"; member: null }
  | { status: "authenticated"; member: Member }
  | { status: "anonymous"; member: null };

type AuthContextValue = AuthState & {
  login: (email: string, password: string) => Promise<void>;
  /** 로그인 API 밖에서 세션을 받은 경우 (카카오 첫 가입 #182) */
  adopt: (member: Member) => void;
  logout: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading", member: null });

  useEffect(() => {
    let alive = true;
    api
      .me()
      .then((member) => {
        if (!alive) return;
        setCsrfToken(member.csrf_token);
        setState({ status: "authenticated", member });
      })
      .catch((error: unknown) => {
        if (!alive) return;
        setCsrfToken(null);
        // 로그인 만료가 아닌 오류(서버 꺼짐 등)도 익명으로 둔다. 로그인 화면이 오류를 다시 보여 준다
        if (!(error instanceof ApiError)) console.error(error);
        setState({ status: "anonymous", member: null });
      });
    return () => {
      alive = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const member = await api.login(email, password);
    setCsrfToken(member.csrf_token);
    setState({ status: "authenticated", member });
  }, []);

  const adopt = useCallback((member: Member) => {
    setCsrfToken(member.csrf_token);
    setState({ status: "authenticated", member });
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setCsrfToken(null);
      setState({ status: "anonymous", member: null });
    }
  }, []);

  const value = useMemo(() => ({ ...state, login, adopt, logout }), [state, login, adopt, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth는 AuthProvider 안에서만 쓴다");
  return value;
}
