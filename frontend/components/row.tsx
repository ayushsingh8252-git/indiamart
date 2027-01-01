import { UserRound } from "lucide-react";
import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

/** The first letter of a buyer's name, to tell buyers apart while scrolling. */
export function Avatar({ name, large }: { name: string | null; large?: boolean }) {
  // Intl, because in Hindi a letter and its vowel sign belong together
  const first = name && [...new Intl.Segmenter("hi").segment(name.trim())][0]?.segment;
  return (
    <span
      aria-hidden
      className={cn(
        "flex shrink-0 items-center justify-center rounded-full bg-primary/10 font-bold text-primary uppercase",
        large ? "size-14 text-2xl" : "size-11 text-lg",
      )}
    >
      {first || <UserRound className="size-6" />}
    </span>
  );
}

/** One item of a list. All of it opens the page of `RowTitle`, except for the buttons. */
export function Row({ className, ...props }: ComponentProps<"li">) {
  return (
    <li
      className={cn(
        "relative flex flex-col gap-3 rounded-lg border border-border bg-background p-4 shadow-sm transition-colors hover:border-primary/40 lg:flex-row lg:items-center lg:gap-6",
        className,
      )}
      {...props}
    />
  );
}

export function RowTitle({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      data-row
      href={href}
      className="min-w-0 text-lg leading-snug font-bold break-words after:absolute after:inset-0 after:rounded-lg focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-ring"
    >
      {children}
    </Link>
  );
}

/** Above the link that covers the row, so that these can be tapped. */
export function RowButtons({ children }: { children: ReactNode }) {
  return (
    <div className="relative grid shrink-0 grid-cols-2 items-end gap-2 lg:w-80">{children}</div>
  );
}
