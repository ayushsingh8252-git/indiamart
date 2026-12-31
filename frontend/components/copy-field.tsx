"use client";

import { Check, Copy } from "lucide-react";
import { useRef, useState } from "react";

import { useT } from "@/components/i18n-provider";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";

export function CopyField({ label, value }: { label: string; value: string }) {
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
      <Input ref={input} aria-label={label} value={value} readOnly />
      <Button type="button" onClick={copy}>
        {copied ? <Check aria-hidden className="size-5" /> : <Copy aria-hidden className="size-5" />}
        {t(copied ? "copy.done" : "copy.button")}
      </Button>
    </div>
  );
}
