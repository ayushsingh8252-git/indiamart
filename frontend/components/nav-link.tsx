"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export const navItem =
  "flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg px-3 font-medium hover:bg-secondary focus-visible:outline-2 focus-visible:outline-ring";

/** A line of the menu that shows where you are. */
export function NavLink({ href, children }: { href: string; children: ReactNode }) {
  const path = usePathname();
  const active = path === href || path.startsWith(`${href}/`);
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(navItem, active && "bg-primary/10 text-primary hover:bg-primary/10")}
    >
      {children}
    </Link>
  );
}
