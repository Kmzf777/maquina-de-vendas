/** @vitest-environment jsdom */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

/**
 * "9 B" (Rafael, 09/12/2026): o vendedor entra em Configurações e vê SÓ a aba "Respostas
 * Rápidas", já aberta. O administrador continua vendo todas as abas.
 */

const papel = vi.hoisted(() => ({ atual: "vendedor" as string | undefined }));
vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({ auth: { getUser: () => Promise.resolve({ data: { user: { app_metadata: { role: papel.atual } } } }) } }),
}));
vi.mock("@/components/config/tags-tab", () => ({ TagsTab: () => <div>aba-tags</div> }));
vi.mock("@/components/config/pricing-tab", () => ({ PricingTab: () => <div>aba-precos</div> }));
vi.mock("@/components/config/lp-webhook-tab", () => ({ LpWebhookTab: () => <div>aba-lp</div> }));
vi.mock("@/components/config/sla-tab", () => ({ SlaTab: () => <div>aba-sla</div> }));
vi.mock("@/components/config/bling-settings", () => ({ BlingSettings: () => <div>aba-bling</div> }));
vi.mock("@/components/config/quick-replies-modal", () => ({ QuickRepliesModal: () => null }));

import ConfigPage from "./page";

afterEach(cleanup);

const abas = () => screen.getAllByRole("button").map((b) => b.textContent?.trim()).filter((t) => t !== "Gerenciar");

describe("Configurações por papel", () => {
  it("vendedor: só a aba Respostas Rápidas, já aberta, sem nenhuma aba de admin", async () => {
    papel.atual = "vendedor";
    render(<ConfigPage />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Gerenciar" })).toBeTruthy());
    expect(abas()).toEqual(["Respostas Rápidas"]);
    for (const conteudo of ["aba-tags", "aba-precos", "aba-lp", "aba-sla", "aba-bling"]) {
      expect(screen.queryByText(conteudo)).toBeNull();
    }
  });

  it("login sem papel é tratado como vendedor (nada de admin aparece)", async () => {
    papel.atual = undefined;
    render(<ConfigPage />);
    await waitFor(() => expect(screen.getByRole("button", { name: "Gerenciar" })).toBeTruthy());
    expect(abas()).toEqual(["Respostas Rápidas"]);
  });

  it("admin: todas as abas, abrindo em Tags como antes", async () => {
    papel.atual = "admin";
    render(<ConfigPage />);
    await waitFor(() => expect(abas()).toEqual(["Tags", "Precos IA", "Landing Pages", "Respostas Rápidas", "SLA", "Bling"]));
    expect(screen.getByText("aba-tags")).toBeTruthy();
  });
});
