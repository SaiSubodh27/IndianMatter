import { API_BASE_URL } from "../../lib/api";
import { useState, useEffect } from "react";
import { Link, useNavigate, useLocation } from "react-router-dom";
import {
  Mail,
  Lock,
  Eye,
  EyeOff,
  ArrowRight,
  Sun,
  AlertCircle,
  Menu,
} from "lucide-react";
import { useAuth } from "../../contexts/AuthContext";

export default function SignInPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { isAuthenticated, signIn } = useAuth();
  const [showPassword, setShowPassword] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(true);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  const [registering, setRegistering] = useState(false);
  const [otpStep, setOtpStep] = useState(false);
  const [otpEmail, setOtpEmail] = useState("");
  const [otpCode, setOtpCode] = useState("");
  const [infoMsg, setInfoMsg] = useState("");
  const [providers, setProviders] = useState({ google: false, github: false });
  useEffect(() => {
    const controller = new AbortController();
    fetch(API_BASE_URL + "/api/auth/providers", { signal: controller.signal })
      .then((res) => res.ok ? res.json() : null)
      .then((data) => {
        if (data && !controller.signal.aborted) {
          setProviders({ google: data.google === true, github: data.github === true });
        }
      })
      .catch(() => { /* Email sign-in is still available. */ });
    return () => controller.abort();
  }, []);

  const [callbackToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get("token"));
  const params = new URLSearchParams(location.search);
  const requestedPath = params.get("redirect") || "/app";
  const redirectTarget = /^\/app(?:\/|\?|$)/.test(requestedPath) ? requestedPath : "/app";
  const oauthError = params.get("error");

  useEffect(() => {
    if (oauthError) setErrorMsg("Login failed. Please try again.");
    if (!callbackToken) {
      if (isAuthenticated) navigate(redirectTarget, { replace: true });
      return;
    }
    window.history.replaceState({}, document.title, window.location.pathname + window.location.search);
    let cancelled = false;
    setLoading(true);
    signIn(callbackToken, true)
      .then(() => {
        if (!cancelled) navigate(redirectTarget, { replace: true });
      })
      .catch(() => {
        if (!cancelled) setErrorMsg("Failed to retrieve your profile after login.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [callbackToken, isAuthenticated, navigate, oauthError, redirectTarget, signIn]);

  const handleEmailLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setErrorMsg("");
    setInfoMsg("");
    try {
      const action = registering ? "register" : "login";
      const response = await fetch(API_BASE_URL + "/api/auth/" + action, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: email.trim(), password }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(typeof data?.detail === "string" ? data.detail : "Could not authenticate. Check your email and password.");
      }
      if (data?.status === "otp_sent") {
        setOtpEmail(data.email || email.trim());
        setOtpCode("");
        setOtpStep(true);
        setInfoMsg(data.message || "A 6-digit verification code has been sent to your email.");
        return;
      }
      if (!data?.access_token) {
        throw new Error("Could not authenticate. Check your email and password.");
      }
      await signIn(data.access_token, rememberMe);
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : "Could not reach the sign-in service.");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyOtp = async (event: React.FormEvent) => {
    event.preventDefault();
    setLoading(true);
    setErrorMsg("");
    setInfoMsg("");
    try {
      const response = await fetch(API_BASE_URL + "/api/auth/verify-otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: otpEmail.trim(), otp: otpCode.trim() }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok || !data?.access_token) {
        throw new Error(typeof data?.detail === "string" ? data.detail : "Invalid verification code.");
      }
      await signIn(data.access_token, rememberMe);
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : "Could not verify code.");
    } finally {
      setLoading(false);
    }
  };

  const handleResendOtp = async () => {
    setLoading(true);
    setErrorMsg("");
    setInfoMsg("");
    try {
      const response = await fetch(API_BASE_URL + "/api/auth/resend-otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: otpEmail.trim() }),
      });
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        throw new Error(typeof data?.detail === "string" ? data.detail : "Could not resend verification code.");
      }
      setInfoMsg(data?.message || "A new verification code has been sent.");
    } catch (error) {
      setErrorMsg(error instanceof Error ? error.message : "Could not resend verification code.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <div className="min-h-screen bg-white text-[#1E2227] flex flex-col justify-between relative overflow-x-hidden font-sans selection:bg-accent/20 selection:text-accent">


        {/* Floating Amber Molecule on Bottom Right */}
        <div className="fixed bottom-0 right-0 w-44 md:w-64 opacity-80 pointer-events-none -z-10">
          <img
            src="/assets/signin_molecule.png"
            alt=""
            className="w-full h-auto object-contain"
          />
        </div>

        {/* Header Bar */}
        <header className="w-full max-w-[1600px] mx-auto px-4 sm:px-10 lg:px-16 2xl:px-24 h-16 sm:h-20 flex items-center justify-between gap-2 border-b border-[#F0E5D9]/50">
          <Link to="/" className="flex shrink-0 items-center gap-2 sm:gap-3">
            <img
              src="/mi-icon-mark.png"
              alt="IndianMatter"
              className="w-8 h-8 object-contain"
            />
            <span className="font-headline font-bold text-xl tracking-tight text-[#1E2227]">
              Indian<span className="text-accent">Matter</span>
            </span>
          </Link>

          <nav className="hidden lg:flex items-center gap-6 text-[14px] font-medium text-[#5F6771]">
            <Link to="/" className="hover:text-accent transition-colors">
              Home
            </Link>
            <Link
              to="/#explore"
              className="hover:text-accent transition-colors"
            >
              Explore
            </Link>
            <Link
              to="/#about"
              className="hover:text-accent transition-colors"
            >
              About
            </Link>
            <Link
              to="/#resources"
              className="hover:text-accent transition-colors"
            >
              Resources
            </Link>
            <Link
              to="/#contact"
              className="hover:text-accent transition-colors"
            >
              Contact
            </Link>
          </nav>

          <div className="flex items-center gap-2 sm:gap-4">
            <button
              aria-label="Theme toggle"
              className="hidden min-[400px]:flex w-9 h-9 rounded-full flex items-center justify-center text-[#5F6771] hover:text-[#1E2227] hover:bg-black/5 transition-all"
            >
              <Sun size={18} strokeWidth={1.8} />
            </button>
            <span className="hidden lg:inline-flex bg-accent text-white px-6 py-2 rounded-full text-[14px] font-medium whitespace-nowrap opacity-90">
              Sign In
            </span>
            <details className="relative lg:hidden">
              <summary aria-label="Navigation menu" className="list-none cursor-pointer w-9 h-9 rounded-full flex items-center justify-center text-[#5F6771] hover:bg-black/5">
                <Menu size={19} />
              </summary>
              <nav aria-label="Sign-in navigation" className="absolute right-0 top-11 z-30 w-44 rounded-xl border border-[#E9DFD4] bg-white p-2 shadow-lg">
                {[["Home", "/"], ["Explore", "/#explore"], ["About", "/#about"], ["Resources", "/#resources"], ["Contact", "/#contact"]].map(([label, url]) => (
                  <Link key={url} to={url} onClick={(e) => e.currentTarget.closest("details")?.removeAttribute("open")}
                    className="block rounded-lg px-3 py-2 text-sm text-[#5F6771] hover:bg-[#FAF4EE]">{label}</Link>
                ))}
              </nav>
            </details>
          </div>
        </header>

        {/* Center Sign In Container */}
        <main className="flex-1 flex items-center justify-center px-4 sm:px-6 py-8">
          <div className="w-full max-w-4xl bg-white rounded-[2.5rem] shadow-[0_20px_60px_rgba(0,0,0,0.06)] border border-white overflow-hidden flex flex-col md:flex-row min-h-[580px]">
            {/* Left Panel (Soft Peach with Mineral Image & Notes) */}
            <div className="md:w-5/12 bg-[#FAF4EE] p-6 sm:p-10 flex flex-col justify-between relative overflow-hidden">
              <div className="relative z-10 space-y-4">
                <div className="w-10 h-1 bg-accent rounded-full" />
                <div>
                  <p className="text-xs font-semibold text-[#8C929C] uppercase tracking-wider">
                    Welcome to
                  </p>
                  <h1 className="text-3xl font-headline font-bold text-[#1E2227] tracking-tight mt-1">
                    Indian<span className="text-accent">Matter</span>
                  </h1>
                  <p className="text-xs font-medium text-[#5F6771] mt-0.5">
                    Materials for a Brighter Tomorrow
                  </p>
                </div>

                <p className="text-xs text-[#6C737E] leading-relaxed max-w-[260px]">
                  Sign in to explore, predict and accelerate materials discovery
                  with the power of data and crystal structures.
                </p>
              </div>

              {/* Natural Crystal Graphic + Cursive Note */}
              <div className="relative mt-8 flex items-end justify-between gap-2">
                <div className="w-[58%] min-w-0 -ml-2">
                  <img
                    src="/assets/illustrations/signin_crystal_custom.webp"
                    alt=""
                    className="w-full h-auto object-contain drop-shadow-lg select-none pointer-events-none"
                  />
                </div>

                <div className="shrink-0 text-right pb-2">
                  <p className="font-handwriting text-[#5B636E] text-lg leading-tight">
                    Science
                    <br />
                    Today
                    <br />
                    A Brighter
                    <br />
                    Tomorrow
                  </p>
                  <div className="w-8 h-[2px] bg-accent ml-auto mt-1" />
                </div>
              </div>
            </div>

            {/* Right Panel (Clean Sign In Form) */}
            <div className="md:w-7/12 bg-white p-8 sm:p-12 flex flex-col justify-center">
              <h2 className="text-3xl font-headline font-bold text-[#1E2227] tracking-tight">
                {otpStep ? "Verify email" : registering ? "Create account" : "Sign In"}
              </h2>
              <p className="text-xs text-[#6C737E] mt-1 mb-6">
                {otpStep
                  ? `Enter the 6-digit code sent to ${otpEmail}.`
                  : registering
                    ? "Use your email to create a research account."
                    : "Sign in to your research workspace."}
              </p>

              {errorMsg && (
                <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-xl text-xs text-red-600 flex items-center gap-2">
                  <AlertCircle size={14} /> {errorMsg}
                </div>
              )}

              {infoMsg && (
                <div className="mb-4 p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs text-emerald-700">
                  {infoMsg}
                </div>
              )}

              {otpStep ? (
                <form onSubmit={handleVerifyOtp} className="space-y-4">
                  <div>
                    <label className="block text-xs font-medium text-[#1E2227] mb-1.5">
                      Verification Code
                    </label>
                    <input
                      type="text"
                      inputMode="numeric"
                      maxLength={6}
                      required
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value.replace(/\D/g, ""))}
                      placeholder="123456"
                      className="w-full bg-[#FAF4EE]/40 border border-[#E9DFD4] rounded-xl py-3 px-4 text-center text-lg tracking-[0.5em] font-mono text-[#1E2227] outline-none focus:border-accent transition-colors placeholder:text-[#9EA4AD]"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={loading || otpCode.length !== 6}
                    className="w-full bg-accent text-white py-3 rounded-xl text-xs font-semibold hover:bg-accent-hover transition-all shadow-soft flex items-center justify-center gap-2 active:scale-98 disabled:opacity-50"
                  >
                    {loading ? "Verifying..." : "Verify & Sign In"} <ArrowRight size={14} />
                  </button>
                  <div className="flex items-center justify-between text-xs pt-1">
                    <button
                      type="button"
                      disabled={loading}
                      onClick={handleResendOtp}
                      className="text-accent font-semibold hover:underline"
                    >
                      Resend code
                    </button>
                    <button
                      type="button"
                      disabled={loading}
                      onClick={() => {
                        setOtpStep(false);
                        setOtpCode("");
                        setErrorMsg("");
                        setInfoMsg("");
                      }}
                      className="text-[#6C737E] hover:underline"
                    >
                      Change email
                    </button>
                  </div>
                </form>
              ) : (
                <>

              {(providers.google || providers.github) && (
                <>
                  <div className="space-y-3 mb-6">
                    {providers.google && (
                      <a
                        href={API_BASE_URL + "/api/auth/google/login"}
                        className="flex items-center justify-center gap-2.5 py-3 w-full border border-[#E9DFD4] rounded-full hover:bg-[#FAF4EE] text-sm font-medium text-[#1E2227] transition-all active:scale-98"
                      >
                        <img
                          src="https://www.svgrepo.com/show/475656/google-color.svg"
                          alt="Google"
                          className="w-5 h-5"
                        />
                        Sign in with Google
                      </a>
                    )}
                    {providers.github && (
                      <a
                        href={API_BASE_URL + "/api/auth/github/login"}
                        className="flex items-center justify-center gap-2.5 py-2.5 px-4 border border-[#E9DFD4] rounded-xl hover:bg-[#FAF4EE] text-xs font-semibold text-[#1E2227] transition-all active:scale-98"
                      >
                        <img
                          src="https://www.svgrepo.com/show/512317/github-142.svg"
                          alt="GitHub"
                          className="w-4 h-4"
                        />
                        Continue with GitHub
                      </a>
                    )}
                  </div>
                  {/* Divider */}
                  <div className="relative my-3 text-center">
                    <div className="absolute inset-0 flex items-center">
                      <div className="w-full border-t border-[#EFE5DC]" />
                    </div>
                    <span className="relative bg-white px-3 text-[11px] text-[#9EA4AD]">
                      or with email
                    </span>
                  </div>
                </>
              )}

              {/* Email / Password Form */}
              <form onSubmit={handleEmailLogin} className="space-y-4">
                <div>
                  <label className="block text-xs font-medium text-[#1E2227] mb-1.5">
                    Email
                  </label>
                  <div className="relative">
                    <Mail
                      className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8C929C]"
                      size={16}
                    />
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="researcher@university.edu"
                      className="w-full bg-[#FAF4EE]/40 border border-[#E9DFD4] rounded-xl py-2.5 pl-10 pr-4 text-xs text-[#1E2227] outline-none focus:border-accent transition-colors placeholder:text-[#9EA4AD]"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-[#1E2227] mb-1.5">
                    Password
                  </label>
                  <div className="relative">
                    <Lock
                      className="absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8C929C]"
                      size={16}
                    />
                    <input
                      type={showPassword ? "text" : "password"}
                      required
                      autoComplete={registering ? "new-password" : "current-password"}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      className="w-full bg-[#FAF4EE]/40 border border-[#E9DFD4] rounded-xl py-2.5 pl-10 pr-10 text-xs text-[#1E2227] outline-none focus:border-accent transition-colors placeholder:text-[#9EA4AD]"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-[#8C929C] hover:text-[#1E2227]"
                    >
                      {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between text-xs pt-1">
                  <label className="flex items-center gap-2 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={rememberMe}
                      onChange={(e) => setRememberMe(e.target.checked)}
                      className="accent-accent rounded cursor-pointer"
                    />
                    <span className="text-[#6C737E]">Remember me</span>
                  </label>
                </div>

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full bg-accent text-white py-3 rounded-xl text-xs font-semibold hover:bg-accent-hover transition-all shadow-soft flex items-center justify-center gap-2 active:scale-98 mt-2 disabled:opacity-50"
                >
                  {loading ? "Authenticating..." : registering ? "Create account" : "Sign In"}{" "}
                  <ArrowRight size={14} />
                </button>
              </form>

              <p className="text-center text-xs text-[#6C737E] mt-6">
                {registering ? "Already have an account?" : "Don't have an account?"}{" "}
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => {
                    setRegistering(!registering);
                    setErrorMsg("");
                  }}
                  className="text-accent font-semibold hover:underline"
                >
                  {registering ? "Sign In" : "Sign Up"}
                </button>
              </p>
                </>
              )}
            </div>
          </div>
        </main>

        {/* Footer Tagline */}
        <footer className="py-6 text-center">
          <p className="text-[10px] tracking-[0.25em] font-bold text-[#9EA4AD] uppercase font-headline">
            MATERIALS FOR A BRIGHTER TOMORROW
          </p>
          <div className="w-10 h-[2px] bg-accent mx-auto mt-2" />
        </footer>
      </div>
    </>
  );
}
