"use client";

import { CircleCheck, TriangleAlert, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, useSyncExternalStore, useTransition } from "react";

import { changeInvoice, updateLead, type Toast } from "@/app/actions";
import { useT } from "@/components/i18n-provider";

const SHOWN_FOR = 8_000;
let current: (Toast & { key: number }) | null = null;
const listeners = new Set<() => void>();

/** Outside of React, because the button that was tapped is often gone from the page by then. */
export function showToast(toast: Toast | null) {
  current = toast && { ...toast, key: Date.now() };
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

/** Says what just happened, and offers the way back. */
export function Toaster() {
  const toast = useSyncExternalStore(
    subscribe,
    () => current,
    () => null,
  );
  return (
    <div
      role="status"
      className="pointer-events-none fixed inset-x-0 bottom-20 z-30 flex justify-center px-4 lg:bottom-6"
    >
      {toast && <Message key={toast.key} toast={toast} />}
    </div>
  );
}

function Message({ toast }: { toast: Toast }) {
  const t = useT();
  const [held, setHeld] = useState(false);
  const [pending, start] = useTransition();

  useEffect(() => {
    if (held || pending) return;
    const timer = setTimeout(() => showToast(null), SHOWN_FOR);
    return () => clearTimeout(timer);
  }, [held, pending]);

  function undo({ kind, id }: NonNullable<Toast["undo"]>) {
    const form = new FormData();
    form.set("id", id);
    form.set("do", kind === "lead" ? "reopen" : "unpaid");
    start(async () => {
      const result = await (kind === "lead" ? updateLead : changeInvoice)({}, form);
      showToast({ text: result.error ?? "toast.undone" });
    });
  }

  const Icon = toast.text.startsWith("error.") ? TriangleAlert : CircleCheck;
  const button =
    "inline-flex min-h-11 shrink-0 cursor-pointer items-center rounded-lg px-3 font-bold underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-white";
  return (
    <div
      data-toast
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
      className="toast pointer-events-auto flex w-full max-w-md items-center gap-1 rounded-lg bg-foreground py-1.5 pr-1 pl-4 text-white shadow-lg"
    >
      <Icon aria-hidden className="mr-1 size-5 shrink-0" />
      <span className="flex-1 py-1 leading-snug">{t(toast.text)}</span>
      {toast.undo && (
        <button
          type="button"
          disabled={pending}
          onClick={() => toast.undo && undo(toast.undo)}
          className={button}
        >
          {t(pending ? "form.wait" : "toast.undo")}
        </button>
      )}
      {toast.open && (
        <Link href={toast.open} onClick={() => showToast(null)} className={button}>
          {t("toast.open")}
        </Link>
      )}
      <button
        type="button"
        aria-label={t("toast.close")}
        onClick={() => showToast(null)}
        className="flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-lg focus-visible:outline-2 focus-visible:outline-white"
      >
        <X aria-hidden className="size-5" />
      </button>
    </div>
  );
}
