/**
 * @vitest-environment jsdom
 *
 * Pop-up "foram para Em atenção" (H79, resposta 13 A): no meio da tela, lista agrupada e "Vi".
 * Cliente sem card: o João escolhe o funil (resposta 12).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { AvisoEmAtencaoJanela } from "@/components/aviso-em-atencao/aviso-em-atencao";
import type { ItemAviso } from "@/lib/aviso-em-atencao";

afterEach(cleanup);

const item = (p: Partial<ItemAviso>): ItemAviso => ({
  id: "a1", lead_id: "L1", deal_id: "D1", origem: "alerta", precisa_card: false, nome: "Carlos",
  empresa: "Empório Serra", valor_12m: 9029, dias_sem_pedido: 79, criado_em: "2026-12-09T09:00:00Z", ...p,
});

describe("AvisoEmAtencaoJanela", () => {
  it("nada a mostrar: não abre", () => {
    render(<AvisoEmAtencaoJanela itens={[]} onVi={vi.fn()} onEscolher={vi.fn()} />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("janela no meio da tela, com a contagem e a lista", () => {
    render(<AvisoEmAtencaoJanela itens={[item({}), item({ id: "a2", nome: "Ana", origem: "regua" })]} onVi={vi.fn()} onEscolher={vi.fn()} />);
    const janela = screen.getByRole("dialog");
    expect(janela.getAttribute("aria-modal")).toBe("true");
    expect(screen.getByRole("heading").textContent).toMatch(/2 clientes pararam de comprar/);
    expect(screen.getByText("Carlos")).toBeTruthy();
    expect(screen.getAllByText(/R\$ 9\.029 em 12 meses · 79 dias sem pedido/)).toHaveLength(2);
    expect(screen.getByText("lembrete automático")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Abrir conversa de Carlos/ }).getAttribute("href")).toBe("/conversas?lead_id=L1");
  });

  it("'Vi' marca os que já têm card", async () => {
    const onVi = vi.fn().mockResolvedValue(undefined);
    render(<AvisoEmAtencaoJanela itens={[item({}), item({ id: "a2" })]} onVi={onVi} onEscolher={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Vi" }));
    await waitFor(() => expect(onVi).toHaveBeenCalledWith(["a1", "a2"]));
  });

  it("cliente sem card: pergunta onde o card fica e não sai com 'Vi'", async () => {
    const onVi = vi.fn().mockResolvedValue(undefined);
    const onEscolher = vi.fn().mockResolvedValue(undefined);
    render(<AvisoEmAtencaoJanela itens={[item({}), item({ id: "s", deal_id: null, precisa_card: true, nome: "Bia" })]}
      onVi={onVi} onEscolher={onEscolher} />);
    expect(screen.getByText(/Onde fica o card da Bia\?/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Reposição Private Label" }));
    await waitFor(() => expect(onEscolher).toHaveBeenCalledWith("s", "private_label"));
    fireEvent.click(screen.getByRole("button", { name: "Vi" }));
    await waitFor(() => expect(onVi).toHaveBeenCalledWith(["a1"]));
  });

  it("só clientes sem card: 'Vi' fica desligado com a explicação", () => {
    render(<AvisoEmAtencaoJanela itens={[item({ id: "s", deal_id: null, precisa_card: true })]} onVi={vi.fn()} onEscolher={vi.fn()} />);
    expect((screen.getByRole("button", { name: "Vi" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/Escolha onde fica o card/)).toBeTruthy();
  });

  it("falha ao gravar avisa e mantém a janela", async () => {
    const onVi = vi.fn().mockRejectedValue(new Error("500"));
    render(<AvisoEmAtencaoJanela itens={[item({})]} onVi={onVi} onEscolher={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Vi" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/Não consegui salvar/));
    expect(screen.getByRole("dialog")).toBeTruthy();
  });
});
