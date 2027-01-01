"use client";

import { CircleCheck, Clock, LoaderCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { isIndiamartConnected } from "@/app/actions";
import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";

const TRIES = 200; // about 10 minutes
const EVERY_MS = 3_000;

/** Looks by itself whether something has arrived from IndiaMART. */
export function ConnectionTest() {
  const t = useT();
  const [state, setState] = useState<"waiting" | "ok" | "nothing">("waiting");

  useEffect(() => {
    if (state !== "waiting") return;
    let active = true;
    (async () => {
      for (let tries = 0; active && tries < TRIES;) {
        // While the seller is in IndiaMART there is nobody to tell; it is found on coming back
        if (document.visibilityState === "visible") {
          tries++;
          // A failed check counts as "not yet": the next one may work
          const connected = await isIndiamartConnected().catch(() => false);
          if (active && connected) return setState("ok");
        }
        await new Promise((resolve) => setTimeout(resolve, EVERY_MS));
      }
      if (active) setState("nothing");
    })();
    return () => {
      active = false;
    };
  }, [state]);

  return (
    <div role="status" data-connection={state}>
      {state === "waiting" && (
        <p className="flex gap-3 rounded-lg bg-surface p-3">
          <LoaderCircle aria-hidden className="size-6 shrink-0 animate-spin text-primary" />
          {t("connection.waiting")}
        </p>
      )}
      {state === "ok" && (
        <p className="flex gap-3 rounded-lg bg-success/10 p-3 font-medium">
          <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />
          {t("connection.ok")}
        </p>
      )}
      {state === "nothing" && (
        <div className="flex flex-col gap-3 rounded-lg border-2 border-accent bg-accent/10 p-3">
          <p className="flex gap-3">
            <Clock aria-hidden className="size-6 shrink-0 text-accent" />
            {t("connection.failed")}
          </p>
          <Button type="button" variant="secondary" onClick={() => setState("waiting")}>
            {t("connection.test")}
          </Button>
        </div>
      )}
    </div>
  );
}
