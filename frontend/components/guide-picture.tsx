import { existsSync } from "node:fs";
import { join } from "node:path";

import { ChevronDown, EllipsisVertical, Lock, Pointer } from "lucide-react";
import type { ReactNode } from "react";

import { getTranslator } from "@/lib/i18n";
import { cn } from "@/lib/utils";

/** A real screenshot is used as soon as it is there: public/guide/im-2.png, im-3.png and so on. */
function screenshot(part: number): string | undefined {
  return ["png", "jpg", "webp"]
    .map((type) => `/guide/im-${part}.${type}`)
    .find((path) => existsSync(join(process.cwd(), "public", path)));
}

/** What to tap in the drawing. */
function Tap({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        "relative flex min-h-10 items-center rounded-lg bg-background px-3 font-bold text-foreground outline-3 outline-accent",
        className,
      )}
    >
      {children}
      <Pointer className="absolute -right-2 -bottom-4 size-7 fill-background text-foreground" />
    </span>
  );
}

const Line = ({ className }: { className?: string }) => (
  <span className={cn("block h-3 rounded-full bg-border", className)} />
);

const Box = ({ children }: { children: ReactNode }) => (
  <span className="flex min-h-10 items-center justify-between rounded-lg border border-input bg-background px-3">
    {children}
  </span>
);

// The words on IndiaMART's own pages, so they are not translated
const DRAWINGS: Record<number, ReactNode> = {
  2: (
    <div className="flex gap-4">
      <div className="flex w-44 flex-col gap-4 pt-1">
        <Line className="w-24" />
        <Tap>Lead Manager</Tap>
        <Line className="mt-2 w-28" />
        <Line className="w-20" />
      </div>
      <div className="flex-1 rounded-lg bg-secondary" />
    </div>
  ),
  3: (
    <div className="flex flex-col items-end gap-2">
      <div className="flex w-full items-center justify-between">
        <Line className="w-24" />
        <Tap className="px-2">
          <EllipsisVertical className="size-6" />
        </Tap>
      </div>
      <div className="mt-3 flex w-56 flex-col gap-2 rounded-lg border border-border bg-background p-3 shadow-sm">
        <span>Import/Export Leads</span>
        <Tap className="ml-3">Push API</Tap>
        <Line className="mt-4 w-24" />
      </div>
    </div>
  ),
  4: (
    <div className="flex flex-col gap-3">
      <Tap className="justify-between">
        Other <ChevronDown className="mr-4 size-5" />
      </Tap>
      <Box>LeadLocker</Box>
      <Box>
        <span className="truncate">https://…/webhooks/indiamart/…</span>
      </Box>
    </div>
  ),
  5: (
    <div className="flex flex-col items-center gap-3 py-2">
      <span className="text-lg font-bold">OTP</span>
      <span className="flex gap-2 outline-3 outline-offset-4 outline-accent">
        {[1, 2, 3, 4].map((i) => (
          <span
            key={i}
            className="flex size-11 items-center justify-center rounded-lg border border-input bg-background text-lg font-bold"
          >
            •
          </span>
        ))}
      </span>
    </div>
  ),
  6: (
    <div className="flex flex-col gap-3">
      <span className="text-primary underline">view sample webhook listener</span>
      <Box>
        <span className="truncate">https://…/webhooks/indiamart/…</span>
      </Box>
      <Tap className="w-24 justify-center bg-primary text-white">Test</Tap>
    </div>
  ),
};

/** Shows where to tap in IndiaMART. `alt` says the same in words. */
export async function GuidePicture({ part, alt }: { part: number; alt: string }) {
  const photo = screenshot(part);
  if (photo) {
    return <img src={photo} alt={alt} className="w-full rounded-lg border border-border" />;
  }
  if (!DRAWINGS[part]) return null;
  const t = await getTranslator();
  return (
    <figure className="flex flex-col gap-2">
      <div
        role="img"
        aria-label={alt}
        className="overflow-hidden rounded-lg border border-border bg-surface"
      >
        <div className="flex items-center gap-2 border-b border-border bg-secondary px-3 py-2 text-muted-foreground">
          <Lock className="size-4 shrink-0" />
          seller.indiamart.com
        </div>
        <div className="p-4 pb-6">{DRAWINGS[part]}</div>
      </div>
      <figcaption className="text-muted-foreground">{t("guide.drawing")}</figcaption>
    </figure>
  );
}
