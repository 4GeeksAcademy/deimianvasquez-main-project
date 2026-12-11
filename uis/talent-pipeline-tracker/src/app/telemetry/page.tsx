"use client";

import { useCallback, useEffect, useState } from "react";
import { Header } from "@/components/layout/Header";

interface TelemetryReport {
  period: {
    from: string;
    to: string;
  };
  metrics: {
    events_per_day: Array<Record<string, string | number>>;
    error_rate_by_type: Array<Record<string, string | number>>;
    latency_by_endpoint: Array<Record<string, string | number>>;
    auth_failure_rate: Array<Record<string, string | number>>;
  };
}

const API_BASE = "http://127.0.0.1:8000";

function MetricTable({
  title,
  rows,
  emptyMessage,
}: {
  title: string;
  rows: Array<Record<string, string | number>>;
  emptyMessage: string;
}) {
  const columns = rows.length > 0 ? Object.keys(rows[0]) : [];

  return (
    <section className="overflow-hidden rounded-lg border border-border bg-surface">
      <h2 className="border-b border-border px-4 py-3 font-heading text-lg font-semibold text-text-primary">
        {title}
      </h2>
      {rows.length === 0 ? (
        <p className="px-4 py-6 text-sm text-text-secondary">{emptyMessage}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead className="bg-surface-muted text-text-secondary">
              <tr>
                {columns.map((column) => (
                  <th key={column} className="px-4 py-3 font-semibold">
                    {column.replaceAll("_", " ")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rowIndex) => (
                <tr key={rowIndex} className="border-t border-border">
                  {columns.map((column) => (
                    <td key={column} className="px-4 py-3 text-text-primary">
                      {typeof row[column] === "number"
                        ? Number(row[column]).toFixed(2)
                        : String(row[column])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export default function TelemetryPage() {
  const [report, setReport] = useState<TelemetryReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const loadReport = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const response = await fetch(`${API_BASE}/telemetry/report`, {
        cache: "no-store",
      });
      if (!response.ok) {
        throw new Error(`Request failed with status ${response.status}`);
      }
      setReport(await response.json());
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Could not load telemetry report"
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadReport();
  }, [loadReport]);

  return (
    <>
      <Header />
      <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:px-8">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="font-heading text-2xl font-bold text-text-primary">
              Telemetry Report
            </h1>
            {report && (
              <p className="mt-1 text-sm text-text-secondary">
                Period: {report.period.from} to {report.period.to}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={loadReport}
            disabled={loading}
            className="min-h-11 rounded-lg bg-primary-700 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-primary-800 focus:outline-none focus:ring-2 focus:ring-primary-700 focus:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60"
          >
            Refresh
          </button>
        </div>

        {loading && (
          <p className="text-sm text-text-secondary" role="status">
            Loading operational telemetry...
          </p>
        )}

        {error && (
          <p className="rounded-lg border border-error px-4 py-3 text-sm text-error" role="alert">
            {error}
          </p>
        )}

        {report && (
          <div className="grid gap-6 lg:grid-cols-2">
            <MetricTable
              title="Events per day"
              rows={report.metrics.events_per_day}
              emptyMessage="No events found for this period."
            />
            <MetricTable
              title="Error rate by type"
              rows={report.metrics.error_rate_by_type}
              emptyMessage="No error metrics found for this period."
            />
            <MetricTable
              title="Latency by endpoint"
              rows={report.metrics.latency_by_endpoint}
              emptyMessage="No latency events found for this period."
            />
            <MetricTable
              title="Authentication failure rate"
              rows={report.metrics.auth_failure_rate}
              emptyMessage="No login events found for this period."
            />
          </div>
        )}
      </main>
    </>
  );
}
