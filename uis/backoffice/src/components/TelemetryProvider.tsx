/**
 * HealthCore — TelemetryProvider
 * ===============================
 * Componente cliente que inicializa el sistema de telemetría y
 * captura eventos automáticos:
 *  - page_viewed (cada cambio de ruta)
 *  - frontend_error_captured (errores no capturados)
 *  - api_latency_recorded (monitoreo de rendimiento de API)
 *
 * Debe colocarse en el layout raíz, dentro de LocaleProvider.
 *
 * Uso:
 *   import { TelemetryProvider } from "@/components/TelemetryProvider";
 *   ...
 *   <TelemetryProvider>{children}</TelemetryProvider>
 */

"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { initTelemetry, track, resetSessionId } from "@/services/telemetry";

export function TelemetryProvider({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const prevPath = useRef<string | null>(null);

  useEffect(() => {
    // ── Inicializar servicio de telemetría ──
    initTelemetry();

    // ── Capturar errores globales del frontend ──
    const originalOnError = window.onerror;
    window.onerror = (
      message: string | Event,
      source?: string,
      lineno?: number,
      colno?: number,
      error?: Error
    ) => {
      track("frontend_error_captured", {
        error_message: typeof message === "string" ? message : "Script error",
        error_stack: error?.stack || null,
        page_path: window.location.pathname,
        component: error?.name || "Error",
      });
      if (originalOnError) {
        return originalOnError.call(window, message, source, lineno, colno, error);
      }
      return false;
    };

    // ── Capturar promesas rechazadas no manejadas ──
    const handleRejection = (event: PromiseRejectionEvent) => {
      track("frontend_error_captured", {
        error_message: event.reason?.message || "Unhandled Promise Rejection",
        error_stack: event.reason?.stack || null,
        page_path: window.location.pathname,
        component: "UnhandledRejection",
      });
    };
    window.addEventListener("unhandledrejection", handleRejection);

    // ── Performance: capturar métricas de carga de página ──
    if (typeof performance !== "undefined" && performance.getEntriesByType) {
      // Reportar cuando la página termine de cargar
      const reportPageLoad = () => {
        const perfEntries = performance.getEntriesByType("navigation");
        if (perfEntries.length > 0) {
          const nav = perfEntries[0] as PerformanceNavigationTiming;
          track("page_viewed", {
            page_path: pathname,
            load_time_ms: Math.round(nav.loadEventEnd - nav.startTime),
            dom_interactive_ms: Math.round(nav.domInteractive - nav.startTime),
            dom_complete_ms: Math.round(nav.domComplete - nav.startTime),
          });
        } else {
          // Fallback: medir desde el observer
          track("page_viewed", {
            page_path: pathname,
          });
        }
      };

      // Usar requestIdleCallback o setTimeout para no bloquear la carga
      if ("requestIdleCallback" in window) {
        requestIdleCallback(reportPageLoad, { timeout: 2000 });
      } else {
        setTimeout(reportPageLoad, 1000);
      }
    } else {
      track("page_viewed", { path: pathname });
    }

    return () => {
      window.onerror = originalOnError;
      window.removeEventListener("unhandledrejection", handleRejection);
    };
    // Ejecutar solo una vez al montar
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── page_viewed en cada cambio de ruta ──
  useEffect(() => {
    if (prevPath.current !== null && prevPath.current !== pathname) {
      track("page_viewed", { page_path: pathname, referrer: prevPath.current });
    }
    prevPath.current = pathname;
  }, [pathname]);

  return <>{children}</>;
}
