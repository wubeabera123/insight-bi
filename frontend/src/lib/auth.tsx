"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { api, LOGOUT_EVENT, session } from "@/lib/api";
import type { GoogleTokenResponse, Me, Organization, RegisterResponse, TokenResponse } from "@/lib/types";

interface RegisterInput {
  email: string;
  password: string;
  full_name: string;
  organization_name: string;
}

interface AuthState {
  ready: boolean; // false until we've read the token from storage
  token: string | null;
  me: Me | undefined;
  currentOrg: Organization | undefined;
  login(email: string, password: string): Promise<void>;
  /** Creates the account and sends a verification email; does NOT log in. */
  register(input: RegisterInput): Promise<RegisterResponse>;
  /** Confirms the email from the link and logs in. */
  verifyEmail(token: string): Promise<void>;
  resendVerification(email: string): Promise<string>;
  /** Exchanges Google's ID token for our token. Resolves to true for a brand-new account. */
  loginWithGoogle(credential: string): Promise<boolean>;
  /** Signs in with a token the API already issued (e.g. after creating an account from an invitation). */
  signInWithToken(accessToken: string, orgId?: string): void;
  logout(): void;
  switchOrg(id: string): void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const [ready, setReady] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [orgId, setOrgId] = useState<string | null>(null);

  useEffect(() => {
    setToken(session.getToken());
    setOrgId(session.getOrgId());
    setReady(true);
    const onLogout = () => {
      setToken(null);
      queryClient.clear();
    };
    window.addEventListener(LOGOUT_EVENT, onLogout);
    return () => window.removeEventListener(LOGOUT_EVENT, onLogout);
  }, [queryClient]);

  const { data: me } = useQuery({
    queryKey: ["me", token],
    queryFn: () => api<Me>("/auth/me"),
    enabled: !!token,
  });

  const currentOrg = me?.organizations.find((o) => o.id === orgId) ?? me?.organizations[0];

  const saveToken = useCallback(
    (t: string) => {
      session.setToken(t);
      queryClient.clear();
      setToken(t);
    },
    [queryClient],
  );

  const login = useCallback(
    async (email: string, password: string) => {
      // OAuth2 password form: the backend calls the email field "username".
      const form = new URLSearchParams({ username: email, password });
      const res = await api<TokenResponse>("/auth/login", { form });
      saveToken(res.access_token);
    },
    [saveToken],
  );

  const register = useCallback(
    (input: RegisterInput) => api<RegisterResponse>("/auth/register", { json: input }),
    [],
  );

  const verifyEmail = useCallback(
    async (token: string) => {
      const res = await api<TokenResponse>("/auth/verify-email", { json: { token } });
      session.setOrgId(null);
      setOrgId(null);
      saveToken(res.access_token);
    },
    [saveToken],
  );

  const resendVerification = useCallback(
    async (email: string) => (await api<{ message: string }>("/auth/resend-verification", { json: { email } })).message,
    [],
  );

  const loginWithGoogle = useCallback(
    async (credential: string) => {
      const res = await api<GoogleTokenResponse>("/auth/google", { json: { credential } });
      session.setOrgId(null);
      setOrgId(null);
      saveToken(res.access_token);
      return res.is_new_user;
    },
    [saveToken],
  );

  const signInWithToken = useCallback(
    (accessToken: string, newOrgId?: string) => {
      session.setOrgId(newOrgId ?? null);
      setOrgId(newOrgId ?? null);
      saveToken(accessToken);
    },
    [saveToken],
  );

  const logout = useCallback(() => {
    session.clear();
    setToken(null);
    setOrgId(null);
    queryClient.clear();
  }, [queryClient]);

  const switchOrg = useCallback(
    (id: string) => {
      session.setOrgId(id);
      setOrgId(id);
      queryClient.invalidateQueries(); // refetch everything for the new organization
    },
    [queryClient],
  );

  const value = useMemo(
    () => ({ ready, token, me, currentOrg, login, register, verifyEmail, resendVerification, loginWithGoogle, signInWithToken, logout, switchOrg }),
    [ready, token, me, currentOrg, login, register, verifyEmail, resendVerification, loginWithGoogle, signInWithToken, logout, switchOrg],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
