"use client";

import { Check, Copy } from "lucide-react";
import { useRef, useState } from "react";

import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import type { MessageKey } from "@/lib/i18n";

export function CopyField({
  label,
  value,
  button,
  variant,
}: {
  label: string;
  value: string;
  button: MessageKey;
  variant?: "secondary";
}) {
  const t = useT();
  const input = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      input.current?.select(); // copying is blocked, so select it for the seller to copy
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <label className="flex flex-col gap-1.5">
        <span className="font-medium">{label}</span>
        <Input ref={input} value={value} readOnly />
      </label>
      <Button type="button" variant={variant} onClick={copy}>
        {copied ? (
          <Check aria-hidden className="size-5" />
        ) : (
          <Copy aria-hidden className="size-5" />
        )}
        {t(copied ? "copy.done" : button)}
      </Button>
    </div>
  );
}
