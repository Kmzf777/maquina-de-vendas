/**
 * Regras puras do aviso de tela inteira "João, leia" (decisões H5 e H27 a H31 do Rafael,
 * 07/12/2026).
 *
 * O vendedor tem definições pendentes (segmento de um cliente, kit ou pedido, para onde vai
 * um card…). Cada uma vira uma tela cheia, com o nome do cliente e botões grandes; um toque
 * resolve e ela some para sempre. Todas de uma vez: enquanto houver pendência, o aviso cobre
 * o CRM (H31). Duas coisas passam na frente dele, sempre: um lead novo chegando e o cliente
 * que escreveu (a "licença de atendimento").
 *
 * Aqui mora só a decisão. Banco, rede e tela ficam no servidor, no hook e no componente.
 */

export type TipoPendencia =
  | "segmento"
  | "venda"
  | "ja_chamado"
  | "mesma_pessoa"
  | "motivo_perda"
  | "confirma_optout";

export type EstadoPendencia = "aberta" | "resolvida" | "nao_sei" | "caducou";

export interface Pendencia {
  id: string;
  /** Dono da pendência: `vendedores.id`, que é o id do login dele. */
  vendedor_id: string;
  tipo: TipoPendencia;
  lead_id: string;
  /** O que a resposta altera: o lead (segmento, mesma pessoa), a venda ou o card. */
  alvo_id: string;
  /** Receita do cliente desde julho: quem vale mais aparece primeiro. */
  valor_ordem: number;
  estado: EstadoPendencia;
  /** Só em `nao_sei`: quando volta para a fila. */
  volta_em: string | null;
  criado_em: string;
}

/** "Não sei" volta para o vendedor depois deste prazo (H31, resposta 13 B). */
export const NAO_SEI_DIAS = 7;
/** Tempo que o aviso fica recolhido quando o vendedor sai para atender um cliente. */
export const LICENCA_MINUTOS = 15;

/** Desempate de valor. Fusão antes de segmento: não faz sentido classificar um cadastro que vai sumir. */
const ORDEM_TIPO: Record<TipoPendencia, number> = {
  mesma_pessoa: 0,
  confirma_optout: 1,
  segmento: 2,
  venda: 3,
  ja_chamado: 4,
  motivo_perda: 5,
};

function ms(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isFinite(t) ? t : null;
}

// ── Fila ───────────────────────────────────────────────────────────────────

/**
 * O que o vendedor tem para responder agora, na ordem em que aparece.
 * Entra: `aberta`, e `nao_sei` cujo prazo venceu. Ordem: maior valor, depois tipo, depois id.
 */
