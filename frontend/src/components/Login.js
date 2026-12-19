import React, { useEffect, useState } from "react";
import { Link, useNavigate, Navigate, useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import StatusFlag from "./StatusFlag";
import { ArrowLeft, Eye, EyeOff, ShieldCheck } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { useApp } from "../context/AppContext";
import { BrandMark } from "./BrandMark";
import LangToggle from "./LangToggle";
import ThemeToggle from "./ThemeToggle";

// SVG icons for Google and GitHub social buttons (visible but disabled)
function GoogleIcon({ className = "w-4 h-4" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor">
      <path
        d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
        fill="#4285F4"
      />
      <path
        d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
        fill="#34A853"
      />
      <path
        d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z"
        fill="#FBBC05"
      />
      <path
        d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z"
        fill="#EA4335"
      />
    </svg>
  );
}

function GitHubIcon({ className = "w-4 h-4" }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor">
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z"
      />
    </svg>
  );
}

export default function Login() {
  const { user, login, loading } = useAuth();
  const { lang } = useApp();
  const en = lang === "en";
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  // Anclora Identity is an additional way in for accounts that were invited AND explicitly linked it from their
  // user menu. The API decides whether it is offered (404 when switched off), so enabling/disabling needs no rebuild.
  const [identityOffered, setIdentityOffered] = useState(false);
  const [params] = useSearchParams();
  const identityCode = params.get("identity");
  const backend_url = process.env.REACT_APP_BACKEND_URL || "";

  useEffect(() => {
    let cancelled = false;
    api.get("/auth/anclora-identity/status").then(() => { if (!cancelled) setIdentityOffered(true); }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const identityMessage = identityCode ? ({
    not_linked: en
      ? "This Anclora Identity session has no PurgeDoc access. If you already linked another account, use \"Switch Anclora Identity account\" below; otherwise request access."
      : "Esta sesión de Anclora Identity no tiene acceso a PurgeDoc. Si ya vinculaste otra cuenta, pulsa «Cambiar cuenta de Anclora Identity»; si no, solicita acceso.",
    access_denied: en ? "Access is not active for this account." : "El acceso no está activo para esta cuenta.",
    email_unverified: en ? "Your Anclora Identity e-mail is not verified." : "El correo de tu Anclora Identity no está verificado.",
    session_changed: en ? "Your session changed while linking. Please try again." : "Tu sesión cambió durante la vinculación. Inténtalo de nuevo.",
  }[identityCode] || (en ? "Anclora Identity sign-in could not be completed." : "No se pudo completar el acceso con Anclora Identity.")) : "";

  // If already authenticated, redirect to workspace
  if (!loading && user) {
    return <Navigate to="/app" replace />;
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);

    try {
      await login(email.trim().toLowerCase(), password);
      navigate("/app");
    } catch (err) {
      // Generic error message without revealing user existence or enumeration
      setError(
        en
          ? "Invalid email or password. Please verify your credentials."
          : "Credenciales incorrectas. Comprueba tu correo y contraseña."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="auth-shell">
      {/* Top Controls */}
      <div className="auth-top">
        <Link to="/" className="auth-back">
          <ArrowLeft size={15} />
          <span>{en ? "Back to site" : "Volver al sitio"}</span>
        </Link>
        <div className="flex items-center gap-2">
          <LangToggle />
          <ThemeToggle />
        </div>
      </div>

      <div className="auth-glow auth-glow-one" />
      <div className="auth-glow auth-glow-two" />

      {/* Login Card */}
      <section className="auth-card">
        <div className="auth-card-header">
          <BrandMark className="auth-logo rounded-full" />
          <div className="auth-divider" />
          <p className="tracking-tight text-base font-bold">
            Anclora <span className="text-[#38BDF8]">PurgeDoc</span>
          </p>
          <span className="text-xs text-slate-400 mt-1 block">
            {en ? "Workspace Access" : "Acceso al Workspace"}
          </span>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {identityOffered && (
            <div className="auth-identity">
              <div className="ac-status-flag-anchor">
                <a
                  href={`${backend_url}/api/auth/anclora-identity/login${identityCode ? "?prompt=login" : ""}`}
                  data-testid="anclora-identity-login-link"
                  className="auth-identity-action"
                >
                  <ShieldCheck size={15} />
                  <span>{en ? "Continue with Anclora Identity" : "Continuar con Anclora Identity"}</span>
                </a>
                <a
                  href={`${backend_url}/api/auth/anclora-identity/login?prompt=login`}
                  data-testid="anclora-identity-switch-link"
                  className="text-xs text-slate-400 hover:text-[#38BDF8] underline text-center block mt-2"
                >
                  {en ? "Switch Anclora Identity account" : "Cambiar cuenta de Anclora Identity"}
                </a>
                <a
                  href="https://anclora-identity.anclora.com/password/recover?client_id=purgedoc"
                  data-testid="anclora-identity-recover-link"
                  className="text-xs text-slate-400 hover:text-[#38BDF8] underline text-center block mt-1"
                >
                  {en ? "Recover your Anclora Identity password" : "Recuperar contraseña de Anclora Identity"}
                </a>
                {identityMessage && (
                  <StatusFlag testId="identity-flag" title={en ? "Anclora Identity notice" : "Aviso de Anclora Identity"} message={identityMessage} />
                )}
              </div>
              <div className="auth-identity-divider">{en ? "Or with e-mail and password" : "O con correo y contraseña"}</div>
            </div>
          )}

          {/* Email */}
          <label htmlFor="login-email">{en ? "Work Email" : "Correo electrónico"}</label>
          <input
            id="login-email"
            data-testid="login-email-input"
            type="email"
            autoComplete="email"
            required
            aria-required="true"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
            disabled={submitting}
          />

          {/* Password */}
          <div className="auth-label-row">
            <label htmlFor="login-password">{en ? "Password" : "Contraseña"}</label>
            <Link to="/forgot-password" className="auth-link-sm" data-testid="forgot-password-link">{en ? "Forgot it?" : "¿La olvidaste?"}</Link>
          </div>
          <div className="auth-password">
            <input
              id="login-password"
              data-testid="login-password-input"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              required
              aria-required="true"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={submitting}
            />
            <button
              type="button"
              data-testid="login-password-toggle"
              aria-label={showPassword ? (en ? "Hide password" : "Ocultar contraseña") : (en ? "Show password" : "Mostrar contraseña")}
              onClick={() => setShowPassword(!showPassword)}
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>

          {/* Error Message */}
          {error && (
            <div role="alert" data-testid="login-error" className="auth-error">
              {error}
            </div>
          )}

          {/* Submit Button */}
          <button
            type="submit"
            data-testid="login-submit-button"
            className={`auth-submit cursor-pointer${identityOffered ? " auth-submit-secondary" : ""}`}
            disabled={submitting || !email || !password}
          >
            {submitting ? (en ? "Signing in..." : "Iniciando sesión...") : (en ? "Sign in" : "Iniciar sesión")}
          </button>

          <div className="auth-identity">
            <div className="auth-social-soon">
              <button
                type="button"
                data-testid="social-google-disabled"
                disabled={true}
                aria-disabled="true"
                className="auth-social-btn flex items-center justify-center gap-2 h-[42px] rounded-[10px] border border-slate-700/60 bg-slate-900/40 text-slate-400 text-xs font-medium opacity-50 cursor-not-allowed select-none"
                title={en ? "Google authentication coming soon" : "Autenticación con Google próximamente"}
              >
                <GoogleIcon className="w-4 h-4 opacity-70" />
                <span>Google</span>
                <span className="text-[10px] text-slate-500">({en ? "Soon" : "Próx."})</span>
              </button>

              <button
                type="button"
                data-testid="social-github-disabled"
                disabled={true}
                aria-disabled="true"
                className="auth-social-btn flex items-center justify-center gap-2 h-[42px] rounded-[10px] border border-slate-700/60 bg-slate-900/40 text-slate-400 text-xs font-medium opacity-50 cursor-not-allowed select-none"
                title={en ? "GitHub authentication coming soon" : "Autenticación con GitHub próximamente"}
              >
                <GitHubIcon className="w-4 h-4 opacity-70" />
                <span>GitHub</span>
                <span className="text-[10px] text-slate-500">({en ? "Soon" : "Próx."})</span>
              </button>
            </div>
          </div>

          {/* SecureFlow central access request link */}
          <div className="auth-invite mt-3 flex items-center justify-between">
            <span className="text-slate-400">
              {en ? "No access yet?" : "¿Aún sin acceso?"}
            </span>
            <a
              href="https://secureflow.anclora.com/#access"
              target="_blank"
              rel="noreferrer"
              className="font-bold text-[#38BDF8] hover:underline"
              data-testid="request-access-link"
            >
              <span>{en ? "Request access" : "Solicitar acceso"}</span>
            </a>
          </div>

          <div className="mt-4 pt-4 border-t border-slate-700/50 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
            <ShieldCheck size={13} className="text-[#38BDF8]" />
            <span>{en ? "Secure Argon2 & JWT authentication" : "Autenticación segura con Argon2 y JWT"}</span>
          </div>
        </form>
      </section>
    </main>
  );
}
