import type { EnvioComErro } from "@/lib/erro-envio";

/**
 * Falhas "na hora" (H83) e o "Ok, vi", guardados no navegador.
 *
 * Quando a rota do CRM recusa o envio (/send, /send-media) ou não há rede, nada é gravado no
 * banco. Antes a tela devolvia o texto ao campo, calada; se o João já tinha trocado de conversa,
 * ele não via nada. Agora a tela registra aqui e o pop-up global mostra na hora.
 *
 * Não guarda o texto da mensagem: só conversa, primeiro nome, tipo e motivo.
 */
export const EVENTO_ERRO_ENVIO = "crm:erro-envio";
const CHAVE_LOCAIS = "crm:erro-envio:locais";
const chaveDispensados = (userId: string) => `crm:erro-envio:vistos:${userId}`;
const MAX_LOCAIS = 20;
const MAX_DISPENSADOS = 500;
/** Igual à janela do servidor (`JANELA_DIAS`, 30 dias). */
const VALIDADE_MS = 30 * 86_400_000;

export type FalhaNova = Pick<EnvioComErro, "conversation_id" | "lead_id" | "primeiro_nome" | "tipo" | "codigo"> &
  Partial<Pick<EnvioComErro, "http" | "texto_servidor" | "rede">>;

function armazem(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

function lerJson<T>(chave: string, padrao: T): T {
  const s = armazem();
  if (!s) return padrao;
  try {
    const v = JSON.parse(s.getItem(chave) ?? "null");
    return v ?? padrao;
  } catch {
    return padrao;
  }
}

function gravarJson(chave: string, valor: unknown) {
  try {
    armazem()?.setItem(chave, JSON.stringify(valor));
  } catch {
    // cota cheia ou modo privado: o pop-up perde a falha local, o envio não é afetado
  }
}

function avisar() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(EVENTO_ERRO_ENVIO));
}

export function lerFalhasLocais(): EnvioComErro[] {
  const lista = lerJson<unknown>(CHAVE_LOCAIS, []);
  if (!Array.isArray(lista)) return [];
  const limite = Date.now() - VALIDADE_MS;
  return (lista as EnvioComErro[]).filter(
    (f) => f && typeof f.id === "string" && typeof f.created_at === "string" && Date.parse(f.created_at) >= limite,
  );
}

export function registrarFalhaLocal(f: FalhaNova): void {
  const nova: EnvioComErro = {
    id: `local_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    conversation_id: f.conversation_id,
    lead_id: f.lead_id,
    primeiro_nome: f.primeiro_nome,
    tipo: f.tipo,
    codigo: f.codigo,
    titulo: null,
    status: "local",
    origem: "local",
    created_at: new Date().toISOString(),
    http: f.http ?? null,
    texto_servidor: f.texto_servidor ?? null,
    rede: f.rede ?? false,
  };
  gravarJson(CHAVE_LOCAIS, [...lerFalhasLocais(), nova].slice(-MAX_LOCAIS));
  avisar();
}

/** Envio que deu certo na conversa: as falhas na hora dela foram resolvidas. */
export function limparFalhasDaConversa(conversationId: string): void {
  const antes = lerFalhasLocais();
  const depois = antes.filter((f) => f.conversation_id !== conversationId);
  if (depois.length === antes.length) return;
  gravarJson(CHAVE_LOCAIS, depois);
  avisar();
}

export function lerDispensados(userId: string): Set<string> {
  const lista = lerJson<unknown>(chaveDispensados(userId), []);
  return new Set(Array.isArray(lista) ? (lista as string[]) : []);
}

/** "Ok, vi": guarda os ids vistos por usuário; falha local vista sai do navegador. */
export function dispensar(userId: string, ids: string[]): void {
  const todos = [...lerDispensados(userId), ...ids.filter((id) => !id.startsWith("local_"))];
  gravarJson(chaveDispensados(userId), [...new Set(todos)].slice(-MAX_DISPENSADOS));
  const locais = new Set(ids.filter((id) => id.startsWith("local_")));
  if (locais.size > 0) gravarJson(CHAVE_LOCAIS, lerFalhasLocais().filter((f) => !locais.has(f.id)));
  avisar();
}
