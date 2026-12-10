/**
 * /trafego por coorte (S15): o proxy repassa o JWT do admin e só o período e as datas.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const adminProxy = vi.fn();
vi.mock("@/app/api/valeria-flow/_shared", () => ({ adminProxy: (...a: unknown[]) => adminProxy(...a) }));

import { GET } from "./coorte/route";

beforeEach(() => {
  adminProxy.mockReset();
  adminProxy.mockResolvedValue(Response.json({ ok: true }));
});

describe("proxy da coorte", () => {
  it("sem nada pede os últimos 30 dias", async () => {
    await GET(new Request("http://x/api/traffic/coorte"));
    expect(adminProxy).toHaveBeenCalledWith("/api/traffic/coorte?period=30d");
  });

  it("repassa as datas e ignora o resto", async () => {
    await GET(new Request("http://x/api/traffic/coorte?period=90d&date_from=2026-09-01&date_to=2026-09-30&mode=lead"));
    expect(adminProxy).toHaveBeenCalledWith("/api/traffic/coorte?period=90d&date_from=2026-09-01&date_to=2026-09-30");
  });
});
