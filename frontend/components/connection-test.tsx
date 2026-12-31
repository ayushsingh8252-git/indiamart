"use client";

import { CircleAlert, CircleCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { isIndiamartConnected } from "@/app/actions";
import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";

const WAIT_MS = 60_000;
const EVERY_MS = 3_000;

export function ConnectionTest() {
  const t = useT();
  const [state, setState] = useState<"idle" | "waiting" | "ok" | "failed">("idle");
  const active = useRef(true);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);

  async function test() {
    setState("waiting");
    const end = Date.now() + WAIT_MS;
    while (active.current) {
      // A failed check counts as "not yet": the next one may work
      if (await isIndiamartConnected().catch(() => false)) return setState("ok");
      if (Date.now() >= end) return setState("failed");
      await new Promise((resolve) => setTimeout(resolve, EVERY_MS));
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <Button type="button" variant="secondary" onClick={test} disabled={state === "waiting"}>
        {t(state === "waiting" ? "connection.checking" : "connection.test")}
      </Button>
      <div role="status">
        {state === "waiting" && <p>{t("connection.waiting")}</p>}
        {state === "ok" && (
          <p className="flex gap-2 rounded-lg bg-success/10 p-3">
            <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />
            {t("connection.ok")}
          </p>
        )}
        {state === "failed" && (
          <p className="flex gap-2 rounded-lg bg-destructive/10 p-3 text-destructive">
            <CircleAlert aria-hidden className="size-6 shrink-0" />
            {t("connection.failed")}
          </p>
        )}
      </div>
    </div>
  );
}
