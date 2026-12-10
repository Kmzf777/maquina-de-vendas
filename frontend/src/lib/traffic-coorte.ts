// /trafego por coorte (S15, decisões A5 e H43): leads que entraram no período e as vendas deles
// até 90 dias, com kit separado de pedido, recompra à parte, cliente antigo fora da conta e o
// segmento dentro da campanha. Contrato de GET /api/traffic/coorte (backend traffic_coorte.py).
import type { Atribuicao } from "@/lib/traffic-jornada";

export type CoorteNumeros = {
  leads: number; clientes_antigos: number; repasse: number; orcamento: number;
  compradores: number; compradores_kit: number; compradores_pedido: number; compradores_sem_tipo: number;
  receita_kit: number; receita_pedido: number; receita_sem_tipo: number;
  receita_primeira_compra: number; receita_recompra: number; receita: number; frete: number;
  vendas: number; vendas_repetidas: number; maior_pedido: number;
};

export type CoorteLinha = CoorteNumeros & {
  channel: string; campaign: string; investimento: number;
  roas: number | null; roas_sem_maior_pedido: number | null;
  segmentos: Record<string, CoorteNumeros>;
};

export type CoorteTotal = CoorteNumeros & {
  investimento: number; roas: number | null; roas_sem_maior_pedido: number | null;
};

export type CoorteCabecalho = {
  de: string | null; ate: string; janela_dias: number; idade_dias: number;
  cedo_para_julgar: boolean; gasto_desde: Record<string, string>;
};

export type CoorteParte = { rows: CoorteLinha[]; total: CoorteTotal; channel_subtotals: Record<string, CoorteTotal> };

export type CoorteResposta = {
  coorte: CoorteCabecalho; atribuicao: Atribuicao; erro?: boolean;
  por_atribuicao: Partial<Record<Atribuicao, CoorteParte>>;
};

/** A coorte abre pela última origem, como a tabela de hoje (H47, Rafael em 07/12/2026); a primeira
 *  origem (o anúncio que trouxe o lead) fica no seletor. */
export const ATRIBUICAO_PADRAO_COORTE: Atribuicao = "ultima";

export const SEGMENTOS_COORTE: { value: string; label: string }[] = [
  { value: "atacado", label: "Atacado" },
  { value: "private_label", label: "Private label" },
  { value: "consumo", label: "Consumo" },
  { value: "exportacao", label: "Exportação" },
  { value: "sem_segmento", label: "Sem segmento" },
];

export function segmentosDaLinha(linha: Pick<CoorteLinha, "segmentos">) {
  return SEGMENTOS_COORTE.filter((s) => linha.segmentos?.[s.value])
    .map((s) => ({ ...s, numeros: linha.segmentos[s.value] }));
}

const ddmm = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

export function faixaDaCoorte(c: CoorteCabecalho): string {
  const quem = c.de ? `Leads que entraram de ${ddmm(c.de)} a ${ddmm(c.ate)}` : `Leads que entraram até ${ddmm(c.ate)}`;
  return `${quem} · vendas até ${c.janela_dias} dias depois da entrada · coorte com ${c.idade_dias} dias`;
}

const NOME_CANAL: Record<string, string> = { "Google Ads": "no Google", "Meta Ads": "na Meta" };

/** Período que começa antes do primeiro gasto gravado tem retorno maior do que foi. */
export function avisoGasto(c: CoorteCabecalho): string | null {
  const partes = Object.entries(c.gasto_desde ?? {})
    .filter(([, desde]) => !c.de || c.de < desde)
    .sort(([, a], [, b]) => a.localeCompare(b))
    .map(([canal, desde]) => `${ddmm(desde)} ${NOME_CANAL[canal] ?? canal}`);
  if (partes.length === 0) return null;
  return `O gasto gravado começa em ${partes.join(" e ")}: antes disso o retorno sai maior do que foi.`;
}
