import { createContext, useContext } from "react";

export interface UserProfile {
  name: string;
  email: string;
  avatar?: string;
  isGoogle?: boolean;
  provider?: "google" | "email" | "github";
}

interface AuthContextType {
  isAuthenticated: boolean;
  checkingSession: boolean;
  user: UserProfile | null;
  signIn: (token: string, remember: boolean) => Promise<void>;
  signOut: () => void;
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
