"use client";

import { FileCheck, FileUp } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { useT } from "@/components/i18n-provider";

const MAX_BYTES = 5 * 1024 * 1024;

/** Says at once if the file is too big, instead of after a slow upload. Goes inside a `Field`, which is the label. */
export function PdfInput({ required }: { required?: boolean }) {
  const t = useT();
  const [name, setName] = useState<string>();
  const input = useRef<HTMLInputElement>(null);

  function look() {
    const file = input.current?.files?.[0];
    setName(file?.name);
    const tooBig = (file?.size ?? 0) > MAX_BYTES;
    input.current?.setCustomValidity(tooBig ? t("error.pdf_too_big") : "");
    if (file) input.current?.reportValidity();
  }
  // On a slow phone the file can be chosen before this script runs
  useEffect(look, []);

  const Icon = name ? FileCheck : FileUp;
  return (
    <span className="relative flex min-h-24 cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed border-input bg-surface p-3 text-center font-medium text-primary focus-within:outline-2 focus-within:outline-ring hover:bg-primary/5">
      <Icon aria-hidden className="size-7" />
      <span className="max-w-full break-all">{name ?? t("quote.file.choose")}</span>
      {/* Invisible but in place, so that the browser can point at it if it is missing */}
      <input
        ref={input}
        type="file"
        name="file"
        accept="application/pdf"
        required={required}
        className="absolute inset-0 cursor-pointer opacity-0"
        onChange={look}
      />
    </span>
  );
}
