import Link from "next/link";

import { cn } from "@/lib/utils";

/** A row of choices that scrolls sideways on a narrow phone. */
export function Filters({
  choices,
  current,
}: {
  choices: { value: string; label: string; href: string }[];
  current: string;
}) {
  return (
    <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 lg:mx-0 lg:px-0">
      {choices.map(({ value, label, href }) => (
        <Link
          key={value}
          href={href}
          aria-current={value === current ? "true" : undefined}
          className={cn(
            "inline-flex min-h-11 shrink-0 items-center rounded-lg px-4 font-medium",
            value === current ? "bg-primary text-primary-foreground" : "bg-secondary",
          )}
        >
          {label}
        </Link>
      ))}
    </div>
  );
}
