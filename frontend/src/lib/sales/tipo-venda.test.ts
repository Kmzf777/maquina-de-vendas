/**
 * S3a (05/12/2026): tipo da venda, kit ou pedido. Decisões K4 e K5 do Rafael: a venda manual
 * exige o produto do catálogo (o id vem junto e o kit é reconhecido) e o vendedor pode corrigir.
 */
import { describe, expect, it } from "vitest";
import { resolverTipoDaVendaManual, rotuloTipoVenda, tipoDoProduto, tipoValido } from "./tipo-venda";

describe("tipoDoProduto", () => {
  // E49 (06/12/2026): o "Kit degustação personalizado" (16719862354) também é kit. São cinco.
  it.each([16637692216, 16658150270, 16697411791, 16701798396, 16719862354])("%d é kit", (id) => {
    expect(tipoDoProduto(id)).toBe("kit");
  });
  it("qualquer outro id é pedido", () => {
    expect(tipoDoProduto(111)).toBe("pedido");
    expect(tipoDoProduto(16536419853)).toBe("pedido"); // kit antigo, fora da lista
  });
  it("sem produto não há tipo", () => {
    expect(tipoDoProduto(null)).toBeNull();
    expect(tipoDoProduto(undefined)).toBeNull();
  });
});

describe("resolverTipoDaVendaManual", () => {
  it("sem produto do catálogo a venda é recusada", () => {
    const r = resolverTipoDaVendaManual({ bling_product_id: null, tipo: "pedido" });
    expect(r).toEqual({ ok: false, error: "Escolha o produto no catálogo." });
  });
  it("id que não é número é recusado", () => {
    expect(resolverTipoDaVendaManual({ bling_product_id: "abc" }).ok).toBe(false);
  });
  it("tipo sai do produto quando o vendedor não mexeu", () => {
    expect(resolverTipoDaVendaManual({ bling_product_id: 16637692216 })).toEqual({
      ok: true, bling_product_id: 16637692216, tipo: "kit", tipo_fonte: "itens",
    });
    expect(resolverTipoDaVendaManual({ bling_product_id: "111", tipo: "pedido" })).toEqual({
      ok: true, bling_product_id: 111, tipo: "pedido", tipo_fonte: "itens",
    });
  });
  it("tipo diferente do produto é correção do vendedor", () => {
    expect(resolverTipoDaVendaManual({ bling_product_id: 111, tipo: "kit" })).toEqual({
      ok: true, bling_product_id: 111, tipo: "kit", tipo_fonte: "vendedor",
    });
  });
  it("tipo desconhecido é recusado", () => {
    expect(resolverTipoDaVendaManual({ bling_product_id: 111, tipo: "brinde" })).toEqual({
      ok: false, error: "Tipo da venda inválido: use kit ou pedido.",
    });
  });
});

describe("rótulos", () => {
  it("tipoValido", () => {
    expect(tipoValido("kit")).toBe(true);
    expect(tipoValido("pedido")).toBe(true);
    expect(tipoValido("")).toBe(false);
    expect(tipoValido(null)).toBe(false);
  });
  it("rotuloTipoVenda", () => {
    expect(rotuloTipoVenda("kit")).toBe("Kit degustação");
    expect(rotuloTipoVenda("pedido")).toBe("Pedido");
    expect(rotuloTipoVenda(null)).toBe("Não classificada");
  });
});