export function fila(pendencias: Pendencia[], agora: Date, vendedorId?: string): Pendencia[] {
  const t = agora.getTime();
  return pendencias
    .filter((p) => (vendedorId ? p.vendedor_id === vendedorId : true))
    .filter((p) => {
      if (p.estado === "aberta") return true;
      if (p.estado !== "nao_sei") return false;
      const volta = ms(p.volta_em);
      return volta !== null && volta <= t;
    })
    .sort(
      (a, b) =>
        b.valor_ordem - a.valor_ordem ||
        ORDEM_TIPO[a.tipo] - ORDEM_TIPO[b.tipo] ||
        (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
}

export function voltaDoNaoSei(agora: Date): Date {
  return new Date(agora.getTime() + NAO_SEI_DIAS * 24 * 60 * 60 * 1000);
}

// ── Quem ganha a tela ──────────────────────────────────────────────────────

export type ModoAviso = "oculto" | "faixa" | "cheio";

export interface SituacaoDaTela {
  userId: string | null;
  admin: boolean;
  /** Tamanho da fila do usuário logado. */
  pendentes: number;
  /** Até quando vale a licença de atendimento (ISO), guardada no navegador. */
  licencaAte: string | null;
  /** O pop-up de repasse está mostrando um lead novo deste vendedor agora. */
  repasseNovoNaTela: boolean;
  agora: Date;
}

/**
 * - `cheio`: cobre o CRM inteiro;
 * - `faixa`: recolhido numa faixa no alto ("João, leia · faltam N"), o CRM fica livre;
 * - `oculto`: não existe para este usuário.
 *
 * Lead novo e licença de atendimento sempre vencem a tela cheia. Administrador nunca a vê.
 */
export function modoDoAviso(s: SituacaoDaTela): ModoAviso {
  if (!s.userId || s.admin || s.pendentes <= 0) return "oculto";
  if (s.repasseNovoNaTela) return "faixa";
  const licenca = ms(s.licencaAte);
  if (licenca !== null && licenca > s.agora.getTime()) return "faixa";
  return "cheio";
}

/** Licença pedida agora ("Atender agora" no pop-up, ou "Preciso atender um cliente"). */
export function novaLicenca(agora: Date): string {
  return new Date(agora.getTime() + LICENCA_MINUTOS * 60 * 1000).toISOString();
}

// ── Botões ─────────────────────────────────────────────────────────────────

export interface Opcao {
  valor: string;
  rotulo: string;
}

export const NAO_SEI = "nao_sei";
const OPCAO_NAO_SEI: Opcao = { valor: NAO_SEI, rotulo: "Não sei · volta em 7 dias" };

const FIXAS: Record<Exclude<TipoPendencia, "motivo_perda">, Opcao[]> = {
  segmento: [
    { valor: "atacado", rotulo: "Atacado" },
    { valor: "private_label", rotulo: "Private label" },
    { valor: "consumo", rotulo: "Consumo (pessoa física)" },
  ],
  venda: [
    { valor: "kit", rotulo: "Kit de degustação" },
    { valor: "pedido", rotulo: "Pedido normal" },
    { valor: "nao_e_venda", rotulo: "Não é venda real (repetida ou engano)" },
  ],
  ja_chamado: [
    { valor: "retomar_atacado", rotulo: "Retomar · Atacado" },
    { valor: "retomar_private_label", rotulo: "Retomar · Private label" },
    { valor: "perdido_nunca_comprou", rotulo: "Perdido · nunca comprou" },
    { valor: "perdido_outro", rotulo: "Perdido · outro motivo" },
  ],
  mesma_pessoa: [
    { valor: "sim", rotulo: "Sim, é a mesma" },
    { valor: "nao", rotulo: "Não, são duas" },
  ],
  confirma_optout: [
    { valor: "sim", rotulo: "Sim, pediu para parar" },
    { valor: "nao", rotulo: "Não, pode receber mensagem" },
  ],
};

/** Rótulo de um código de motivo quando a tela não mandou o texto ("sem_resposta" → "Sem resposta"). */
function rotuloDeCodigo(codigo: string): string {
  const texto = codigo.replace(/_/g, " ").trim();
  return texto ? texto[0].toUpperCase() + texto.slice(1) : codigo;
}

/**
 * Botões da tela, na ordem. O último é sempre "Não sei".
 * `motivos`: só para `motivo_perda`, os códigos da lista oficial (`lib/lost-reason.ts`).
 */
export function opcoesDe(tipo: TipoPendencia, motivos: readonly string[] = []): Opcao[] {
  const base =
    tipo === "motivo_perda" ? motivos.map((m) => ({ valor: m, rotulo: rotuloDeCodigo(m) })) : FIXAS[tipo];
  return [...base, OPCAO_NAO_SEI];
}

// ── O que cada toque grava ─────────────────────────────────────────────────

export type Acao =
  | { acao: "segmento"; lead_id: string; segmento: "atacado" | "private_label" | "consumo" }
  | { acao: "tipo_venda"; sale_id: string; tipo: "kit" | "pedido" }
  | { acao: "mover_card"; deal_id: string; funil: string; etapa: string }
  | { acao: "perder_card"; deal_id: string; motivo: string }
  | { acao: "motivo_perda"; deal_id: string; motivo: string };

export type Plano =
  | { ok: true; estado: "resolvida" | "nao_sei"; acoes: Acao[] }
  | { ok: false; erro: string };

export const FUNIL_ATACADO = "João - Atacado";
export const FUNIL_PRIVATE_LABEL = "João - Private Label";
const ETAPA_RETOMADA = "em_conversa";

/**
 * Traduz o toque em gravações. A resposta em si (o quê, quem, quando, valor de antes) é
 * gravada na pendência por quem executa o plano; aqui só sai o que muda FORA dela.
 * "É a mesma pessoa?", "pediu para parar?" e "não é venda real" não mudam nada fora:
 * fusão, bloqueio e cancelamento de venda seguem por acerto, com o ok do Rafael.
 */
export function planoDeGravacao(p: Pendencia, resposta: string, motivos: readonly string[] = []): Plano {
  if (p.estado !== "aberta" && p.estado !== "nao_sei") {
    return { ok: false, erro: "Esta pendência já foi respondida." };
  }
  if (!opcoesDe(p.tipo, motivos).some((o) => o.valor === resposta)) {
    return { ok: false, erro: "Resposta inválida para esta tela." };
  }
  if (resposta === NAO_SEI) return { ok: true, estado: "nao_sei", acoes: [] };

  const acoes: Acao[] = [];
  switch (p.tipo) {
    case "segmento":
      acoes.push({ acao: "segmento", lead_id: p.lead_id, segmento: resposta as "atacado" | "private_label" | "consumo" });
      break;
    case "venda":
      if (resposta !== "nao_e_venda") {
        acoes.push({ acao: "tipo_venda", sale_id: p.alvo_id, tipo: resposta as "kit" | "pedido" });
      }
      break;
    case "ja_chamado":
      if (resposta === "retomar_atacado" || resposta === "retomar_private_label") {
        const atacado = resposta === "retomar_atacado";
        acoes.push(
          { acao: "segmento", lead_id: p.lead_id, segmento: atacado ? "atacado" : "private_label" },
          {
            acao: "mover_card",
            deal_id: p.alvo_id,
            funil: atacado ? FUNIL_ATACADO : FUNIL_PRIVATE_LABEL,
            etapa: ETAPA_RETOMADA,
          },
        );
      } else {
        acoes.push({
          acao: "perder_card",
          deal_id: p.alvo_id,
          motivo: resposta === "perdido_nunca_comprou" ? "nunca_comprou" : "outro",
        });
      }
      break;
    case "motivo_perda":
      acoes.push({ acao: "motivo_perda", deal_id: p.alvo_id, motivo: resposta });
      break;
    case "mesma_pessoa":
    case "confirma_optout":
      break;
  }
  return { ok: true, estado: "resolvida", acoes };
}

// ── A pendência ainda vale? ────────────────────────────────────────────────

/** Guardado na pendência quando ela nasce. */
export interface ContextoDaCarga {
  /** Segmento do cliente no momento da carga (vazio = `null`). */
  segmento_na_carga?: string | null;
}

/** Estado do alvo lido do banco na hora de mostrar. */
export interface AlvoAgora {
  existe: boolean;
  segmento?: string | null;
  segmento_fonte?: string | null;
  tipo?: string | null;
  status?: string | null;
  etapa?: string | null;
  tem_motivo?: boolean;
  outro_existe?: boolean;
  opt_out?: boolean;
}

/**
 * Falso = alguém já resolveu por fora (acerto, tela do lead, fusão): a pendência vira
 * `caducou` e nunca aparece. É assim que um cliente corrigido por acerto sai sozinho.
 */
export function aindaVale(tipo: TipoPendencia, carga: ContextoDaCarga, alvo: AlvoAgora): boolean {
  if (!alvo.existe) return false;
  switch (tipo) {
    case "segmento":
      return alvo.segmento_fonte !== "manual" && (alvo.segmento ?? null) === (carga.segmento_na_carga ?? null);
    case "venda":
      return !alvo.tipo && alvo.status !== "cancelada";
    case "ja_chamado":
      return alvo.etapa === "chamado_reposicao";
    case "motivo_perda":
      return alvo.etapa === "fechado_perdido" && !alvo.tem_motivo;
    case "mesma_pessoa":
      return alvo.outro_existe === true;
    case "confirma_optout":
      return alvo.opt_out === true;
  }
}
