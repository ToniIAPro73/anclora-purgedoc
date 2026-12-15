import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowLeft, CheckCircle2, Eye, EyeOff, MailCheck } from "lucide-react";
import { api } from "../lib/api";
import { useApp } from "../context/AppContext";
import { BrandMark } from "./BrandMark";
import LangToggle from "./LangToggle";
import ThemeToggle from "./ThemeToggle";

/**
 * The human path into an invitation-only product: ask for access, recover a forgotten password.
 * Admission itself is unchanged (an operator approves, the usual single-use invitation is mailed). Every answer here is
 * identical whatever the address is, so nothing reveals which e-mails are known.
 */
function Frame({ subtitle, children }) {
  const { lang } = useApp();
  const en = lang === "en";
  return (
    <main className="auth-shell">
      <div className="auth-top">
        <Link to="/login" className="auth-back">
          <ArrowLeft size={15} />
          <span>{en ? "Back to sign in" : "Volver a iniciar sesión"}</span>
        </Link>
        <div className="flex items-center gap-2">
          <LangToggle />
          <ThemeToggle />
        </div>
      </div>
      <div className="auth-glow auth-glow-one" />
      <div className="auth-glow auth-glow-two" />
      <section className="auth-card">
        <div className="auth-card-header">
          <BrandMark className="auth-logo rounded-full" />
          <div className="auth-divider" />
          <p className="tracking-tight text-base font-bold">
            Anclora <span className="text-[#38BDF8]">PurgeDoc</span>
          </p>
          <span className="text-xs text-slate-400 mt-1 block">{subtitle}</span>
        </div>
        {children}
      </section>
    </main>
  );
}

function Done({ title, text, testId }) {
  const { lang } = useApp();
  const en = lang === "en";
  return (
    <div className="auth-form" data-testid={testId} role="status">
      <div className="flex flex-col items-center gap-2 py-4 text-center">
        <MailCheck size={28} className="text-[#38BDF8]" aria-hidden="true" />
        <p className="text-sm font-semibold">{title}</p>
        <p className="text-xs text-slate-400">{text}</p>
      </div>
      <Link to="/login" className="auth-submit cursor-pointer text-center leading-[42px]" data-testid="access-back-to-login">
        {en ? "Back to sign in" : "Volver a iniciar sesión"}
      </Link>
    </div>
  );
}

export function RequestAccess() {
  const { lang } = useApp();
  const en = lang === "en";
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      await api.post("/auth/access-requests", { email: email.trim().toLowerCase(), display_name: name.trim() || undefined, message: message.trim() || undefined, locale: lang });
      setSent(true);
    } catch {
      setError(en ? "We could not send your request. Please try again." : "No hemos podido enviar tu solicitud. Inténtalo de nuevo.");
    } finally { setBusy(false); }
  };

  return (
    <Frame subtitle={en ? "Request access" : "Solicitar acceso"}>
      {sent ? (
        <Done
          testId="request-access-done"
          title={en ? "Request received" : "Solicitud recibida"}
          text={en ? `If it is approved, we will write to ${email.trim()} with the link to activate your access.` : `Si se aprueba, te escribiremos a ${email.trim()} con el enlace para activar tu acceso.`}
        />
      ) : (
        <form onSubmit={submit} className="auth-form" data-testid="request-access-form">
          <label htmlFor="ra-email">{en ? "Work Email" : "Correo electrónico"}</label>
          <input id="ra-email" data-testid="request-access-email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" disabled={busy} />
          <label htmlFor="ra-name">{en ? "Name (optional)" : "Nombre (opcional)"}</label>
          <input id="ra-name" data-testid="request-access-name" type="text" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} maxLength={160} disabled={busy} />
          <label htmlFor="ra-message">{en ? "What will you use it for? (optional)" : "¿Para qué lo usarás? (opcional)"}</label>
          <input id="ra-message" data-testid="request-access-message" type="text" value={message} onChange={(e) => setMessage(e.target.value)} maxLength={300} disabled={busy} />
          {error && <div role="alert" className="auth-error">{error}</div>}
          <button type="submit" className="auth-submit cursor-pointer" data-testid="request-access-submit" disabled={busy || !email}>
            {busy ? (en ? "Sending..." : "Enviando...") : (en ? "Request access" : "Solicitar acceso")}
          </button>
          <p className="text-[11px] text-slate-400 text-center">
            {en ? "Asking does not grant access: the team reviews every request." : "Solicitarlo no concede acceso: el equipo revisa cada petición."}
          </p>
        </form>
      )}
    </Frame>
  );
}

