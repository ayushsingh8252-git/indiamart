import { getTranslator } from "@/lib/i18n";

export default async function Loading() {
  const t = await getTranslator();
  return (
    <div aria-busy className="flex animate-pulse flex-col gap-4">
      <p className="sr-only">{t("form.wait")}</p>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="h-32 rounded-lg bg-secondary" />
        ))}
      </div>
      <div className="h-24 rounded-lg bg-secondary" />
      <div className="h-96 rounded-lg bg-secondary" />
    </div>
  );
}
