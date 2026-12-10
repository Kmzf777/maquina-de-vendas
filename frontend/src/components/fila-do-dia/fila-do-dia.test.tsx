/**
 * @vitest-environment jsdom
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import { FilaDoDiaLista } from "@/components/fila-do-dia/fila-do-dia";
import { linhaDoMotivo, telefoneLegivel, telefoneParaDiscar } from "@/components/fila-do-dia/texto";
import type { FilaDoDia } from "@/lib/fila-do-dia-leitura";
import type { ItemFila } from "@/lib/fila-do-dia";
import { rotuloMotivo } from "@/lib/repasse-popup";

afterEach(cleanup);

const AGORA = new Date("2026-12-07T14:00:00Z");

function item(parcial: Partial<ItemFila> & Pick<ItemFila, "lead_id" | "grupo" | "acao">): ItemFila {
  return {
    vendedor_id: "joao", nome: "Marina Souza", empresa: "Empório Bom Café", telefone: "5534999990000",
    segmento: "atacado", conversa_id: null, desde: "2026-12-07T12:00:00.000Z", ultima_do_cliente: null,
    repasse_motivo: null, valor: null, orcamento_numero: null, janela_aberta: false, janela_fecha_em: null,
    prazo_em: null, atrasado: false, acao_anterior: null, retorno_por_ligacao: false, ...parcial,
  };
}

function fila(itens: ItemFila[], extra: Partial<FilaDoDia> = {}): FilaDoDia {
  const contagem = { cliente_esperando: 0, retorno: 0, repasse_novo: 0, repasse_atrasado: 0, preso: 0, proposta: 0 };
  for (const i of itens) contagem[i.grupo] += 1;
  return {
    papel: "vendedor", vendedor_id: "joao", vendedores: [{ id: "joao", nome: "João Brás" }], itens, contagem,
    atrasados: itens.filter((i) => i.atrasado).length, cortada: false, gerada_em: AGORA.toISOString(), ...extra,
  };
}

describe("texto dos itens", () => {
  it("cliente esperando: a fala dele e quando a janela fecha", () => {
    const texto = linhaDoMotivo(
      item({
        lead_id: "a", grupo: "cliente_esperando", acao: "responder", ultima_do_cliente: "consegue 20 kg?",
        janela_aberta: true, janela_fecha_em: "2026-12-07T16:00:00.000Z",
      }),
      AGORA,
    );
    expect(texto).toContain("consegue 20 kg?");
    expect(texto).toContain("janela fecha em 2 h");
  });

  it("repasse: o motivo em palavras e há quanto tempo", () => {
    const texto = linhaDoMotivo(
      item({ lead_id: "a", grupo: "repasse_novo", acao: "abrir_conversa", repasse_motivo: "pediu_vendedor" }),
      AGORA,
    );
    // O rótulo do motivo é o mesmo do aviso de repasse (lib/repasse-popup), para as duas telas falarem igual.
    expect(texto).toBe(`${rotuloMotivo("pediu_vendedor", false)} · há 2 h`);
  });

  it("proposta: valor, número do orçamento e idade", () => {
    const texto = linhaDoMotivo(
      item({
        lead_id: "a", grupo: "proposta", acao: "ligar", valor: 5630, orcamento_numero: 412,
        desde: "2026-11-28T14:00:00.000Z",
      }),
      AGORA,
    );
    expect(texto).toBe("orçamento nº 412 de R$ 5.630 · há 9 dias");
  });

  it("telefone: legível para ler e só dígitos, com +, para discar", () => {
    expect(telefoneLegivel("5534999990000")).toBe("(34) 99999-0000");
    expect(telefoneParaDiscar("5534999990000")).toBe("tel:+5534999990000");
    expect(telefoneParaDiscar("(34) 99999-0000")).toBe("tel:+5534999990000");
    expect(telefoneParaDiscar(null)).toBeNull();
  });
});

describe("FilaDoDiaLista", () => {
  it("mostra os itens na ordem recebida, numerados, com o grupo e a ação de cada um", () => {
    render(
      <FilaDoDiaLista
        agora={AGORA}
        fila={fila([
          item({ lead_id: "l1", grupo: "cliente_esperando", acao: "responder", ultima_do_cliente: "oi" }),
          item({ lead_id: "l2", grupo: "proposta", acao: "ligar", nome: "Paula Lima", valor: 900 }),
        ])}
      />,
    );
    const linhas = screen.getAllByRole("listitem");
    expect(linhas).toHaveLength(2);
    expect(within(linhas[0]).getByText("Cliente esperando")).toBeTruthy();
    expect(within(linhas[0]).getByRole("link", { name: /Responder/ }).getAttribute("href")).toBe("/conversas?lead_id=l1");
    expect(within(linhas[1]).getByText("Proposta aberta")).toBeTruthy();
    // Pergunta 6, "2 A" (Rafael, 09/12): o link mostra "Telefone: (34) …" em vez de "Ligar" (o CRM não liga;
    // no celular o link continua abrindo o discador).
    const telefone = within(linhas[1]).getByRole("link", { name: /Telefone/ });
    expect(telefone.getAttribute("href")).toBe("tel:+5534999990000");
    expect(telefone.textContent).toBe("Telefone: (34) 99999-0000");
    expect(within(linhas[1]).queryByText(/Ligar/)).toBeNull();
    expect(within(linhas[1]).getByRole("link", { name: /Abrir conversa/ }).getAttribute("href")).toBe("/conversas?lead_id=l2");
  });

  it("item atrasado leva a marca 'atrasado'; no prazo, não", () => {
    render(
      <FilaDoDiaLista
        agora={AGORA}
        fila={fila([
          item({ lead_id: "l1", grupo: "repasse_novo", acao: "abrir_conversa", atrasado: true, prazo_em: "2026-12-07T12:15:00.000Z" }),
          item({ lead_id: "l2", grupo: "repasse_novo", acao: "abrir_conversa", atrasado: false, prazo_em: "2026-12-07T14:10:00.000Z" }),
        ])}
      />,
    );
    const linhas = screen.getAllByRole("listitem");
    expect(within(linhas[0]).getByText("atrasado")).toBeTruthy();
    expect(within(linhas[1]).queryByText("atrasado")).toBeNull();
  });

  it("fila vazia diz que está em dia, em vez de tela em branco", () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([])} />);
    expect(screen.getByText(/Fila em dia/)).toBeTruthy();
  });

  it("vendedor não vê seletor de vendedor; admin vê, com 'Todos'", () => {
    const { unmount } = render(<FilaDoDiaLista agora={AGORA} fila={fila([])} />);
    expect(screen.queryByLabelText("Ver a fila de")).toBeNull();
    unmount();
    const aoTrocar = vi.fn();
    render(<FilaDoDiaLista agora={AGORA} fila={fila([], { papel: "admin", vendedor_id: null })} onTrocarVendedor={aoTrocar} />);
    const seletor = screen.getByLabelText("Ver a fila de") as HTMLSelectElement;
    expect([...seletor.options].map((o) => o.textContent)).toEqual(["Todos", "João Brás"]);
  });

  it("avisa quando a resposta bateu no teto, em vez de esconder itens calado", () => {
    render(<FilaDoDiaLista agora={AGORA} fila={fila([], { cortada: true })} />);
    expect(screen.getByText(/pode haver itens fora/)).toBeTruthy();
  });
});
