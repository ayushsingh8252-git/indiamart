import { CircleCheck, CirclePlay } from "lucide-react";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { connectWhatsApp, nextStep, saveCatalogue, saveWhatsApp } from "@/app/actions";
import { ActionForm } from "@/components/action-form";
import { ConnectButton } from "@/components/connect-button";
import { ConnectWhatsApp, PaymentCard } from "@/components/connect-whatsapp";
import { ConnectionTest } from "@/components/connection-test";
import { CopyField } from "@/components/copy-field";
import { HelpLink } from "@/components/help-link";
import { Card, Page } from "@/components/page";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { WhatsAppStatus } from "@/components/whatsapp-status";
import { getWhatsApp, homeFor, requireSeller, type Seller } from "@/lib/api";
import { getTranslator } from "@/lib/i18n";
import { CATEGORIES, STATES, STEPS, type Step } from "@/lib/options";

const folded = "rounded-lg border border-border px-4 py-1";
const summary = "min-h-11 cursor-pointer py-2.5 font-medium";

async function StepForm({ step, seller }: { step: Step; seller: Seller }) {
  const t = await getTranslator();
  if (step === "im") {
    return (
      <>
        <CopyField label={t("onboarding.im.address")} value={seller.indiamart_url} />
        <ol className="flex list-decimal flex-col gap-2 pl-5">
          <li>{t("onboarding.im.step1")}</li>
          <li>{t("onboarding.im.step2")}</li>
          <li>{t("onboarding.im.step3")}</li>
          <li>{t("onboarding.im.step4")}</li>
        </ol>
        <ConnectionTest />
        <ActionForm action={nextStep} submit="onboarding.im.submit">
          <input type="hidden" name="step" value="im" />
        </ActionForm>
      </>
    );
  }
  if (step === "wa") {
    const { connected, expired, card, signup } = await getWhatsApp();
    const again = expired && signup !== null;
    const numberForm = (variant?: "secondary") => (
      <ActionForm action={saveWhatsApp} submit="whatsapp.request" variant={variant}>
        <Field label={t("onboarding.wa.number")} hint={t("onboarding.wa.hint")}>
          <Input
            name="wa_number"
            type="tel"
            placeholder="98250 12345"
            defaultValue={seller.wa_number ?? ""}
            required
          />
        </Field>
      </ActionForm>
    );
    return (
      <>
        {signup && (!connected || again) && <ConnectWhatsApp signup={signup} again={again} />}
        {again ? null : connected ? (
          <>
            <WhatsAppStatus number={seller.wa_number} />
            {card !== "ok" && <PaymentCard needed={card === "needed"} />}
            <ActionForm action={nextStep} submit="onboarding.continue">
              <input type="hidden" name="step" value="wa" />
            </ActionForm>
          </>
        ) : seller.wa_number ? (
          <>
            <div className="flex gap-3 rounded-lg bg-success/10 p-3">
              <CircleCheck aria-hidden className="size-6 shrink-0 text-success" />
              <div>
                <p className="font-medium">{t("whatsapp.requested")}</p>
                <p>{t("whatsapp.requested.body").replace("{number}", seller.wa_number)}</p>
              </div>
            </div>
            <ActionForm action={nextStep} submit="onboarding.continue">
              <input type="hidden" name="step" value="wa" />
            </ActionForm>
            <details className={folded}>
              <summary className={summary}>{t("whatsapp.other_number")}</summary>
              <div className="mt-2 mb-4">{numberForm("secondary")}</div>
            </details>
          </>
        ) : signup ? (
          <details className={folded}>
            <summary className={summary}>{t("whatsapp.help")}</summary>
            <div className="mt-2 mb-4">{numberForm("secondary")}</div>
          </details>
        ) : (
          numberForm()
        )}
        {signup && connected && !again && (
          <details className={folded}>
            <summary className={summary}>{t("whatsapp.other_number")}</summary>
            <div className="mt-2 mb-4">
              <ConnectButton signup={signup} variant="secondary" />
            </div>
          </details>
        )}
        <details className={folded}>
          <summary className={summary}>
            {t(connected ? "whatsapp.change" : "whatsapp.have_details")}
          </summary>
          <p className="mb-4 text-muted-foreground">{t("whatsapp.details_hint")}</p>
          <div className="mb-4">
            <ActionForm action={connectWhatsApp} submit="whatsapp.connect" variant="secondary">
              <Field label={t("whatsapp.phone_id")}>
                <Input name="wa_phone_id" inputMode="numeric" autoComplete="off" required />
              </Field>
              <Field label={t("whatsapp.account_id")}>
                <Input name="wa_waba_id" inputMode="numeric" autoComplete="off" required />
              </Field>
              <Field label={t("whatsapp.token")}>
                <Input name="wa_token" type="password" autoComplete="off" required />
              </Field>
            </ActionForm>
          </div>
        </details>
      </>
    );
  }
  return (
    <ActionForm action={saveCatalogue} submit="onboarding.save">
      <Field label={t("onboarding.catalogue.text")} hint={t("onboarding.catalogue.hint")}>
        <Textarea
          name="catalogue_text"
          rows={6}
          maxLength={20000}
          placeholder={t("onboarding.catalogue.example")}
          defaultValue={seller.catalogue_text ?? ""}
          required
        />
      </Field>
      <details className={folded}>
        <summary className={summary}>{t("onboarding.catalogue.more")}</summary>
        <div className="mt-2 mb-4 flex flex-col gap-4">
          <Field label={t("field.category")}>
            <Select name="category" defaultValue={seller.category}>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {t(`category.${c}`)}
                </option>
              ))}
            </Select>
          </Field>
          <fieldset>
            <legend className="font-medium">{t("onboarding.catalogue.states")}</legend>
            <p className="mt-1.5 text-muted-foreground">{t("onboarding.catalogue.states_hint")}</p>
            <div className="mt-2 max-h-64 overflow-y-auto rounded-lg border border-input px-3">
              {STATES.map((state) => (
                <label key={state} className="flex min-h-11 items-center gap-3">
                  <input
                    type="checkbox"
                    name="delivery_states"
                    value={state}
                    defaultChecked={seller.delivery_states.includes(state)}
                    className="size-5 shrink-0 accent-primary"
                  />
                  {t(`state.${state}`)}
                </label>
              ))}
            </div>
          </fieldset>
          <Field label={t("onboarding.catalogue.minimum")} hint={t("onboarding.optional")}>
            <Input
              name="min_order_value"
              inputMode="numeric"
              defaultValue={seller.min_order_value ?? ""}
            />
          </Field>
        </div>
      </details>
    </ActionForm>
  );
}

