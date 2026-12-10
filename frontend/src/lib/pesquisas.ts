/**
 * Painel das pesquisas (S17, 07/12/2026): pesquisa de perda, NPS e kit.
 *
 * Contas PURAS sobre as linhas de `pesquisa_respostas` (migração 20261207_s17_pesquisas).
 * A leitura no servidor é `lib/pesquisas-leitura.ts`; a tela, `components/pesquisas`.
 * Cliente aparece só pelo primeiro nome e pelos 8 primeiros caracteres do id.
 */
import { lostReasonLabel } from "@/lib/lost-reason";

export type TipoPesquisa = "perda" | "nps" | "nps_kit";
export type StatusPesquisa = "enviada" | "respondida" | "sem_resposta" | "saiu";

export interface LinhaPesquisa {
  id: string;
  lead_id: string;
  tipo: TipoPesquisa;
  status: StatusPesquisa;
  enviada_em: string;
  respondida_em: string | null;
  escolha: string | null;
  motivo_code: string | null;
  concorrente: string | null;
  nota: number | null;
  faixa: string | null;
  comentario: string | null;
  quer_voltar: boolean;
  /** Data do novo contato pedido na perda; sai sozinho pelo `joao_recontato` (H62). */
  chamar_em: string | null;
  /** NPS: atacado ou private_label (são dois NPS, H59). Perda e kit: null. */
  segmento: string | null;
  /** Nome do lead (vem de `leads.name`); a tela mostra só o primeiro. */
  nome: string | null;
}

/** Abaixo disto a distribuição é indício, não medida. */
export const POUCAS_RESPOSTAS = 30;
/** Sinal de parar a pesquisa de perda (F10): "Parar mensagens" acima de 2% dos enviados. */
export const LIMITE_SAIDA = 0.02;

export interface ItemLista {
  lead_id: string;
  lead_curto: string;
  nome: string;
  /** AAAA-MM-DD. */
  data: string;
  detalhe: string;
}

export interface ResumoPerda {
  enviadas: number;
  respondidas: number;
  sairam: number;
  sem_resposta: number;
  abertas: number;
  /** (respondidas + saíram) ÷ enviadas; null sem envio. */
  taxa_resposta: number | null;
  taxa_saida: number | null;
  saida_alta: boolean;
  poucas: boolean;
  motivos: Array<{ code: string; label: string; n: number }>;
  concorrentes: Array<{ nome: string; n: number }>;
  querem_comprar: ItemLista[];
  /** Recontato automático (`joao_recontato`), o mais próximo primeiro. */
  chamar_em: ItemLista[];
}

export interface ResumoNps {
  enviadas: number;
  respondidas: number;
  nps: number | null;
  media: number | null;
  promotores: number;
  neutros: number;
  detratores: number;
  poucas: boolean;
  notas_baixas: ItemLista[];
}

export interface ResumoKit {
  serviu: number;
  mais_ou_menos: number;
  nao_serviu: number;
  total: number;
}

export function primeiroNome(nome: string | null | undefined): string {
  const p = (nome ?? "").trim().split(/\s+/)[0];
  return p || "—";
}

/** NPS = % de promotores (9–10) − % de detratores (0–6), arredondado; sem nota, null. */
export function calcularNps(notas: number[]): number | null {
  if (notas.length === 0) return null;
  const promotores = notas.filter((n) => n >= 9).length;
  const detratores = notas.filter((n) => n <= 6).length;
  return Math.round((100 * (promotores - detratores)) / notas.length);
}

function dia(iso: string | null | undefined): string {
  return (iso ?? "").slice(0, 10);
}

function item(l: LinhaPesquisa, data: string, detalhe: string): ItemLista {
  return { lead_id: l.lead_id, lead_curto: l.lead_id.slice(0, 8), nome: primeiroNome(l.nome), data, detalhe };
}

function rotuloMotivo(code: string | null): string {
  return lostReasonLabel(code) ?? "Sem motivo";
}

function contar<T extends string>(valores: T[]): Array<{ chave: T; n: number }> {
  const mapa = new Map<T, number>();
  for (const v of valores) mapa.set(v, (mapa.get(v) ?? 0) + 1);
  return [...mapa.entries()]
    .map(([chave, n]) => ({ chave, n }))
    .sort((a, b) => b.n - a.n); // empate: a ordem em que apareceu (sort é estável)
}

