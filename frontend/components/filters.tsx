import Link from "next/link";

import { cn } from "@/lib/utils";

/** A row of choices that scrolls sideways on a narrow phone. */
export function Filters({
  choices,
  current,
}: {
  choices: { value: string; label: string; href: string; count?: number }[];
  current: string;
}) {
  return (
    <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 lg:mx-0 lg:px-0">
      {choices.map(({ value, label, href, count }) => (
        <Link
          key={value}
          href={href}
          aria-current={value === current ? "true" : undefined}
          className={cn(
            "inline-flex min-h-11 shrink-0 items-center gap-2 rounded-lg border px-3.5 font-medium",
            value === current
              ? "border-primary bg-primary text-primary-foreground"
              : "border-border bg-background hover:bg-primary/5",
          )}
        >
          {label}
          {!!count && (
            <span className="min-w-6 rounded-full bg-accent px-1.5 text-center font-bold text-foreground">
              {count}
            </span>
          )}
        </Link>
      ))}
    </div>
  );
}