export default async function OnboardingPage({ params }: { params: Promise<{ step: string }> }) {
  const requested = (await params).step;
  const step = STEPS.find((s) => s === requested);
  if (!step) notFound();
  const seller = await requireSeller();
  if (seller.deletes_on) redirect(homeFor(seller));
  const t = await getTranslator();
  const position = STEPS.indexOf(step);
  const done = seller.onboarding_step === "done";

  return (
    <Page>
      {done ? (
        <Link href="/dashboard" className="inline-flex min-h-11 items-center self-start font-medium text-primary underline">
          {t("onboarding.home")}
        </Link>
      ) : (
        <>
          <div className="flex items-center justify-between">
            <p>
              {t("onboarding.progress")
                .replace("{step}", String(position + 1))
                .replace("{total}", String(STEPS.length))}
            </p>
            {position > 0 && (
              <Link
                href={`/onboarding/${STEPS[position - 1]}`}
                className="inline-flex min-h-11 items-center font-medium text-primary underline"
              >
                {t("onboarding.back")}
              </Link>
            )}
          </div>
          <progress
            aria-label={t("onboarding.title")}
            max={STEPS.length}
            value={position + 1}
            className="h-2 w-full appearance-none overflow-hidden rounded-full bg-secondary [&::-moz-progress-bar]:bg-primary [&::-webkit-progress-bar]:bg-secondary [&::-webkit-progress-value]:bg-primary"
          />
        </>
      )}
      <h1 className="text-2xl font-bold">{t(`onboarding.${step}.title`)}</h1>
      <Card>
        <div className="flex items-center gap-3 rounded-lg bg-surface p-4 text-muted-foreground">
          <CirclePlay aria-hidden className="size-6 shrink-0" />
          {t("onboarding.video")}
        </div>
        <StepForm step={step} seller={seller} />
      </Card>
      {!done && !(step === "wa" && seller.wa_number) && (
        <ActionForm action={nextStep} submit="onboarding.skip" variant="secondary">
          <input type="hidden" name="step" value={step} />
        </ActionForm>
      )}
      <HelpLink />
      {!done && (
        <Link
          href="/account"
          className="inline-flex min-h-11 items-center self-center font-medium text-primary underline"
        >
          {t("account.title")}
        </Link>
      )}
    </Page>
  );
}
