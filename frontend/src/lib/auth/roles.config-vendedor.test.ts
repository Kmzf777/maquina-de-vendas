import { describe, expect, it } from "vitest";
import { ROLE_PAGES, isAdminOnlyApiRoute, isAdminOnlyPage } from "./roles";

/**
 * Decisão "9 B" do Rafael (09/12/2026): a aba "Respostas Rápidas" de Configurações abre também
 * para o vendedor (João). A página passa a ser dele também; o que é de admin dentro dela (SLA,
 * Bling, preços da IA, landing pages, tags) continua só de admin, na tela e nas rotas.
 */
describe("Configurações aberta ao vendedor (9 B)", () => {
  it("a página /config é permitida para vendedor e deixa de ser só de admin", () => {
    expect(ROLE_PAGES.vendedor).toContain("/config");
    expect(isAdminOnlyPage("/config")).toBe(false);
    expect(isAdminOnlyPage("/config?tab=respostas-rapidas")).toBe(false);
  });

  it("as rotas de admin usadas pelas outras abas continuam bloqueadas ao vendedor", () => {
    expect(isAdminOnlyApiRoute("/api/admin/sla/config")).toBe(true);
    expect(isAdminOnlyApiRoute("/api/model-pricing")).toBe(true);
    expect(isAdminOnlyApiRoute("/api/lp-webhook")).toBe(true);
  });

  it("outras páginas de admin não mudam", () => {
    for (const p of ["/canais", "/estatisticas", "/trafego", "/representantes"]) expect(isAdminOnlyPage(p)).toBe(true);
  });
});
