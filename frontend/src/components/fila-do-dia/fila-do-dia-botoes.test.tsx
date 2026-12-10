/**
 * @vitest-environment jsdom
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

const acoes = vi.hoisted(() => ({
  registrarAdiamento: vi.fn(async () => {}),
  encerrarItem: vi.fn(async () => {}),
}));
vi.mock("@/components/fila-do-dia/acoes-cliente", async (original) => ({
  ...(await original<typeof import("@/components/fila-do-dia/acoes-cliente")>()),
  ...acoes,
}));

import { FilaDoDiaLista } from "@/components/fila-do-dia/fila-do-dia";
import type { FilaDoDia } from "@/lib/fila-do-dia-leitura";
import type { ItemFila } from "@/lib/fila-do-dia";

/** Fatia 2 na tela (H2): Adiar e Desistir deste lead em cada item. */
// Rafael, 09/12: "1 B" tira o "Liguei" (o CRM não liga); "2 A" troca "Encerrar" por "Desistir deste lead".

const AGORA = new Date("2026-12-07T14:00:00Z");

function item(parcial: Partial<ItemFila> & Pick<ItemFila, "lead_id" | "grupo" | "acao">): ItemFila {
  return {
    vendedor_id: "joao", nome: "Marina Souza", empresa: null, telefone: "5534999990000", segmento: "atacado",
    conversa_id: null, desde: "2026-12-07T12:00:00.000Z", ultima_do_cliente: null, repasse_motivo: null, valor: null,
    orcamento_numero: null, janela_aberta: false, janela_fecha_em: null, prazo_em: null, atrasado: false,
    acao_anterior: null, retorno_por_ligacao: false, ...parcial,
  };
}

function fila(itens: ItemFila[]): FilaDoDia {
  const contagem = { cliente_esperando: 0, retorno: 0, repasse_novo: 0, repasse_atrasado: 0, preso: 0, proposta: 0 };
  for (const i of itens) contagem[i.grupo] += 1;
  return {
    papel: "vendedor", vendedor_id: "joao", vendedores: [{ id: "joao", nome: "João Brás" }], itens, contagem,
    atrasados: 0, cortada: false, gerada_em: AGORA.toISOString(),
  };
}

const PROPOSTA = item({ lead_id: "prop", grupo: "proposta", acao: "ligar", nome: "Paula Lima", valor: 900 });
const REPASSE = item({ lead_id: "rep", grupo: "repasse_novo", acao: "abrir_conversa", nome: "Carlos Dias" });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(AGORA);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.useRealTimers();
});

const linhaDe = (nome: string) => screen.getByText(nome, { exact: false }).closest("li") as HTMLElement;

describe("botões de cada item", () => {
  it("todo item tem Adiar e Desistir deste lead; nenhum tem Liguei nem Encerrar", () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([PROPOSTA, REPASSE])} />);
    for (const nome of ["Paula Lima", "Carlos Dias"]) {
      const l = within(linhaDe(nome));
      expect(l.getByRole("button", { name: "Adiar" })).toBeTruthy();
      expect(l.getByRole("button", { name: "Desistir deste lead" })).toBeTruthy();
      expect(l.queryByRole("button", { name: "Liguei" })).toBeNull();
      expect(l.queryByRole("button", { name: "Encerrar" })).toBeNull();
    }
  });

  it("Adiar: escolhe o dia, grava, e o item sai da lista", async () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([PROPOSTA, REPASSE])} />);
    fireEvent.click(within(linhaDe("Paula Lima")).getByRole("button", { name: "Adiar" }));
    const caixa = screen.getByRole("dialog", { name: /Adiar/ });
    const salvar = within(caixa).getByRole("button", { name: "Adiar" });
    expect((salvar as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(caixa).getByLabelText("Voltar no dia"), { target: { value: "2026-12-10" } });
    fireEvent.change(within(caixa).getByLabelText(/Anotação/), { target: { value: "pediu dia 10" } });
    fireEvent.click(salvar);
    await waitFor(() => expect(screen.queryByText("Paula Lima", { exact: false })).toBeNull());
    expect(acoes.registrarAdiamento).toHaveBeenCalledWith({ item: PROPOSTA, retornarDia: "2026-12-10", nota: "pediu dia 10", porLigacao: false });
    expect(screen.getByText("Carlos Dias", { exact: false })).toBeTruthy();
  });

  it("atalhos de data: amanhã é o próximo dia, em São Paulo", () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([REPASSE])} />);
    fireEvent.click(screen.getByRole("button", { name: "Adiar" }));
    fireEvent.click(screen.getByRole("button", { name: "Amanhã" }));
    expect((screen.getByLabelText("Voltar no dia") as HTMLInputElement).value).toBe("2026-12-08");
  });

  it("Desistir deste lead: exige o motivo; 'comprou de outro' exige de quem", async () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([REPASSE])} />);
    fireEvent.click(screen.getByRole("button", { name: "Desistir deste lead" }));
    const caixa = screen.getByRole("dialog", { name: /Desistir/ });
    const confirmar = within(caixa).getByRole("button", { name: "Desistir deste lead" }) as HTMLButtonElement;
    expect(confirmar.disabled).toBe(true);
    fireEvent.change(within(caixa).getByLabelText("Motivo"), { target: { value: "comprou_outro" } });
    expect(confirmar.disabled).toBe(true);
    fireEvent.change(within(caixa).getByLabelText(/Comprou de quem/), { target: { value: "Café X" } });
    expect(confirmar.disabled).toBe(false);
    fireEvent.click(confirmar);
    await waitFor(() =>
      expect(acoes.encerrarItem).toHaveBeenCalledWith({ item: REPASSE, motivo: "comprou_outro", concorrente: "Café X", nota: "", porLigacao: false }),
    );
  });

  it("falha ao gravar: mostra o erro na caixa e o item continua na lista", async () => {
    acoes.encerrarItem.mockRejectedValueOnce(new Error("O card não foi para Perdido. Mova no quadro."));
    render(<FilaDoDiaLista agora={AGORA} fila={fila([REPASSE])} />);
    fireEvent.click(screen.getByRole("button", { name: "Desistir deste lead" }));
    const caixa = screen.getByRole("dialog");
    fireEvent.change(within(caixa).getByLabelText("Motivo"), { target: { value: "frete" } });
    fireEvent.click(within(caixa).getByRole("button", { name: "Desistir deste lead" }));
    expect(await within(caixa).findByText(/Mova no quadro/)).toBeTruthy();
    expect(within(screen.getByRole("list")).getByText("Carlos Dias", { exact: false })).toBeTruthy();
  });

  it("Cancelar fecha a caixa sem gravar nada", () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([REPASSE])} />);
    fireEvent.click(screen.getByRole("button", { name: "Adiar" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(acoes.registrarAdiamento).not.toHaveBeenCalled();
  });
});

describe("retorno marcado na tela", () => {
  it("mostra o grupo 'Retorno marcado' e o que aconteceu antes", () => {
    render(
      <FilaDoDiaLista
        agora={AGORA}
        fila={fila([item({
          lead_id: "ret", grupo: "retorno", acao: "ligar", nome: "Rita Alves", desde: "2026-12-07T13:00:00.000Z",
          acao_anterior: { tipo: "nao_atendeu", em: "2026-12-05T13:00:00.000Z" }, retorno_por_ligacao: true,
        })])}
      />,
    );
    const linha = within(linhaDe("Rita Alves"));
    expect(linha.getByText("Retorno marcado")).toBeTruthy();
    expect(linha.getByText(/não atendeu a ligação · há 2 dias/)).toBeTruthy();
  });
});