export function ForgotPassword() {
  const { lang } = useApp();
  const en = lang === "en";
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError(""); setBusy(true);
    try {
      await api.post("/auth/password-recovery", { email: email.trim().toLowerCase(), locale: lang });
      setSent(true);
    } catch {
      setError(en ? "We could not process your request. Please try again." : "No hemos podido procesar tu solicitud. Inténtalo de nuevo.");
    } finally { setBusy(false); }
  };

  return (
    <Frame subtitle={en ? "Recover your password" : "Recuperar contraseña"}>
      {sent ? (
        <Done
          testId="forgot-password-done"
          title={en ? "Check your inbox" : "Revisa tu correo"}
          text={en ? "If that address has an active account, we have sent a link to choose a new password. It expires in 30 minutes." : "Si esa dirección tiene una cuenta activa, te hemos enviado un enlace para elegir una contraseña nueva. Caduca en 30 minutos."}
        />
      ) : (
        <form onSubmit={submit} className="auth-form" data-testid="forgot-password-form">
          <p className="text-xs text-slate-300">
            {en ? "Enter your account e-mail and we will send you a link to choose a new password." : "Escribe el correo de tu cuenta y te enviaremos un enlace para elegir una contraseña nueva."}
          </p>
          <label htmlFor="fp-email">{en ? "Work Email" : "Correo electrónico"}</label>
          <input id="fp-email" data-testid="forgot-password-email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" disabled={busy} />
          {error && <div role="alert" className="auth-error">{error}</div>}
          <button type="submit" className="auth-submit cursor-pointer" data-testid="forgot-password-submit" disabled={busy || !email}>
            {busy ? (en ? "Sending..." : "Enviando...") : (en ? "Send link" : "Enviar enlace")}
          </button>
          <p className="text-[11px] text-slate-400 text-center">
            {en ? "Do you sign in with Anclora Identity? Recover its password from its own sign-in page." : "¿Entras con Anclora Identity? Recupera su contraseña desde su propia pantalla de acceso."}
          </p>
        </form>
      )}
    </Frame>
  );
}

export function ResetPassword() {
  const { lang } = useApp();
  const en = lang === "en";
  const [params] = useSearchParams();
  const token = params.get("token") || "";
  const [state, setState] = useState("checking"); // checking | ready | invalid | done
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    if (!token) { setState("invalid"); return undefined; }
    api.get(`/auth/password-reset/validate?token=${encodeURIComponent(token)}`)
      .then(() => { if (!cancelled) setState("ready"); })
      .catch(() => { if (!cancelled) setState("invalid"); });
    return () => { cancelled = true; };
  }, [token]);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (password.length < 12) { setError(en ? "Password must be at least 12 characters long." : "La contraseña debe tener al menos 12 caracteres."); return; }
    if (password !== confirm) { setError(en ? "Passwords do not match." : "Las contraseñas no coinciden."); return; }
    setBusy(true);
    try {
      await api.post("/auth/password-reset", { token, password });
      setState("done");
    } catch (err) {
      setError(err.response?.data?.detail || (en ? "The link is no longer valid. Request a new one." : "El enlace ya no es válido. Solicita uno nuevo."));
    } finally { setBusy(false); }
  };

  return (
    <Frame subtitle={en ? "Choose a new password" : "Elegir contraseña nueva"}>
      {state === "checking" && (
        <div className="p-8 flex justify-center"><div className="w-8 h-8 border-2 border-[#38BDF8] border-t-transparent rounded-full animate-spin" /></div>
      )}
      {state === "invalid" && (
        <div className="auth-form" data-testid="reset-password-invalid" role="alert">
          <p className="text-xs text-slate-300">{en ? "This link is invalid, expired or already used." : "Este enlace no es válido, ha caducado o ya se usó."}</p>
          <Link to="/forgot-password" className="auth-submit cursor-pointer text-center leading-[42px]">{en ? "Request a new link" : "Solicitar un enlace nuevo"}</Link>
        </div>
      )}
      {state === "done" && (
        <div className="auth-form" data-testid="reset-password-done" role="status">
          <div className="flex flex-col items-center gap-2 py-4 text-center">
            <CheckCircle2 size={28} className="text-emerald-400" aria-hidden="true" />
            <p className="text-sm font-semibold">{en ? "Password updated" : "Contraseña actualizada"}</p>
          </div>
          <Link to="/login" className="auth-submit cursor-pointer text-center leading-[42px]" data-testid="reset-password-login">{en ? "Sign in" : "Iniciar sesión"}</Link>
        </div>
      )}
      {state === "ready" && (
        <form onSubmit={submit} className="auth-form" data-testid="reset-password-form">
          <label htmlFor="rp-password">{en ? "New Password" : "Nueva contraseña"} <span className="text-[10px] text-slate-400 font-normal">({en ? "min. 12 characters" : "mínimo 12 caracteres"})</span></label>
          <div className="auth-password">
            <input id="rp-password" data-testid="reset-password-input" type={show ? "text" : "password"} autoComplete="new-password" required value={password} onChange={(e) => setPassword(e.target.value)} disabled={busy} />
            <button type="button" aria-label={show ? (en ? "Hide password" : "Ocultar contraseña") : (en ? "Show password" : "Mostrar contraseña")} onClick={() => setShow(!show)}>{show ? <EyeOff size={16} /> : <Eye size={16} />}</button>
          </div>
          <label htmlFor="rp-confirm">{en ? "Confirm password" : "Confirmar contraseña"}</label>
          <input id="rp-confirm" data-testid="reset-password-confirm" type={show ? "text" : "password"} autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} disabled={busy} />
          {error && <div role="alert" className="auth-error" data-testid="reset-password-error">{error}</div>}
          <button type="submit" className="auth-submit cursor-pointer" data-testid="reset-password-submit" disabled={busy || !password || !confirm}>
            {busy ? (en ? "Saving..." : "Guardando...") : (en ? "Save new password" : "Guardar contraseña nueva")}
          </button>
        </form>
      )}
    </Frame>
  );
}
