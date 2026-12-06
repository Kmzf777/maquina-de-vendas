/**
 * Kits de degustação em destaque e no topo do seletor de produtos.
 *
 * Call de 01/10: o kit é venda direta, a mais comum da conversa, e se perdia no meio do
 * catálogo por ordem alfabética. Decisão E4 do Rafael (05/12/2026): "os produtos kit dos 2
 * blings devem ter um destaque e aparecer como primeiro produto listado".
 *
 * QUEM É KIT: só o produto com um destes ids do Bling (decisão KIT, 04/12/2026; o "personalizado"
 * entrou em 06/12/2026). O nome não decide: "Kit Degustação" antigo e "KIT DEGUSTAÇÃO" de R$ 1
 * ficam na ordem normal, sem destaque. A mesma lista vive em `backend/app/follow_up/kit.py`, e o teste
 * `backend/tests/test_cs_p6_kit.py` confere que as duas são iguais.
 */
export const IDS_KIT_DEGUSTACAO: ReadonlySet<number> = new Set<number>([
  16637692216, // KIT DEGUSTAÇÃO 1° (conta default)
  16658150270, // KIT DEGUSTAÇÃO 2 (conta default)
  16697411791, // Kit Degustação 1 (conta secundaria)
  16701798396, // Kit Degustação 2 (conta secundaria)
  16719862354, // Kit degustação personalizado (conta secundaria), desde 06/12/2026
]);

/**
 * Termo da busca que traz os kits à parte. É só o jeito de PEDIR os kits ao catálogo (todos os
 * nomes contêm "kit degust"); quem decide se o produto é kit é o id, logo abaixo.
 */
export const TERMO_KIT = "kit degust";

export function ehKitDegustacao(produto: { id: number } | null | undefined): boolean {
  return !!produto && IDS_KIT_DEGUSTACAO.has(Number(produto.id));
}

/** Kits primeiro, o resto depois — ordem relativa preservada nos dois grupos. */
export function kitsPrimeiro<T extends { id: number }>(lista: T[]): T[] {
  const kits = lista.filter(ehKitDegustacao);
  if (kits.length === 0) return lista;
  return [...kits, ...lista.filter((p) => !ehKitDegustacao(p))];
}

/** Kits buscados à parte + página do catálogo, sem repetir produto. */
export function comKitsNoTopo<T extends { id: number }>(kits: T[], pagina: T[]): T[] {
  const vistos = new Set<number>();
  const out: T[] = [];
  for (const p of [...kits.filter(ehKitDegustacao), ...kitsPrimeiro(pagina)]) {
    if (vistos.has(p.id)) continue;
    vistos.add(p.id);
    out.push(p);
  }
  return out;
}
