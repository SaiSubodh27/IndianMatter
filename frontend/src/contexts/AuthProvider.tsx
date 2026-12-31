import { useCallback, useEffect, useState } from "react";
import { API_BASE_URL } from "../lib/api";
import { getAccessToken, saveAccessToken } from "../lib/session";
import { AuthContext, type UserProfile } from "./AuthContext";

async function fetchProfile(token: string, signal?: AbortSignal): Promise<UserProfile> {
  const response = await fetch(API_BASE_URL + "/api/users/profile", {
    headers: { Authorization: "Bearer " + token },
    signal,
  });
  if (!response.ok) throw new Error("Could not verify your session. Please sign in again.");
  const profile = await response.json();
  if (!profile.email) throw new Error("The account has no email address.");
  return {
    name: profile.name || profile.email.split("@")[0],
    email: profile.email,
    provider: profile.provider,
    isGoogle: profile.provider === "google" || profile.providers?.includes("google"),
    avatar: profile.github_id ? "https://avatars.githubusercontent.com/u/" + profile.github_id : undefined,
  };
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [checkingSession, setCheckingSession] = useState(() => Boolean(getAccessToken()));

  useEffect(() => {
    let controller: AbortController | undefined;
    const restore = async () => {
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      const token = getAccessToken();
      setCheckingSession(Boolean(token));
      setUser(null);
      if (!token) return;
      try {
        const profile = await fetchProfile(token, signal);
        if (!signal.aborted && token === getAccessToken()) setUser(profile);
      } catch {
        // Leave protected routes closed until the session can be verified.
      } finally {
        if (!signal.aborted) setCheckingSession(false);
      }
    };
    const onStorage = (event: StorageEvent) => {
      if (event.key === "accessToken" || event.key === null) void restore();
    };
    void restore();
    window.addEventListener("storage", onStorage);
    return () => {
      controller?.abort();
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const signIn = useCallback(async (token: string, remember: boolean) => {
    const profile = await fetchProfile(token);
    saveAccessToken(token, remember);
    setUser(profile);
  }, []);

  const signOut = () => {
    saveAccessToken(null);
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, isAuthenticated: !!user, checkingSession, signIn, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}
