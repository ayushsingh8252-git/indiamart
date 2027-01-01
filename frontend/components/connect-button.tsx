"use client";

import { useCallback, useEffect, useRef, useState, useTransition } from "react";

import { signUpWhatsApp } from "@/app/actions";
import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";
import type { WhatsApp } from "@/lib/api";
import type { MessageKey } from "@/lib/i18n";

type LoginResponse = { authResponse?: { code?: string } | null };
type FacebookSdk = {
  init: (options: object) => void;
  login: (done: (response: LoginResponse) => void, options: object) => void;
};
declare global {
  interface Window {
    FB?: FacebookSdk;
    fbAsyncInit?: () => void;
  }
}
type Ids = { phone_id: string; waba_ids: string[] };

const SDK = "https://connect.facebook.net/en_US/sdk.js";
const DIGITS = /^\d+$/;

/** Meta's window reports the seller's new account with a message to this page. */
function readMessage(event: MessageEvent): { event: string; ids: Ids | null } | null {
  if (!/^https:\/\/([a-z0-9-]+\.)*facebook\.com$/.test(event.origin)) return null;
  try {
    const { type, event: name, data } = JSON.parse(event.data);
    if (type !== "WA_EMBEDDED_SIGNUP") return null;
    // Version 5 sends a list; version 4 sent a single ID
    const accounts: unknown[] = data?.messaging_account_ids ?? [data?.waba_id];
    const waba_ids = accounts.map(String).filter((id) => DIGITS.test(id));
    const phone_id = String(data?.phone_number_id);
    const ids = DIGITS.test(phone_id) && waba_ids.length > 0 ? { phone_id, waba_ids } : null;
    return { event: String(name), ids };
  } catch {
    return null; // Facebook also sends messages that are not meant for us
  }
}

/** https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/version-5 */
export function ConnectButton({
  signup,
  variant,
}: {
  signup: NonNullable<WhatsApp["signup"]>;
  variant?: "secondary";
}) {
  const t = useT();
  const [state, setState] = useState<"loading" | "ready" | "open" | "blocked">(
    signup.simulated ? "ready" : "loading",
  );
  const [error, setError] = useState<MessageKey | null>(null);
  const [saving, startSaving] = useTransition();
  // The code and the IDs arrive separately, in either order
  const code = useRef<string | null>(null);
  const ids = useRef<Ids | null>(null);

  const stop = useCallback((reason: MessageKey) => {
    code.current = ids.current = null;
    setState("ready");
    setError(reason);
  }, []);

  const save = useCallback(() => {
    if (!code.current || !ids.current) return;
    const details = { code: code.current, ...ids.current };
    code.current = ids.current = null;
    setState("ready");
    startSaving(async () => {
      const result = await signUpWhatsApp(details);
      if (result?.error) setError(result.error);
    });
  }, []);

  useEffect(() => {
    if (signup.simulated) return;
    const start = () => {
      window.FB?.init({ appId: signup.app_id, version: signup.version, xfbml: false });
      setState("ready");
      setError(null);
    };
    const blocked = () => {
      setState("blocked");
      setError("error.wa_blocked");
    };
    const timer = setTimeout(() => !window.FB && blocked(), 15_000);
    if (window.FB) {
      start();
    } else {
      window.fbAsyncInit = start;
      const script = document.createElement("script");
      script.src = SDK;
      script.async = true;
      script.crossOrigin = "anonymous";
      script.onerror = blocked;
      document.body.append(script);
    }
    const listen = (event: MessageEvent) => {
      const message = readMessage(event);
      if (!message) return;
      if (message.ids && message.event.startsWith("FINISH")) {
        ids.current = message.ids;
        save();
      } else if (message.event === "ERROR") {
        setError("error.wa_signup_failed");
      }
    };
    window.addEventListener("message", listen);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("message", listen);
    };
  }, [signup, save]);

  function open() {
    if (state === "blocked") return window.location.reload(); // loads Facebook's script again
    setError(null);
    code.current = ids.current = null;
    if (signup.simulated) {
      const digits = () => String(crypto.getRandomValues(new Uint32Array(1))[0] + 1e10);
      code.current = "simulated";
      ids.current = { phone_id: digits(), waba_ids: [digits()] };
      return save();
    }
    setState("open");
    try {
      // Must run straight from the tap, or the browser blocks the window
      window.FB!.login(
        ({ authResponse }) => {
          if (!authResponse?.code) return stop("error.wa_not_finished");
          code.current = authResponse.code;
          save();
          // The IDs normally arrive first
          setTimeout(() => code.current && stop("error.wa_signup_failed"), 10_000);
        },
        {
          config_id: signup.config_id,
          response_type: "code",
          override_default_response_type: true,
          extras: { setup: {}, version: "v5" },
        },
      );
    } catch {
      stop("error.wa_blocked");
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {error && (
        <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-destructive">
          {t(error)}
        </p>
      )}
      <Button
        type="button"
        variant={variant}
        onClick={open}
        disabled={state === "loading" || saving}
        className="w-full"
      >
        {t(saving ? "form.wait" : state === "blocked" ? "error.retry" : "whatsapp.signup.button")}
      </Button>
      <p role="status" className="text-muted-foreground empty:hidden">
        {saving
          ? t("whatsapp.signup.saving")
          : state === "open"
            ? t("whatsapp.signup.open")
            : null}
      </p>
    </div>
  );
}
