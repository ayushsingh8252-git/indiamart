import { loseLead } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { Field, Select } from "@/components/ui/field";
import { getTranslator } from "@/lib/i18n";
import { LOST_REASONS } from "@/lib/options";

export async function LoseForm({ leadId }: { leadId: string }) {
  const t = await getTranslator();
  return (
    <ActionForm action={loseLead} submit="lead.lost.save" variant="secondary">
      <input type="hidden" name="id" value={leadId} />
      <Field label={t("lead.lost.why")}>
        <Select name="reason" defaultValue="" required>
          <option value="" disabled>
            {t("field.category.choose")}
          </option>
          {LOST_REASONS.map((reason) => (
            <option key={reason} value={reason}>
              {t(`lost.${reason}`)}
            </option>
          ))}
        </Select>
      </Field>
    </ActionForm>
  );
}
