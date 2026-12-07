/**
 * Produto sem nome não entra na lista da venda (S13, H11 de 07/12/2026).
 *
 * O espelho `bling_products` tem produtos ativos com `nome` vazio (3 na conta padrão em
 * 07/12/2026). A lista vem em ordem de nome, então eles apareciam no topo, só com
 * "sem SKU · preço · saldo". Sem nome o vendedor não tem como saber o que está vendendo.
 */
export function comNome<T extends { nome?: string | null }>(lista: T[]): T[] {
  return lista.filter((p) => (p.nome ?? "").trim() !== "");
}
