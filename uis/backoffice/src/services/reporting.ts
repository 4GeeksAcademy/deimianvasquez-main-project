import { API_BASE, fetchWithAuth } from "@/services/api";

export interface DepartmentConsumption {
  department: string;
  supply_consumption_count: number;
}

export interface ClinicSupplyPerformance {
  clinic_id: string;
  country: "US" | "UK";
  total_supply_cost: number;
  supply_consumption_count: number;
  critical_stockout_count: number;
  expiry_risk_count: number;
  currency: "USD" | "GBP";
  department_consumption: DepartmentConsumption[];
}

export interface MonthlyClinicSupplyPerformance {
  month_start: string;
  clinics: ClinicSupplyPerformance[];
}

export async function fetchMonthlyClinicSupplyPerformance(
  monthStart?: string
): Promise<MonthlyClinicSupplyPerformance | null> {
  const query = monthStart ? `?month_start=${monthStart}-01` : "";
  const response = await fetchWithAuth(
    `${API_BASE}/reporting/monthly-clinic-supply-performance${query}`
  );

  if (response.status === 404) return null;
  if (!response.ok) {
    throw new Error(`Reporting request failed (${response.status})`);
  }

  return response.json() as Promise<MonthlyClinicSupplyPerformance>;
}