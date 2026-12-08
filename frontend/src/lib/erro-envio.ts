/**
 * Pop-up de envio com erro (H83, 08/12/2026). Pedido do João, nas palavras do Rafael: "ele
 * enviou uma mensagem, achou que tinha enviado corretamente, porem aconteceu algum erro e ela
 * nao foi enviada, e ele nao viu, cliente ficou sem resposta".
 *
 * Duas origens, um cartão só:
 * - "meta": a Meta aceitou e depois avisou que não entregou (webhook → `failed` +
 *   `metadata.delivery_error`, ou o reconciler → `undelivered`). Lida em
 *   `/api/me/envios-com-erro`.
 * - "local": a rota do CRM recusou na hora (/send, /send-media) ou não houve rede. Nada fica
 *   no banco; a tela registra no navegador (`erro-envio-local.ts`).
 *
 * Aqui só o que é puro: texto do motivo em pt-BR simples e o agrupamento do cartão.
 */

export type TipoEnvio = "texto" | "audio" | "imagem" | "documento" | "video" | "modelo";
export type Papel = "admin" | "vendedor";

export interface EnvioComErro {
  id: string;
  conversation_id: string;
  lead_id: string;
  primeiro_nome: string;
  tipo: TipoEnvio;
  codigo: number | null;
  titulo: string | null;
  status: "failed" | "undelivered" | "local";
  origem: "meta" | "local";
  created_at: string;
  /** Só "local": status HTTP da rota do CRM. */
  http?: number | null;
  /** Só "local": o `error` que a rota devolveu. */
  texto_servidor?: string | null;
  /** Só "local": o pedido nem chegou ao CRM. */
  rede?: boolean;
}

const AVISE = "Avise o Rafael.";
const META_BUSINESS = "Confira no Meta Business.";

/** Frase por código da Meta. `{conta}` vira "Avise o Rafael." (vendedor) ou "Confira no Meta Business." (admin). */
const POR_CODIGO: Record<number, string> = {
  131042: "Problema de pagamento da conta do WhatsApp. {conta}",
  131047: "Passaram 24 h da última mensagem do cliente neste número. Só vai com modelo aprovado.",
  131026: "Este número não recebe: sem WhatsApp, número errado ou o cliente bloqueou.",
  131053: "O arquivo não subiu para o WhatsApp. Grave ou anexe de novo.",
  131049: "A Meta segurou esta mensagem de marketing para o cliente. Tente mais tarde.",
  131056: "Muitas mensagens em pouco tempo. Espere uns minutos e envie de novo.",
  130429: "Muitas mensagens em pouco tempo. Espere uns minutos e envie de novo.",
  80007: "Muitas mensagens em pouco tempo. Espere uns minutos e envie de novo.",
  190: "O WhatsApp do CRM perdeu a conexão. {conta}",
  131005: "O WhatsApp do CRM perdeu a conexão. {conta}",
};

export function motivoDoErro(e: EnvioComErro, papel: Papel): string {
  if (e.codigo != null && POR_CODIGO[e.codigo]) {
    return POR_CODIGO[e.codigo].replace("{conta}", papel === "admin" ? META_BUSINESS : AVISE);
  }
  if (e.status === "undelivered") return "A Meta não confirmou a entrega. Envie de novo.";
  if (e.origem === "local") {
    if (e.rede) return "O CRM não conseguiu falar com o WhatsApp. Envie de novo.";
    const texto = (e.texto_servidor ?? "").trim();
    const legivel = texto !== "" && !texto.includes("{") && !/^Meta API error/i.test(texto) && !/^Evolution API error/i.test(texto);
    if (legivel) {
      // 4xx é recusa do próprio CRM (lead bloqueado, arquivo grande): reenviar igual não adianta.
      if (e.http != null && e.http >= 400 && e.http < 500) return texto;
      return `${texto.replace(/[.!]+$/, "")}. Envie de novo.`;
    }
    return "Não foi enviada. Envie de novo.";
  }
  if (e.titulo) return `Não foi enviada (motivo: ${e.titulo}). Envie de novo.`;
  return "Não foi enviada. Envie de novo.";
}

/** Código do erro cru que as rotas devolvem (`Meta API error: {…"code":131047…}`). */
export function codigoDoErroMeta(texto: string | null | undefined): number | null {
  if (!texto) return null;
  const m = /"code"\s*:\s*(\d+)/.exec(texto) ?? /\(#(\d+)\)/.exec(texto);
  return m ? Number(m[1]) : null;
}

export function tipoDaMensagem(messageType: string | null | undefined, metadata: Record<string, unknown> | null | undefined): TipoEnvio {
  if (metadata?.template) return "modelo";
  switch (messageType) {
    case "audio": return "audio";
    case "image": return "imagem";
    case "document": return "documento";
    case "video": return "video";
    default: return "texto";
  }
}

const ROTULOS: Record<TipoEnvio, string> = {
  texto: "Mensagem",
  audio: "Áudio",
  imagem: "Foto",
  documento: "Documento",
  video: "Vídeo",
  modelo: "Modelo",
};

export function rotuloTipo(tipo: TipoEnvio): string {
  return ROTULOS[tipo] ?? "Mensagem";
}

export const MAX_LINHAS = 5;

export interface LinhaDoCartao extends EnvioComErro {
  motivo: string;
}

export interface Cartao {
  total: number;
  titulo: string;
  /** Motivo igual em todas as linhas (2 ou mais): vai uma vez só, no topo. */
  motivoComum: string | null;
  itens: LinhaDoCartao[];
  restante: number;
}

export function montarCartao(envios: EnvioComErro[], dispensados: Set<string>, papel: Papel): Cartao {
  const vivos = envios
    .filter((e) => !dispensados.has(e.id))
    .sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0))
    .map((e) => ({ ...e, motivo: motivoDoErro(e, papel) }));
  const total = vivos.length;
  const motivos = new Set(vivos.map((v) => v.motivo));
  return {
    total,
    titulo: total === 1 ? "Mensagem não enviada" : `${total} mensagens não enviadas`,
    motivoComum: total >= 2 && motivos.size === 1 ? vivos[0].motivo : null,
    itens: vivos.slice(0, MAX_LINHAS),
    restante: Math.max(0, total - MAX_LINHAS),
  };
}
