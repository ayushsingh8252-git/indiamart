"use client";

import { useT } from "@/components/i18n-provider";
import { Input } from "@/components/ui/field";

const MAX_BYTES = 5 * 1024 * 1024;

/** Says at once if the file is too big, instead of after a slow upload. */
export function PdfInput({ required }: { required?: boolean }) {
  const t = useT();
  return (
    <Input
      type="file"
      name="file"
      accept="application/pdf"
      required={required}
      className="py-2"
      onChange={({ currentTarget }) => {
        const tooBig = (currentTarget.files?.[0]?.size ?? 0) > MAX_BYTES;
        currentTarget.setCustomValidity(tooBig ? t("error.pdf_too_big") : "");
        currentTarget.reportValidity();
      }}
    />
  );
}
