import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Something that opens with a tap. `plain` is for inside a card that already has a border. */
export function Fold({
  title,
  plain,
  open,
  className,
  children,
}: {
  title: ReactNode;
  plain?: boolean;
  open?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <details
      open={open}
      className={cn(!plain && "rounded-lg border border-border bg-background px-4 py-1", className)}
    >
      <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-lg py-2 font-medium focus-visible:outline-2 focus-visible:outline-ring">
        {title}
        <ChevronDown aria-hidden className="size-5 shrink-0 text-muted-foreground" />
      </summary>
      <div className={cn("mt-2", !plain && "mb-4")}>{children}</div>
    </details>
  );
}
