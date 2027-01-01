"use client";

import { Eye, EyeOff } from "lucide-react";
import { useState, type ComponentProps } from "react";

import { useT } from "@/components/i18n-provider";
import { Input } from "@/components/ui/field";

/** With a button to see what was typed: mistakes are hard to spot on a phone. */
export function PasswordInput(props: Omit<ComponentProps<"input">, "type">) {
  const t = useT();
  const [shown, setShown] = useState(false);
  const Icon = shown ? EyeOff : Eye;
  return (
    <span className="relative block">
      <Input {...props} type={shown ? "text" : "password"} className="pr-12" />
      <button
        type="button"
        aria-label={t(shown ? "field.password.hide" : "field.password.show")}
        onClick={() => setShown(!shown)}
        className="absolute inset-y-0 right-0 flex size-11 cursor-pointer items-center justify-center rounded-lg text-muted-foreground focus-visible:outline-2 focus-visible:outline-ring"
      >
        <Icon aria-hidden className="size-5" />
      </button>
    </span>
  );
}
