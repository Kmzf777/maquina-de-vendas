import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * H93 ("18 A", Rafael, 09/12/2026): mensagem do vendedor que a Meta NÃO entregou não conta como
 * resposta. Na função `fila_do_dia` (recriada pela fatia 2), todo lugar que procura mensagem do
 * vendedor (`sent_by = 'seller'`) precisa ignorar `delivery_status` 'failed' e 'undelivered', sem
 * descartar o nulo das mensagens antigas (antes de o status existir).
 */

const MIGRACAO = resolve(__dirname, "../../../supabase/migrations/20261208_s11_fila_acoes.sql");
const sql = readFileSync(MIGRACAO, "utf-8");
const corpo = sql.slice(sql.indexOf("create function public.fila_do_dia"), sql.indexOf("$$;"));

/** Cada trecho que procura mensagem do vendedor, até o fim da condição. */
function trechosDoVendedor(texto: string): string[] {
  const trechos: string[] = [];
  let i = texto.indexOf("sent_by = 'seller'");
  while (i >= 0) {
    trechos.push(texto.slice(i, i + 220));
    i = texto.indexOf("sent_by = 'seller'", i + 1);
  }
  return trechos;
}

describe("fila_do_dia: mensagem do vendedor que falhou não conta (18 A)", () => {
  it("há os três lugares de sempre: repasse sem resposta, retorno cumprido e última do vendedor", () => {
    expect(trechosDoVendedor(corpo)).toHaveLength(3);
  });

  it("todos ignoram 'failed' e 'undelivered' e mantêm o nulo das mensagens antigas", () => {
    for (const trecho of trechosDoVendedor(corpo)) {
      expect(trecho).toMatch(/coalesce\(m\.delivery_status, ''\) not in \('failed', 'undelivered'\)/);
    }
  });

  it("não usa a forma que descartaria o nulo", () => {
    expect(corpo).not.toMatch(/m\.delivery_status not in/);
  });
});