export function resumirPerda(todas: LinhaPesquisa[]): ResumoPerda {
  const linhas = todas.filter((l) => l.tipo === "perda");
  const enviadas = linhas.length;
  const respondidas = linhas.filter((l) => l.status === "respondida").length;
  const sairam = linhas.filter((l) => l.status === "saiu").length;
  const taxa = (n: number) => (enviadas ? n / enviadas : null);
  const taxaSaida = taxa(sairam);
  const comMotivo = linhas.filter((l) => l.motivo_code);
  return {
    enviadas,
    respondidas,
    sairam,
    sem_resposta: linhas.filter((l) => l.status === "sem_resposta").length,
    abertas: linhas.filter((l) => l.status === "enviada").length,
    taxa_resposta: taxa(respondidas + sairam),
    taxa_saida: taxaSaida,
    saida_alta: taxaSaida !== null && taxaSaida > LIMITE_SAIDA,
    poucas: respondidas < POUCAS_RESPOSTAS,
    motivos: contar(comMotivo.map((l) => l.motivo_code as string)).map(({ chave, n }) => ({
      code: chave, label: rotuloMotivo(chave), n,
    })),
    concorrentes: contar(
      linhas.map((l) => (l.concorrente ?? "").trim()).filter((c) => c.length > 0),
    ).map(({ chave, n }) => ({ nome: chave, n })),
    querem_comprar: linhas
      .filter((l) => l.quer_voltar)
      .sort((a, b) => dia(b.respondida_em).localeCompare(dia(a.respondida_em)))
      .map((l) => item(l, dia(l.respondida_em),
        l.motivo_code === "sem_resposta" ? "Não teve resposta nossa" : "Ainda quer comprar")),
    chamar_em: linhas
      .filter((l) => l.chamar_em)
      .sort((a, b) => (a.chamar_em as string).localeCompare(b.chamar_em as string))
      .map((l) => item(l, l.chamar_em as string, rotuloMotivo(l.motivo_code))),
  };
}

export function resumirNps(todas: LinhaPesquisa[]): ResumoNps {
  const linhas = todas.filter((l) => l.tipo === "nps");
  const comNota = linhas.filter((l) => typeof l.nota === "number");
  const notas = comNota.map((l) => l.nota as number);
  return {
    enviadas: linhas.length,
    respondidas: comNota.length,
    nps: calcularNps(notas),
    media: notas.length ? notas.reduce((s, n) => s + n, 0) / notas.length : null,
    promotores: notas.filter((n) => n >= 9).length,
    neutros: notas.filter((n) => n === 7 || n === 8).length,
    detratores: notas.filter((n) => n <= 6).length,
    poucas: comNota.length < POUCAS_RESPOSTAS,
    notas_baixas: comNota
      .filter((l) => (l.nota as number) <= 6)
      .sort((a, b) => (b.respondida_em ?? "").localeCompare(a.respondida_em ?? ""))
      .map((l) => item(l, dia(l.respondida_em),
        l.comentario ? `nota ${l.nota} — ${l.comentario}` : `nota ${l.nota}`)),
  };
}

/** Os dois NPS (H59): atacado e private label, cada um com a sua conta. Sem segmento não entra. */
export const SEGMENTOS_NPS = ["atacado", "private_label"] as const;
export type SegmentoNps = (typeof SEGMENTOS_NPS)[number];
export type NpsPorSegmento = Record<SegmentoNps, ResumoNps>;

export function resumirNpsPorSegmento(todas: LinhaPesquisa[]): NpsPorSegmento {
  return {
    atacado: resumirNps(todas.filter((l) => l.segmento === "atacado")),
    private_label: resumirNps(todas.filter((l) => l.segmento === "private_label")),
  };
}

export function resumirKit(todas: LinhaPesquisa[]): ResumoKit {
  const linhas = todas.filter((l) => l.tipo === "nps_kit");
  const n = (faixa: string) => linhas.filter((l) => l.faixa === faixa).length;
  return { serviu: n("serviu"), mais_ou_menos: n("mais_ou_menos"), nao_serviu: n("nao_serviu"), total: linhas.length };
}
