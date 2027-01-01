"use client";

import { LoaderCircle } from "lucide-react";
import { startTransition, useActionState, type ReactNode } from "react";

import type { FormState } from "@/app/actions";
import { useT } from "@/components/i18n-provider";
import { showToast } from "@/components/toaster";
import { Button } from "@/components/ui/button";
import type { MessageKey } from "@/lib/i18n";

type Props = {
  action: (state: FormState, form: FormData) => Promise<FormState>;
  submit: MessageKey;
  variant?: "default" | "secondary" | "danger";
  disabled?: boolean;
  done?: ReactNode;
  children?: ReactNode;
};

export function ActionForm({ action, submit, variant, disabled, done, children }: Props) {
  const t = useT();
  const [state, run, pending] = useActionState(async (before: FormState, form: FormData) => {
    const after = await action(before, form);
    // `after` is undefined if the action has moved on to another page
    if (after?.toast) showToast(after.toast);
    return after;
  }, {});
  if (state.done && done) return done;

  return (
    <form
      action={run}
      onSubmit={(event) => {
        // React clears the form after a plain `action`; this keeps what was typed when there is an error
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        startTransition(() => run(form));
      }}
      className="flex flex-col gap-4"
    >
      {children}
      {state.error && (
        <p role="alert" className="rounded-lg bg-destructive/10 p-3 text-destructive">
          {t(state.error)}
        </p>
      )}
      {state.notice && (
        <p role="status" className="rounded-lg bg-success/10 p-3">
          {t(state.notice)}
        </p>
      )}
      <Button variant={variant} disabled={pending || disabled} className="w-full px-2">
        {pending && <LoaderCircle aria-hidden className="size-5 animate-spin" />}
        {pending ? <span className="whitespace-nowrap">{t("form.wait")}</span> : t(submit)}
      </Button>
    </form>
  );
}
