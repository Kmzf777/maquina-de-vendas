/**
 * @vitest-environment jsdom
 *
 * Encaixe na fila do dia (H63): o grupo "Passou do ciclo" vem no FIM da fila, depois das
 * propostas, e aparece mesmo quando a leitura da fila falha (são leituras separadas).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";

const fila = { valor: null as unknown };
vi.mock("@/components/fila-do-dia/use-fila-do-dia", () => ({
  useFilaDoDia: () => ({ fila: fila.valor, carregando: false, erro: false, recarregar: () => {} }),
}));
vi.mock("@/components/alerta-ciclo/passou-do-ciclo", () => ({
  PassouDoCiclo: () => <section data-testid="grupo-ciclo">Passou do ciclo</section>,
}));

import { FilaDoDia } from "@/components/fila-do-dia/fila-do-dia";

afterEach(() => { cleanup(); fila.valor = null; });

describe("FilaDoDia + Passou do ciclo", () => {
  it("o grupo vem depois da lista da fila", () => {
    fila.valor = {
      papel: "vendedor", vendedor_id: "joao", vendedores: [], itens: [],
      contagem: { cliente_esperando: 0, repasse_novo: 0, repasse_atrasado: 0, preso: 0, proposta: 0 },
      atrasados: 0, cortada: false, gerada_em: "2026-12-08T15:00:00.000Z",
    };
    render(<FilaDoDia />);
    const titulo = screen.getByRole("heading", { name: /Fila do dia/ });
    const grupo = screen.getByTestId("grupo-ciclo");
    expect(titulo.compareDocumentPosition(grupo) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
  it("aparece mesmo se a fila não carregou", () => {
    render(<FilaDoDia />);
    expect(screen.getByTestId("grupo-ciclo")).toBeTruthy();
  });
});
