import React, { useCallback, useEffect, useState } from "react";
import { KeyRound } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { useApp } from "../context/AppContext";

const MESSAGES = {
  linked: ["Anclora Identity linked.", "Anclora Identity vinculada."],
  subject_in_use: ["That Anclora Identity account is already linked to another PurgeDoc account.", "Esa cuenta de Anclora Identity ya está vinculada a otra cuenta de PurgeDoc."],
  already_linked: ["This account is already linked to a different Anclora Identity.", "Esta cuenta ya está vinculada a otra Anclora Identity."],
  cancelled: ["Linking was cancelled.", "Se canceló la vinculación."],
};

/**
 * Lets a signed-in PurgeDoc user link or unlink their own Anclora Identity. Linking is always explicit (the user
 * proves control of the Identity account again); nothing is linked by e-mail and no access is granted by linking.
 * Renders nothing while the API reports Identity as switched off.
 */
export default function IdentityAccess() {
  const { lang } = useApp();
  const en = lang === "en";
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState(null); // null = hidden
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      await api.get("/auth/anclora-identity/status");
      const { data } = await api.get("/auth/anclora-identity/link");
      setState(data);
    } catch {
      setState(null);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const code = params.get("identity");
    if (code && MESSAGES[code]) {
      setMessage(MESSAGES[code][en ? 0 : 1]);
      const next = new URLSearchParams(params); next.delete("identity"); setParams(next, { replace: true });
    }
  }, [params, setParams, en]);

  if (!state) return null;

  const link = async () => {
    setBusy(true); setMessage("");
    try {
      const { data } = await api.post("/auth/anclora-identity/link", {});
      window.location.assign(data.redirect_url);
    } catch {
      setMessage(en ? "Could not start linking." : "No se pudo iniciar la vinculación.");
      setBusy(false);
    }
  };

  const unlink = async () => {
    if (!window.confirm(en ? "Unlink Anclora Identity? You will keep signing in with your password." : "¿Desvincular Anclora Identity? Seguirás entrando con tu contraseña.")) return;
    setBusy(true); setMessage("");
    try {
      await api.delete("/auth/anclora-identity/link");
      await load();
    } catch (err) {
      setMessage(err.response && err.response.status === 409
        ? (en ? "It is your only way to sign in, so it cannot be unlinked." : "Es tu único método de acceso, así que no se puede desvincular.")
        : (en ? "Could not unlink." : "No se pudo desvincular."));
    } finally { setBusy(false); }
  };

  return (
    <div data-testid="identity-access" className="mt-1 rounded-xl border border-slate-200 px-3 py-2.5 dark:border-slate-700">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200"><KeyRound className="h-3.5 w-3.5 text-[#0284C7] dark:text-[#38BDF8]" />Anclora Identity</span>
        <span data-testid="identity-access-state" className="rounded-full border border-slate-300 px-2 py-0.5 text-[10px] text-slate-600 dark:border-slate-600 dark:text-slate-300">
          {state.linked ? (en ? "Linked" : "Vinculada") : (en ? "Not linked" : "Sin vincular")}
        </span>
      </div>
      <p className="mt-1 text-[11px] leading-4 text-slate-500 dark:text-slate-400">
        {en ? "Sign in with your Anclora account. Your account, data and access do not change; your password keeps working." : "Entra con tu cuenta de Anclora. Tu cuenta, datos y acceso no cambian; tu contraseña sigue funcionando."}
      </p>
      <button type="button" data-testid={state.linked ? "identity-unlink" : "identity-link"} disabled={busy} onClick={state.linked ? unlink : link}
        className="mt-2 h-8 w-full rounded-lg border border-[#38BDF8]/60 bg-[#38BDF8]/10 text-xs font-medium text-[#0369A1] transition hover:bg-[#38BDF8]/20 disabled:opacity-60 dark:text-[#38BDF8]">
        {state.linked ? (en ? "Unlink" : "Desvincular") : (en ? "Link Anclora Identity" : "Vincular Anclora Identity")}
      </button>
      {message && <p role="status" className="mt-1.5 text-[11px] text-slate-600 dark:text-slate-300">{message}</p>}
    </div>
  );
}
