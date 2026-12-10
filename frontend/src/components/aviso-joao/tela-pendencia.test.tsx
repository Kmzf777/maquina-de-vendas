/**
 * @vitest-environment jsdom
 *
 * A tela de UMA pendência do aviso "João, leia" (H5): nome do cliente grande, contexto curto,
 * uma pergunta e botões grandes. Sem estimativa de tempo (H35): só "faltam N".
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { TelaPendencia } from "./tela-pendencia";
import type { ItemTela } from "@/lib/aviso-joao-servidor";

afterEach(cleanup);

function item(extra: Partial<ItemTela> = {}): ItemTela {
  return {
    id: "p1",
    tipo: "segmento",
    lead_id: "23a433fe-0000-4000-8000-000000000001",
    alvo_id: "23a433fe-0000-4000-8000-000000000001",
    outro_lead_id: null,
    contexto: {
      primeiro_nome: "José",
      linhas: ["4 pedidos de agosto a novembro · R$ 43.748", "Hoje está gravado como consumo."],
      sugestao: "private_label",
    },
    ...extra,
  };
}

function tela(props: Partial<Parameters<typeof TelaPendencia>[0]> = {}) {
  const fns = { onResponder: vi.fn(), onAtender: vi.fn(), onAbrirConversa: vi.fn() };
  render(<TelaPendencia item={item()} faltam={311} enviando={false} erro={null} {...fns} {...props} />);
  return fns;
}

describe("TelaPendencia", () => {
  it("título, quanto falta, nome em destaque, id curto e o contexto", () => {
    tela();
    expect(screen.getByRole("heading", { name: /joão, leia/i })).toBeTruthy();
    expect(screen.getByText(/faltam 311/i)).toBeTruthy();
    expect(screen.getByTestId("nome-cliente").textContent).toBe("José");
    expect(screen.getByText(/23a433fe/)).toBeTruthy();
    expect(screen.getByText(/R\$ 43\.748/)).toBeTruthy();
    expect(screen.getByText(/esse cliente é o quê\?/i)).toBeTruthy();
  });

  it("nunca mostra estimativa de tempo (H35)", () => {
    tela();
    expect(document.body.textContent ?? "").not.toMatch(/minuto|hora|segundo/i);
  });

  it("botões na ordem, o sugerido em destaque e o 'não sei' por último", () => {
    tela();
    const botoes = within(screen.getByTestId("respostas")).getAllByRole("button");
    expect(botoes.map((b) => b.textContent)).toEqual([
      "Atacado", "Private label", "Consumo (pessoa física)", "Não sei · volta em 7 dias",
    ]);
    expect(botoes[1].getAttribute("data-sugerido")).toBe("sim");
    expect(botoes[0].getAttribute("data-sugerido")).toBeNull();
  });

  it("um toque responde com o valor do botão", () => {
    const { onResponder } = tela();
    fireEvent.click(screen.getByRole("button", { name: "Private label" }));
    expect(onResponder).toHaveBeenCalledWith("private_label");
  });

  it("enquanto grava, os botões ficam travados (sem toque em dobro)", () => {
    const { onResponder } = tela({ enviando: true });
    const b = screen.getByRole("button", { name: "Atacado" }) as HTMLButtonElement;
    expect(b.disabled).toBe(true);
    fireEvent.click(b);
    expect(onResponder).not.toHaveBeenCalled();
  });

  it("'Preciso atender um cliente' e 'Abrir a conversa' sempre à mão", () => {
    const { onAtender, onAbrirConversa } = tela();
    fireEvent.click(screen.getByRole("button", { name: /preciso atender um cliente/i }));
    expect(onAtender).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /abrir a conversa/i }));
    expect(onAbrirConversa).toHaveBeenCalledWith("23a433fe-0000-4000-8000-000000000001");
  });

  it("venda: kit, pedido ou não é venda real", () => {
    tela({ item: item({ tipo: "venda", contexto: { primeiro_nome: "Alessandro", linhas: ["Kit degustacao"] } }) });
    expect(screen.getByText(/essa venda foi o quê\?/i)).toBeTruthy();
    expect(screen.getByRole("button", { name: /não é venda real/i })).toBeTruthy();
  });

  it("mesma pessoa: mostra os dois cadastros", () => {
    tela({
      item: item({
        tipo: "mesma_pessoa",
        outro_lead_id: "fa3dff70-0000-4000-8000-000000000009",
        contexto: { primeiro_nome: "Wolmy", linhas: ["1 venda"], outro: { primeiro_nome: "Wolmy", linhas: ["2 vendas"] } },
      }),
    });
    expect(screen.getByText(/é a mesma pessoa\?/i)).toBeTruthy();
    expect(screen.getByText("2 vendas")).toBeTruthy();
    expect(screen.getByText(/fa3dff70/)).toBeTruthy();
  });

  it("motivo da perda: os motivos da lista oficial, com o texto de cada um", () => {
    tela({ item: item({ tipo: "motivo_perda", contexto: { primeiro_nome: "Ana", linhas: [] } }) });
    expect(screen.getByRole("button", { name: "Frete" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Era consumidor final (uso próprio)" })).toBeTruthy();
  });

  it("mostra o erro da última tentativa", () => {
    tela({ erro: "Não deu para gravar agora. Tente de novo." });
    expect(screen.getByRole("alert").textContent).toContain("Não deu para gravar");
  });
});
