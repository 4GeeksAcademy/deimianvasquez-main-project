"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import {
  fetchMonthlyClinicSupplyPerformance,
  type MonthlyClinicSupplyPerformance,
} from "@/services/reporting";
import { useLocale } from "@/services/locale-provider";

function formatCurrency(value: number, currency: "USD" | "GBP", locale: string) {
  return new Intl.NumberFormat(locale === "es" ? "es-US" : "en-GB", {
    style: "currency",
    currency,
    maximumFractionDigits: 2,
  }).format(value);
}

function formatCount(value: number, locale: string) {
  return new Intl.NumberFormat(locale === "es" ? "es" : "en-GB").format(value);
}

export default function ReportingPage() {
  const t = useTranslations("reporting");
  const { locale } = useLocale();
  const [report, setReport] = useState<MonthlyClinicSupplyPerformance | null>(null);
  const [month, setMonth] = useState("");
  const [loading, setLoading] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [error, setError] = useState(false);

  async function loadReport(selectedMonth?: string) {
    setLoading(true);
    setError(false);
    try {
      const result = await fetchMonthlyClinicSupplyPerformance(selectedMonth);
      setReport(result);
      if (result) setMonth(result.month_start.slice(0, 7));
    } catch {
      setError(true);
      setReport(null);
    } finally {
      setLoading(false);
      setHasLoaded(true);
    }
  }

  useEffect(() => {
    let active = true;
    fetchMonthlyClinicSupplyPerformance()
      .then((result) => {
        if (!active) return;
        setReport(result);
        if (result) setMonth(result.month_start.slice(0, 7));
      })
      .catch(() => {
        if (!active) return;
        setError(true);
        setReport(null);
      })
      .finally(() => {
        if (!active) return;
        setLoading(false);
        setHasLoaded(true);
      });

    return () => {
      active = false;
    };
  }, []);

  const totalConsumption = report?.clinics.reduce(
    (total, clinic) => total + clinic.supply_consumption_count,
    0
  ) ?? 0;
  const totalStockouts = report?.clinics.reduce(
    (total, clinic) => total + clinic.critical_stockout_count,
    0
  ) ?? 0;
  const totalExpiryLots = report?.clinics.reduce(
    (total, clinic) => total + clinic.expiry_risk_count,
    0
  ) ?? 0;
  const costByCurrency = report?.clinics.reduce<Record<string, number>>(
    (totals, clinic) => {
      totals[clinic.currency] = (totals[clinic.currency] ?? 0) + clinic.total_supply_cost;
      return totals;
    },
    {}
  ) ?? {};
  const monthLabel = report
    ? new Intl.DateTimeFormat(locale === "es" ? "es" : "en-GB", {
        month: "long",
        year: "numeric",
        timeZone: "UTC",
      }).format(new Date(`${report.month_start}T12:00:00Z`))
    : "";

  return (
    <div className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6 lg:px-8">
      <header className="flex flex-col gap-6 border-b border-border pb-6 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="mb-2 text-sm font-medium text-primary-700">HealthCore</p>
          <h1 className="font-heading text-3xl font-bold text-brand-900 sm:text-4xl">
            {t("title")}
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-text-secondary sm:text-base">
            {t("subtitle")}
          </p>
        </div>
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            void loadReport(month || undefined);
          }}
        >
          <label className="grid gap-1 text-sm font-medium text-text-primary">
            {t("period")}
            <input
              type="month"
              value={month}
              onChange={(event) => setMonth(event.target.value)}
              className="min-h-11 rounded-lg border border-border bg-surface px-3 text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700"
            />
          </label>
          <button
            type="submit"
            disabled={loading}
            className="min-h-11 rounded-lg bg-primary-700 px-4 text-sm font-semibold text-white hover:bg-primary-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {loading ? t("loading") : t("apply")}
          </button>
        </form>
      </header>

      {loading && (
        <p className="py-10 text-sm text-text-secondary" role="status" aria-live="polite">
          {t("loading")}
        </p>
      )}

      {!loading && error && (
        <section className="mt-8 border-l-4 border-error bg-surface px-5 py-4" role="alert">
          <p className="font-semibold text-text-primary">{t("error")}</p>
          <button
            type="button"
            onClick={() => void loadReport(month || undefined)}
            className="mt-3 min-h-11 text-sm font-semibold text-primary-700 underline underline-offset-4"
          >
            {t("retry")}
          </button>
        </section>
      )}

      {!loading && !error && !report && hasLoaded && (
        <p className="mt-8 border-y border-border py-8 text-text-secondary" role="status">
          {t("empty")}
        </p>
      )}

      {!loading && report && (
        <>
          <section aria-label={t("summary")} className="grid gap-x-8 sm:grid-cols-2 lg:grid-cols-4">
            <article className="border-b border-border py-5">
              <h2 className="text-sm font-semibold leading-5 text-text-secondary">
                {t("cost")}
              </h2>
              <p className="mt-3 text-2xl font-bold text-brand-900">
                {formatCurrency(costByCurrency.USD ?? 0, "USD", locale)}
              </p>
              <p className="mt-1 text-sm text-text-secondary">
                {formatCurrency(costByCurrency.GBP ?? 0, "GBP", locale)}
              </p>
            </article>
            <article className="border-b border-border py-5">
              <h2 className="text-sm font-semibold leading-5 text-text-secondary">
                {t("consumption")}
              </h2>
              <p className="mt-3 text-2xl font-bold text-brand-900">
                {formatCount(totalConsumption, locale)}
              </p>
            </article>
            <article className="border-b border-border py-5">
              <h2 className="text-sm font-semibold leading-5 text-text-secondary">
                {t("stockouts")}
              </h2>
              <p className="mt-3 text-2xl font-bold text-brand-900">
                {formatCount(totalStockouts, locale)}
              </p>
            </article>
            <article className="border-b border-border py-5">
              <h2 className="text-sm font-semibold leading-5 text-text-secondary">
                {t("expiry")}
              </h2>
              <p className="mt-3 text-2xl font-bold text-brand-900">
                {formatCount(totalExpiryLots, locale)}
              </p>
            </article>
          </section>

          <div className="mt-8 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="font-heading text-xl font-bold text-brand-900">
              {t("clinicResults")}
            </h2>
            <p className="text-sm text-text-secondary">
              {t("coveredPeriod")}: <span className="font-semibold capitalize">{monthLabel}</span>
            </p>
          </div>

          <div className="mt-4 divide-y divide-border border-y border-border">
            {report.clinics.map((clinic) => (
              <article
                className="grid gap-4 py-5 md:grid-cols-[minmax(8rem,1.1fr)_repeat(4,minmax(8rem,1fr))] md:items-start"
                key={clinic.clinic_id}
              >
                <div>
                  <h3 className="font-semibold text-text-primary">
                    {t("clinic", { id: clinic.clinic_id })}
                  </h3>
                  <p className="mt-1 text-sm text-text-secondary">
                    {clinic.country === "US" ? t("unitedStates") : t("unitedKingdom")}
                  </p>
                </div>
                <MetricValue label={t("cost")} value={formatCurrency(clinic.total_supply_cost, clinic.currency, locale)} />
                <MetricValue label={t("consumption")} value={formatCount(clinic.supply_consumption_count, locale)} />
                <MetricValue label={t("stockouts")} value={formatCount(clinic.critical_stockout_count, locale)} />
                <MetricValue label={t("expiry")} value={formatCount(clinic.expiry_risk_count, locale)} />

                {clinic.department_consumption.length > 0 && (
                  <details className="md:col-start-2 md:col-end-6">
                    <summary className="min-h-11 cursor-pointer py-2 text-sm font-medium text-primary-700 underline underline-offset-4">
                      {t("departmentBreakdown")}
                    </summary>
                    <ul className="grid gap-x-6 gap-y-2 border-l-2 border-primary-100 pl-4 sm:grid-cols-2">
                      {clinic.department_consumption.map((department) => (
                        <li
                          className="flex justify-between gap-4 text-sm"
                          key={department.department}
                        >
                          <span className="text-text-secondary">{department.department}</span>
                          <span className="font-semibold text-text-primary">
                            {formatCount(department.supply_consumption_count, locale)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </article>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function MetricValue({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs font-medium text-text-secondary">{label}</p>
      <p className="mt-1 font-semibold tabular-nums text-text-primary">{value}</p>
    </div>
  );
}