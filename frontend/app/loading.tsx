import { getTranslator } from "@/lib/i18n";

export default async function Loading() {
  const t = await getTranslator();
  return (
    <main aria-busy className="mx-auto flex max-w-md animate-pulse flex-col gap-4 p-4 pt-20">
      <p className="sr-only">{t("form.wait")}</p>
      <div className="h-8 w-2/3 rounded-lg bg-secondary" />
      <div className="h-48 rounded-lg bg-secondary" />
    </main>
  );
}
