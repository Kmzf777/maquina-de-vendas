// Proxy admin-only da visão por coorte do /trafego (S15, decisões A5 e H43). Repassa o JWT do admin
// (adminProxy) e só o período e as datas: a coorte não tem modo.
import { adminProxy } from "@/app/api/valeria-flow/_shared";

export async function GET(req: Request) {
  const sp = new URL(req.url).searchParams;
  const params: Record<string, string> = { period: sp.get("period") || "30d" };
  const dateFrom = sp.get("date_from");
  const dateTo = sp.get("date_to");
  if (dateFrom) params.date_from = dateFrom;
  if (dateTo) params.date_to = dateTo;
  return adminProxy(`/api/traffic/coorte?${new URLSearchParams(params).toString()}`);
}
