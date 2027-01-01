import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

const TONES = {
  plain: "bg-secondary",
  good: "bg-success/15",
  warn: "bg-accent/20",
  strong: "bg-accent font-bold",
  brand: "bg-primary/10 text-primary",
};
export type Tone = keyof typeof TONES;

/** A state. Round and without a border, so that nobody takes it for a button. */
export function Pill({
  tone = "plain",
  className,
  ...props
}: { tone?: Tone } & ComponentProps<"span">) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-0.5 font-medium whitespace-nowrap text-foreground",
        TONES[tone],
        className,
      )}
      {...props}
    />
  );
}
