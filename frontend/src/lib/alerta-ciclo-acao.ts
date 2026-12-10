/**
 * Botões do alerta de ciclo (H64): "Falei com ele", "Adiar até…" e "Perdido" com motivo.
 *
 * Cada clique vira UMA linha em `lead_events` (`event_type = 'alerta_ciclo'`, `new_value` =
 * contato | adiar | perdido), que a função `alerta_de_ciclo_fatos` lê. Sem tabela nova. Nenhuma
 * mensagem sai para o cliente. Quem pode: o mesmo de quem lê (admin ou vendedor que atende no CRM).
 */
import type { SupabaseClient } from "@supabase/supabase-js";
import { hojeEmSaoPaulo, diasEntreDatas } from "@/lib/alerta-ciclo";
import { SemPermissaoAlertaCiclo, podeUsarAlertaCiclo } from "@/lib/alerta-ciclo-leitura";

export type AcaoCiclo = "contato" | "adiar" | "perdido";

/** Motivos do "Perdido". Alimentam a pesquisa de perda (H50). "outro" pede o texto. */
export const MOTIVOS_PERDIDO = [
  { codigo: "parou_de_vender_cafe", rotulo: "Parou de vender café" },
  { codigo: "comprou_de_outro", rotulo: "Compra de outro fornecedor" },
  { codigo: "preco", rotulo: "Achou caro" },
  { codigo: "qualidade_ou_entrega", rotulo: "Problema de qualidade ou entrega" },
  { codigo: "fechou", rotulo: "Fechou ou vendeu o negócio" },
  { codigo: "outro", rotulo: "Outro" },
] as const;

export const ADIAR_MAXIMO_DIAS = 180;
const DETALHE_MAXIMO = 300;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DATA = /^\d{4}-\d{2}-\d{2}$/;

export interface PedidoDeAcao {
  lead_id: string;
  acao: AcaoCiclo;
  ate?: string;
  motivo?: string;
  detalhe?: string;
}

export class AcaoInvalida extends Error {
  constructor(motivo: string) {
    super(motivo);
    this.name = "AcaoInvalida";
  }
}

/** Confere o corpo que veio da tela. Devolve só os campos que valem para a ação. */
export function validarAcao(corpo: unknown, agora: Date): PedidoDeAcao {
  if (!corpo || typeof corpo !== "object") throw new AcaoInvalida("corpo vazio");
  const c = corpo as Record<string, unknown>;
  const leadId = typeof c.lead_id === "string" ? c.lead_id : "";
  if (!UUID.test(leadId)) throw new AcaoInvalida("lead inválido");

  switch (c.acao) {
    case "contato":
      return { lead_id: leadId, acao: "contato" };
    case "adiar": {
      const ate = typeof c.ate === "string" ? c.ate : "";
      if (!DATA.test(ate) || Number.isNaN(Date.parse(`${ate}T12:00:00Z`))) throw new AcaoInvalida("data inválida");
      const dias = diasEntreDatas(hojeEmSaoPaulo(agora), ate);
      if (dias < 1) throw new AcaoInvalida("a data tem de ser depois de hoje");
      if (dias > ADIAR_MAXIMO_DIAS) throw new AcaoInvalida(`no máximo ${ADIAR_MAXIMO_DIAS} dias`);
      return { lead_id: leadId, acao: "adiar", ate };
    }
    case "perdido": {
      const motivo = typeof c.motivo === "string" ? c.motivo : "";
      if (!MOTIVOS_PERDIDO.some((m) => m.codigo === motivo)) throw new AcaoInvalida("motivo inválido");
      if (motivo !== "outro") return { lead_id: leadId, acao: "perdido", motivo };
      const detalhe = typeof c.detalhe === "string" ? c.detalhe.trim().slice(0, DETALHE_MAXIMO) : "";
      if (!detalhe) throw new AcaoInvalida("escreva o motivo");
      return { lead_id: leadId, acao: "perdido", motivo, detalhe };
    }
    default:
      throw new AcaoInvalida("ação desconhecida");
  }
}

/** A linha de `lead_events` que registra a ação. */
export function eventoDaAcao(p: PedidoDeAcao, { userId, agora }: { userId: string; agora: Date }) {
  const metadata: Record<string, string> = {};
  if (p.ate) metadata.ate = p.ate;
  if (p.motivo) metadata.motivo = p.motivo;
  if (p.detalhe) metadata.detalhe = p.detalhe;
  metadata.por = userId;
  return {
    lead_id: p.lead_id,
    event_type: "alerta_ciclo",
    new_value: p.acao,
    metadata,
    occurred_at: agora.toISOString(),
    source: "crm_alerta_ciclo",
  };
}

export async function registrarAcaoDoAlerta(
  sb: SupabaseClient,
  { userId, admin, corpo, agora }: { userId: string; admin: boolean; corpo: unknown; agora: Date },
): Promise<void> {
  if (!(await podeUsarAlertaCiclo(sb, { userId, admin }))) throw new SemPermissaoAlertaCiclo();
  const pedido = validarAcao(corpo, agora);
  const { error } = await sb.from("lead_events").insert(eventoDaAcao(pedido, { userId, agora }));
  if (error) throw new Error(error.message);
}
