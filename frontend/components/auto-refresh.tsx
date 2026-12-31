"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

/** New leads and replies appear without reloading the page. */
export function AutoRefresh() {
  const router = useRouter();
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, 60_000);
    return () => clearInterval(timer);
  }, [router]);
  return null;
}
