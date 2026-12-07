/**
 * @vitest-environment jsdom
 *
 * S13 (H11, 07/12/2026): com o chat estreito, o nome do lead encolhia até a inicial e o botão
 * da Valéria ficava por cima da etiqueta do canal, porque todos os botões eram rígidos e só o
 * nome cedia. Agora o nome tem largura mínima e os botões descem para uma segunda linha.
 * E "Lead bom" mostra o nome sempre: só a estrela não diz o que o botão faz.
 * (jsdom não calcula layout: aqui se confere a estrutura; a aparência pede conferência na tela.)
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

vi.mock("@/lib/supabase/client", () => ({ createClient: () => ({}) }));

import { ChatHeader } from "./chat-header";
import type { Conversation } from "@/lib/types";

beforeEach(() => {
  global.fetch = vi.fn(async () => ({
    ok: true, status: 200,
    json: async () => ({ lead_bom: false, segmento: "atacado", segmento_fonte: null }),
  })) as unknown as typeof fetch;
});
afterEach(cleanup);

function abrir() {
  return render(
    <ChatHeader
      conversation={{
        id: "conv-a",
        leads: { id: "lead-a", name: "Marcos da Padaria", phone: "5531999990000" },
        channels: { name: "NUMERO JOAO", mode: "ai" },
      } as unknown as Conversation}
      tags={[]}
      aiEnabled={false}
      onToggleAi={vi.fn()}
      followupEnabled
      onToggleFollowup={vi.fn()}
    />,
  );
}

const classes = (el: Element | null) => (el?.className ?? "").split(/\s+/);

describe("ChatHeader — chat estreito (S13)", () => {
  it("o cabeçalho quebra em duas linhas em vez de espremer o nome", async () => {
    abrir();
    await screen.findByRole("button", { name: "Lead bom" });
    const nome = screen.getByText("Marcos da Padaria");
    const cabecalho = nome.closest("[data-testid='cabecalho-conversa']")!;
    expect(classes(cabecalho)).toContain("flex-wrap");
    // o bloco do nome não encolhe abaixo de uma largura legível
    expect(classes(nome.parentElement)).toContain("min-w-[9rem]");
  });

  it("os botões ficam num grupo só, à direita, que desce inteiro para a linha de baixo", async () => {
    abrir();
    const leadBom = await screen.findByRole("button", { name: "Lead bom" });
    const grupo = screen.getByTestId("cabecalho-acoes");
    expect(classes(grupo)).toEqual(expect.arrayContaining(["flex", "flex-wrap", "justify-end", "ml-auto"]));
    for (const nome of ["Segmento do lead", "Finalizar Conversa", "Mais opções"]) {
      expect(grupo.contains(screen.getByRole("button", { name: nome }))).toBe(true);
    }
    expect(grupo.contains(leadBom)).toBe(true);
    expect(grupo.contains(screen.getByRole("button", { name: /Valéria IA/ }))).toBe(true);
    expect(grupo.contains(screen.getByText("Marcos da Padaria"))).toBe(false);
  });

  it("'Lead bom' mostra o nome sempre, não só a estrela", async () => {
    abrir();
    const leadBom = await screen.findByRole("button", { name: "Lead bom" });
    const rotulo = leadBom.querySelector("span") as HTMLElement;
    expect(rotulo.textContent).toBe("Lead bom");
    expect(classes(rotulo)).not.toContain("hidden");
  });
});
