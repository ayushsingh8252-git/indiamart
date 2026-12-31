import { MessageCircle } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

export async function HelpLink({ className }: { className?: string }) {
  const number = process.env.SUPPORT_WHATSAPP;
  if (!number) return null;
  const t = await getTranslator();
  return (
    <a
      href={`https://wa.me/${number}`}
      target="_blank"
      rel="noreferrer"
      className={cn(buttonVariants({ variant: "secondary" }), className)}
    >
      <MessageCircle aria-hidden className="size-5" />
      {t("help.whatsapp")}
    </a>
  );
}
