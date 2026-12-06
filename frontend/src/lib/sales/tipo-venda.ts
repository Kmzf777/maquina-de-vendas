/**
 * Tipo da venda: `kit` ou `pedido` (S3a, 05/12/2026; decisões K4, K5 e E2 do Rafael).
 *
 * `kit` = a venda tem um kit degustação (um dos quatro ids do Bling, `components/sales/kits.ts`),
 * mesmo com outro produto junto. `pedido` = tem produto e nenhum é kit. Sem tipo = venda antiga
 * lançada à mão, sem item: fica "Não classificada" até o vendedor marcar.
 *
 * Na venda com itens (Bling ou pedido pelo CRM) quem grava o tipo é o banco, pelo gatilho de
 * `sale_items`. Aqui fica a regra da venda MANUAL: o produto vem do catálogo, o tipo sai dele e
 * o vendedor pode corrigir. Tipo corrigido vira `tipo_fonte = vendedor`, que o gatilho respeita.
 * Puro (sem imports de servidor): usado pelo modal e pelas rotas.
 */
import { IDS_KIT_DEGUSTACAO } from "@/components/sales/kits";

export const TIPOS_VENDA = ["kit", "pedido"] as const;
export type TipoVenda = (typeof TIPOS_VENDA)[number];
export type TipoFonte = "itens" | "vendedor";

export function tipoValido(v: unknown): v is TipoVenda {
  return typeof v === "string" && (TIPOS_VENDA as readonly string[]).includes(v);
}

/** Tipo que o produto escolhido dá à venda. Sem produto, sem tipo. */
export function tipoDoProduto(id: number | null | undefined): TipoVenda | null {
  if (id == null) return null;
  return IDS_KIT_DEGUSTACAO.has(Number(id)) ? "kit" : "pedido";
}

export function rotuloTipoVenda(tipo: string | null | undefined): string {
  if (tipo === "kit") return "Kit degustação";
  if (tipo === "pedido") return "Pedido";
  return "Não classificada";
}

export type TipoResolvido =
  | { ok: true; bling_product_id: number; tipo: TipoVenda; tipo_fonte: TipoFonte }
  | { ok: false; error: string };

/** Valida o que a venda manual manda: produto do catálogo obrigatório, tipo opcional. */
export function resolverTipoDaVendaManual(body: {
  bling_product_id?: unknown;
  tipo?: unknown;
}): TipoResolvido {
  const id = Number(body.bling_product_id);
  if (body.bling_product_id == null || body.bling_product_id === "" || !Number.isInteger(id) || id <= 0) {
    return { ok: false, error: "Escolha o produto no catálogo." };
  }
  const doProduto = tipoDoProduto(id)!;
  if (body.tipo == null || body.tipo === "") {
    return { ok: true, bling_product_id: id, tipo: doProduto, tipo_fonte: "itens" };
  }
  if (!tipoValido(body.tipo)) {
    return { ok: false, error: "Tipo da venda inválido: use kit ou pedido." };
  }
  return {
    ok: true,
    bling_product_id: id,
    tipo: body.tipo,
    tipo_fonte: body.tipo === doProduto ? "itens" : "vendedor",
  };
}
