import type { ReactNode } from "react";

/** A box that must be ticked before something is deleted. */
export function Confirm({ children }: { children: ReactNode }) {
  return (
    <label className="flex min-h-11 items-start gap-3 rounded-lg border border-input p-3">
      <input
        type="checkbox"
        name="sure"
        value="yes"
        required
        className="mt-0.5 size-5 shrink-0 accent-primary"
      />
      <span>{children}</span>
    </label>
  );
}
