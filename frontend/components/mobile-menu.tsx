"use client";

import { Menu, X } from "lucide-react";
import { usePathname } from "next/navigation";
import { useState, type ReactNode } from "react";

import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";

export function MobileMenu({ children }: { children: ReactNode }) {
  const t = useT();
  const path = usePathname();
  // Remembering where it was opened closes it as soon as the page changes
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === path;
  const Icon = open ? X : Menu;
  return (
    <div className="lg:hidden">
      <Button
        variant="secondary"
        className="px-3"
        aria-expanded={open}
        aria-label={t(open ? "nav.close" : "nav.menu")}
        onClick={() => setOpenOn(open ? null : path)}
      >
        <Icon aria-hidden className="size-6" />
      </Button>
      {open && (
        <div
          className="absolute inset-x-0 top-full z-10 border-b border-border bg-background p-4 shadow-lg"
          onClick={(event) => {
            if ((event.target as HTMLElement).closest("a")) setOpenOn(null);
          }}
        >
          {children}
        </div>
      )}
    </div>
  );
}
