import { getTranslator } from "@/lib/i18n";

export default async function Loading() {
  const t = await getTranslator();
  return (
    <div aria-busy className="flex animate-pulse flex-col gap-4">
      <p className="sr-only">{t("form.wait")}</p>
      <div className="h-8 w-32 rounded-lg bg-secondary" />
      {[1, 2, 3].map((i) => (
        <div key={i} className="h-44 rounded-lg bg-secondary lg:h-32" />
      ))}
    </div>
  );
}
