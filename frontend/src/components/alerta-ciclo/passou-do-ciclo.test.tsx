/**
 * @vitest-environment jsdom
 *
 * Grupo "Passou do ciclo" no fim da fila do dia (H63) e os botões (H64).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { PassouDoCicloLista } from "@/components/alerta-ciclo/passou-do-ciclo";
import { linhaDoCiclo } from "@/components/alerta-ciclo/texto";
import type { AlertasDeCiclo } from "@/lib/alerta-ciclo-leitura";
import type { ItemCiclo } from "@/lib/alerta-ciclo";
import { MOTIVOS_PERDIDO } from "@/lib/alerta-ciclo-acao";

afterEach(cleanup);

function item(p: Partial<ItemCiclo> = {}): ItemCiclo {
  return {
    lead_id: "lead-1", grupo: "recorrente", estado: "aberto", nome: "Carlos", empresa: "Empório Serra",
    telefone: "5534988887777", segmento: "atacado", card_id: "deal-1", so_telefone: false, n_pedidos: 5,
    ultimo_pedido: "2026-10-10", ciclo_dias: 40, ciclo_proprio: true, dias_sem_pedido: 58, dias_de_atraso: 18,
    avisa_em: "2026-11-28", volta_em: null, valor_12m: 9029.4, ...p,
  };
}

function dados(abertos: ItemCiclo[], extra: Partial<AlertasDeCiclo> = {}): AlertasDeCiclo {
  return {
    papel: "vendedor", abertos, total: abertos.length,
    contagem: { aberto: abertos.length, contatado: 0, adiado: 0, perdido: 0, no_ciclo: 0, parado: 0 },
    cortada: false, gerada_em: "2026-12-08T15:00:00.000Z", ...extra,
  };
}

describe("linhaDoCiclo", () => {
  it("ciclo, dias sem pedido, quanto passou, valor em 12 meses e último pedido", () => {
    expect(linhaDoCiclo(item())).toBe(
      "ciclo de 40 dias · 58 dias sem pedido (18 além) · R$ 9.029 em 12 meses · último pedido 10/10/2026",
    );
  });
  it("sem ciclo próprio, diz que é o do segmento", () => {
    expect(linhaDoCiclo(item({ ciclo_proprio: false, ciclo_dias: 36 }))).toContain("ciclo de 36 dias (do segmento)");
  });
});

describe("PassouDoCicloLista", () => {
  it("mostra o título com a contagem, o grupo do cliente e abre a conversa", () => {
    render(<PassouDoCicloLista dados={dados([item(), item({ lead_id: "lead-2", grupo: "praca_da_moca", nome: "Ana" })])} onAcao={vi.fn()} />);
    expect(screen.getByRole("heading", { name: /Passou do ciclo/ }).textContent).toContain("2");
    expect(screen.getByText("Praça da Moça")).toBeTruthy();
    const links = screen.getAllByRole("link", { name: "Abrir conversa" });
    expect(links[0].getAttribute("href")).toBe("/conversas?lead_id=lead-1");
  });

  it("vazio: diz que ninguém passou do ciclo", () => {
    render(<PassouDoCicloLista dados={dados([])} onAcao={vi.fn()} />);
    expect(screen.getByText(/Nenhum cliente passou do ciclo/)).toBeTruthy();
  });

  it("cliente que pediu para parar no WhatsApp: só telefone, sem abrir conversa", () => {
    render(<PassouDoCicloLista dados={dados([item({ so_telefone: true })])} onAcao={vi.fn()} />);
    expect(screen.getByText("Só telefone")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Abrir conversa" })).toBeNull();
    expect(screen.getByRole("link", { name: /Ligar para Carlos/ }).getAttribute("href")).toBe("tel:+5534988887777");
  });

  it("'Falei com ele' manda a ação de contato", async () => {
    const onAcao = vi.fn().mockResolvedValue(undefined);
    render(<PassouDoCicloLista dados={dados([item()])} onAcao={onAcao} />);
    fireEvent.click(screen.getByRole("button", { name: "Falei com ele" }));
    await waitFor(() => expect(onAcao).toHaveBeenCalledWith({ lead_id: "lead-1", acao: "contato" }));
  });

  it("'Adiar até…' pede a data e só confirma com ela", async () => {
    const onAcao = vi.fn().mockResolvedValue(undefined);
    render(<PassouDoCicloLista dados={dados([item()])} onAcao={onAcao} />);
    fireEvent.click(screen.getByRole("button", { name: "Adiar até…" }));
    const confirmar = screen.getByRole("button", { name: "Confirmar adiamento" }) as HTMLButtonElement;
    expect(confirmar.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Adiar até"), { target: { value: "2026-12-20" } });
    fireEvent.click(confirmar);
    await waitFor(() => expect(onAcao).toHaveBeenCalledWith({ lead_id: "lead-1", acao: "adiar", ate: "2026-12-20" }));
  });

  it("'Perdido' pede o motivo; 'Outro' pede o texto", async () => {
    const onAcao = vi.fn().mockResolvedValue(undefined);
    render(<PassouDoCicloLista dados={dados([item()])} onAcao={onAcao} />);
    fireEvent.click(screen.getByRole("button", { name: "Perdido" }));
    const confirmar = screen.getByRole("button", { name: "Confirmar perdido" }) as HTMLButtonElement;
    expect(confirmar.disabled).toBe(true);
    const select = screen.getByLabelText("Motivo");
    expect(within(select).getAllByRole("option").length).toBe(MOTIVOS_PERDIDO.length + 1);
    fireEvent.change(select, { target: { value: "outro" } });
    expect(confirmar.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Qual motivo"), { target: { value: "mudou de ramo" } });
    fireEvent.click(confirmar);
    await waitFor(() => expect(onAcao).toHaveBeenCalledWith({
      lead_id: "lead-1", acao: "perdido", motivo: "outro", detalhe: "mudou de ramo",
    }));
  });

  it("se a gravação falha, avisa e deixa o cliente na lista", async () => {
    const onAcao = vi.fn().mockRejectedValue(new Error("500"));
    render(<PassouDoCicloLista dados={dados([item()])} onAcao={onAcao} />);
    fireEvent.click(screen.getByRole("button", { name: "Falei com ele" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/Não consegui salvar/));
    expect(screen.getByText("Carlos")).toBeTruthy();
  });

  it("admin vê o acompanhamento: contatados, adiados, perdidos e parados", () => {
    render(<PassouDoCicloLista
      dados={dados([item()], { papel: "admin", contagem: { aberto: 1, contatado: 2, adiado: 3, perdido: 4, no_ciclo: 90, parado: 57 } })}
      onAcao={vi.fn()} />);
    const resumo = screen.getByTestId("alerta-ciclo-resumo").textContent ?? "";
    expect(resumo).toContain("Contatados 2");
    expect(resumo).toContain("Adiados 3");
    expect(resumo).toContain("Perdidos 4");
    expect(resumo).toContain("Parados 57");
  });

  it("vendedor não vê o acompanhamento", () => {
    render(<PassouDoCicloLista dados={dados([item()])} onAcao={vi.fn()} />);
    expect(screen.queryByTestId("alerta-ciclo-resumo")).toBeNull();
  });
});
