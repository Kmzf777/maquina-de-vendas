"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { objectiveLabel, touchStateLabel } from "@/lib/cadence-display";
import {
  BOARD_STATUSES,
  type BoardJob,
  type BoardStatus,
  STATUS_FILTER_LABELS,
  displayInstant,
  formatBRT,
  isCancellable,
  offsetLabel,
  touchTypeLabel,
} from "@/lib/followup-board";
import { TemplateDetailSheet } from "@/components/campaigns/template-detail-sheet";
import type { MessageTemplate } from "@/lib/types";

type DefinitionTouch = {
  sequence: number;
  offset_hours: number;
  jitter_minutes: number[] | null;
  objective: string;
};

/** Um toque do João, já RESOLVIDO (banco sobreposto ao código) pelo backend.
 *
 * `*_codigo` vem junto de propósito: é o que deixa a tela mostrar "padrão 45" ao lado
 * do 60 gravado. Sem isso ninguém descobre o que a configuração mudou nem como voltar.
 */
type JoaoTouch = {
  sequence: number;
  dias: number;
  dias_codigo: number;
  template_name: string | null;
  template_name_codigo: string | null;
  aceita_adiamento: boolean;
  /** Para onde o card vai DEPOIS deste toque sair (spec 2026-09-26 §3.2) — em
   * RÓTULO ("Já chamado"), nunca a key (`chamado_reposicao`). `null` em 30 dos 32
   * toques declarados; hoje só o 1º das duas cadências de Reposição move.
   *
   * OPCIONAL de propósito: o CRM e o FastAPI sobem separados, e um frontend novo
   * contra um backend de ontem recebe o toque sem esta chave. Marcá-la obrigatória
   * não faria o campo chegar — só apagaria o aviso do `tsc` sobre o `undefined`. */
  move_para_rotulo?: string | null;
};

/** Os dois ajustes GLOBAIS do motor (spec 2026-09-26 §3.5) — o efetivo e o default de
 * código, no mesmo padrão de `gatilho_dias`/`gatilho_dias_codigo`.
 *
 * Eles NÃO são por cadência: o teto conta os disparos das cinco esteiras somadas, e o
 * adiamento do botão é uma constante do motor. Por isso chegam UMA vez, ao lado de
 * `funis`, e a tela os edita fora do bloco de qualquer cadência. */
type JoaoAjustes = {
  teto_diario_disparos: number;
  teto_diario_disparos_codigo: number;
  adiamento_estoque_dias: number;
  adiamento_estoque_dias_codigo: number;
  /** S3b (05/12/2026): o backend novo manda mais chaves, cada uma com `<chave>_codigo`,
   * e diz o tipo de cada uma em `_tipos` ("booleano" = interruptor). Backend antigo
   * não manda nenhuma delas, e a tela mostra só as duas de sempre. */
  _tipos?: Record<string, string>;
  [chave: string]: number | Record<string, unknown> | undefined;
};

/** As chaves editáveis, na ordem em que aparecem — e a ÚNICA lista delas no frontend.
 * Só é desenhada a chave que o payload TROUXE: chave que o backend não conhece não
 * vira campo que grava e ninguém lê. */
const CHAVES_DE_AJUSTE = [
  "teto_diario_disparos",
  "teto_diario_ligado",
  "adiamento_estoque_dias",
  "terceiro_toque",
  "base_fria_dias",
  "abertura_automatica",
  "abertura_piloto_por_dia",
  "abertura_hora_inicio",
  "abertura_hora_fim",
  "em_atencao_para_perdido",
  "em_atencao_dias",
] as const;
type ChaveDeAjuste = (typeof CHAVES_DE_AJUSTE)[number];

/** A ordem em que as cadências disputam o teto do dia (`service.ORDEM_DA_FILA`). */
const ORDEM_DA_FILA = "pós-kit, proposta, em conversa, novo, reposição";

/** O rótulo e a explicação de cada ajuste. Texto de interface — nenhum NÚMERO mora
 * aqui: o valor e o padrão vêm os dois do payload. */
const AJUSTE_ROTULOS: Record<ChaveDeAjuste, { rotulo: string; ajuda: string }> = {
  teto_diario_disparos: {
    rotulo: "Teto diário de disparos",
    ajuda: "máximo de templates por dia, somando as 5 esteiras do João",
  },
  adiamento_estoque_dias: {
    rotulo: 'Espera do botão "Ainda tenho estoque" (dias)',
    ajuda: "quanto a esteira adia quando o lead diz que ainda tem estoque",
  },
  teto_diario_ligado: {
    rotulo: "Teto diário ligado",
    ajuda: "desligado = sem teto; o número fica guardado para religar",
  },
  terceiro_toque: {
    rotulo: "3º toque da prospecção (despedida)",
    ajuda: "só ligar depois de medir a janela gratuita do anúncio",
  },
  base_fria_dias: {
    rotulo: "Base fria (dias sem mensagem)",
    ajuda: "card parado há mais que isso não entra na prospecção",
  },
  abertura_automatica: {
    rotulo: "Abertura automática do João",
    ajuda: "de 1 a 5 minutos depois do repasse",
  },
  abertura_piloto_por_dia: {
    rotulo: "Aberturas por dia no piloto",
    ajuda: "passou disso, o repasse usa a mensagem antiga",
  },
  abertura_hora_inicio: {
    rotulo: "Abertura a partir das (hora)",
    ajuda: "todos os dias; antes disso espera esta hora",
  },
  abertura_hora_fim: {
    rotulo: "Abertura até as (hora)",
    ajuda: "depois disso sai no dia seguinte",
  },
  em_atencao_para_perdido: {
    rotulo: '"Em atenção" vira Perdido sozinho',
    ajuda: "só os cards que a cadência nova moveu",
  },
  em_atencao_dias: {
    rotulo: 'Dias em "Em atenção" até virar Perdido',
    ajuda: "sem resposta: motivo automático; com conversa: alerta para marcar",
  },
};

/** Uma cadência DENTRO de um funil — fusão do que antes era `JoaoCadencia` (topo:
 * gatilho, `ativa`, `pode_ligar`) com o que antes era `JoaoLinha` (`toques`,
 * `toques_sem_template`), menos `pipeline_id`, que sobe para `JoaoFunil` (spec
 * 2026-09-21 §8). Cadência deixa de ser navegável sozinha — vive sempre dentro de um
 * funil. */
type JoaoCadenciaDoFunil = {
  codigo: string;
  rotulo: string;
  job_type: string;
  gatilho_stage_key: string;
  /** Rótulo hardcoded em `cadence_joao.py` (decisão 2 da spec) — NUNCA lido do banco. */
  gatilho_stage_rotulo: string;
  gatilho_dias: number;
  gatilho_dias_codigo: number;
  /** O SEGUNDO relógio do gatilho: dias sem NENHUMA conversa, em AND com
   * `gatilho_dias`. Só leitura — vem do código, não tem coluna em tabela nenhuma e
   * por isso não ganha par `*_codigo`. `0` = sem filtro de silêncio. */
  gatilho_silencio_dias: number;
  /** Para onde o card vai quando a cadência termina sem resposta. `null` = esta
   * cadência NÃO move card (é o caso das duas de Reposição). Só leitura. */
  etapa_final_rotulo: string | null;
  /** Dias entre o último toque e o move. Vem `1` MESMO quando `etapa_final_rotulo`
   * é nulo (é o default da dataclass do backend) — sozinho ele não significa nada. */
  dias_ate_mover: number;
  /** Quantos dias os toques restantes deslizam quando o LEAD RESPONDE (spec
   * 2026-09-25 §4). Só leitura, e o número NUNCA é escrito aqui: ele é
   * `cadence_joao.ADIAMENTO_RESPOSTA` do backend, e duplicar a fonte é o defeito que
   * esta base já corrigiu duas vezes este mês.
   *
   * OPCIONAL de propósito, ao contrário dos três acima: ele entrou DEPOIS deles, e o
   * CRM e o FastAPI sobem separados — um frontend novo contra um backend de ontem
   * recebe a cadência sem esta chave. Marcá-lo obrigatório não faria o campo chegar;
   * só apagaria o aviso do `tsc` sobre o `undefined` que chega de qualquer jeito, e a
   * tela escreveria "esperam undefined dias". É o mesmo motivo de `joao?` ser
   * opcional em `CadenceDefinition`. */
  adiamento_resposta_dias?: number;
  /** S3b (05/12/2026): qualquer resposta do lead ENCERRA a sequência. Backend antigo
   * não manda o campo e a frase segue a de `adiamento_resposta_dias`. */
  resposta_encerra?: boolean;
  /** S3b (08/12/2026, H56/H64): os dias são os do ciclo de cada cliente. A tela mostra a
   * regra no lugar dos campos de dias (o backend recusa gravá-los). */
  regua_por_ciclo?: boolean;
  /** A decisão que impede esta cadência de ser ligada (A4), ou null. */
  bloqueio?: string | null;
  /** As etapas em que a esteira SEGUE VIVA, em rótulo (spec 2026-09-26 §2.1). Uma só
   * nas quatro de prospecção e em "Em atenção"; DUAS nas de Reposição, que entram por
   * "Cliente Ativo" e continuam vivas depois do move para "Já chamado" — sem isso o
   * toque que move mataria os toques seguintes. Só leitura: é a topologia do funil,
   * não um prazo. OPCIONAL pelo mesmo motivo de `adiamento_resposta_dias`. */
  etapas_vivas_rotulos?: string[];
  ativa: boolean;
  repete_ultimo: boolean;
  /** Só a metade que não depende da Meta: "todo toque tem NOME de template". */
  pode_ligar: boolean;
  toques: JoaoTouch[];
  toques_sem_template: number[];
};

/** Um dos cinco funis do João. `cadencias: []` para "João - Recuperação" — espaço
 * reservado de propósito (spec §1), não um erro de carregamento. */
type JoaoFunil = {
  codigo: string;
  rotulo: string;
  pipeline_id: string;
  cadencias: JoaoCadenciaDoFunil[];
};

/**
 * O payload de `GET /api/cadence/definition`.
 *
 * As quatro chaves do TOPO são a cadência da ValerIA e estão em produção — este
 * componente é o único consumidor delas. `valeria` é o MESMO dicionário espelhado
 * para o seletor, e `joao` é a chave nova. `joao` é OPCIONAL porque o CRM e o FastAPI
 * sobem separados: um frontend novo contra um backend antigo tem de mostrar a esteira
 * da ValerIA normalmente, sem o seletor.
 */
type CadenceDefinition = {
  touches: DefinitionTouch[];
  outbound_nudge: DefinitionTouch;
  min_gap_hours: number;
  business_window: { start: string; end: string; days: string; timezone: string };
  joao?: { funis: JoaoFunil[]; ajustes?: JoaoAjustes | null } | null;
};

/** Um motivo de recusa do PUT — `funil`/`sequence` dizem QUAL toque é o culpado.
 *
 * Campo `funil` (antes `linha`): cada PUT agora é sempre um funil só (spec
 * 2026-09-21), então o problema aponta o funil do próprio pedido. */
type Problema = {
  codigo: string;
  mensagem: string;
  cadencia?: string | null;
  funil?: string | null;
  sequence?: number | null;
};

/** O que o operador mudou e ainda não salvou, de UM par (funil, cadência).
 *
 * Guardar só o que MUDOU é o que faz o PUT ser MERGE de verdade: o backend trata
 * campo ausente como "não mexe" e `null` como "volta a valer o código". Mandar o
 * objeto inteiro transformaria cada gravação num replace, e um `dias` reenviado por
 * inércia viraria sobreposição permanente de um valor que ninguém escolheu.
 */
type ToqueEditado = { dias?: number | null; template_name?: string | null };
type Rascunho = {
  gatilho_dias?: number | null;
  ativa?: boolean;
  /** sequence → campos editados — já é de UMA cadência de UM funil só, sem
   * aninhamento por linha. */
  toques: Record<number, ToqueEditado>;
};

const RASCUNHO_VAZIO: Rascunho = { toques: {} };

/** A chave composta do estado de rascunho — evita um segundo nível de `Record`
 * só para separar cadência de funil (spec §8). */
function chaveRascunho(funilCodigo: string, cadenciaCodigo: string): string {
  return `${funilCodigo}:${cadenciaCodigo}`;
}

type Summary = {
  pending: number;
  awaiting_reopen: number;
  sent_today: number;
  sent_week: number;
};

type BoardRow = BoardJob & { conversation_id: string | null };

/**
 * A célula "Funil / Etapa" (spec 2026-09-29 §3.3): o rótulo do funil em cima, a etapa
 * em que o card está AGORA embaixo.
 *
 * Todo rótulo vem da definição. `rotuloDoFunil` procura o código na lista e, enquanto a
 * definição não chegou (a tabela carrega antes dela), devolve o próprio código —
 * mostrar `atacado` por dois segundos é honesto, e não escreve "undefined". Um mapa
 * local de código → rótulo seria uma segunda fonte de verdade, e é essa divergência que
 * esta base já pagou três vezes este mês.
 *
 * Sem funil (todos os jobs da ValerIA) → um traço, sem segunda linha. Com funil mas sem
 * `etapa_atual` (a consulta da rota é fail-soft) → o funil e um traço.
 */
function FunilEtapaCell({ job, funis }: { job: BoardRow; funis: JoaoFunil[] }) {
  const funil = rotuloDoFunil(funis, job.funil);
  if (!funil) return <span className="text-[13px] text-[#7b7b78]">—</span>;
  return (
    <>
      <p className="text-[13px] text-[#111111]">{funil}</p>
      <p className="text-[12px] text-[#7b7b78]">{job.etapa_atual || "—"}</p>
    </>
  );
}

const STATUS_BADGE_STYLES: Record<string, string> = {
  pending: "bg-[#ff5600]/10 text-[#ff5600] border-[#ff5600]/20",
  awaiting_reopen: "bg-[#f0ede8] text-[#7b7b78] border-[#dedbd6]",
  sent: "bg-[#0bdf50]/10 text-[#0bdf50] border-[#0bdf50]/20",
  cancelled: "bg-[#f0ede8] text-[#7b7b78] border-[#dedbd6]",
};

function KpiCard({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="bg-white border border-[#dedbd6] rounded-[8px] p-4">
      <p className="text-[11px] uppercase tracking-[0.6px] text-[#7b7b78]">{label}</p>
      <p className="text-[28px] font-normal text-[#111111] mt-1" style={{ letterSpacing: "-0.5px" }}>
        {value ?? "—"}
      </p>
    </div>
  );
}

/** A esteira da ValerIA — SÓ LEITURA, e é uma decisão do spec §6.
 *
 * O que definiria cada toque dela é o `objective_prompt`, texto de LLM: editá-lo por
 * uma caixinha de tela seria mover prompt de produção para fora da revisão de código.
 * Os dias dela também não entram aqui: a cadência da ValerIA roda dentro da janela de
 * 24h da Meta, onde o espaçamento é parte do desenho do prompt, não configuração.
 */
function ValeriaStrip({ definition }: { definition: CadenceDefinition }) {
  const steps = definition.touches.map((t) => ({
    title: `T${t.sequence}`,
    offset: offsetLabel(t.offset_hours, t.jitter_minutes),
    objective: objectiveLabel(t.objective),
  }));
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <h3 style={{ letterSpacing: "-0.3px" }} className="text-[18px] font-medium text-[#111111]">
          Esteira da cadência (motor da Valéria)
        </h3>
        <span className="text-[12px] text-[#7b7b78]">
          janela comercial {definition.business_window.start}–{definition.business_window.end} ({definition.business_window.days}) · gap mínimo {definition.min_gap_hours}h
        </span>
      </div>
      <div className="flex flex-wrap items-stretch gap-2">
        {steps.map((s, i) => (
          <div key={s.title} className="flex items-center gap-2">
            <div className="border border-[#dedbd6] rounded-[6px] px-3 py-2 bg-[#faf9f6] min-w-[130px]">
              <p className="text-[12px] font-medium text-[#111111]">
                {s.title} <span className="text-[#7b7b78] font-normal">· {s.offset}</span>
              </p>
              <p className="text-[12px] text-[#7b7b78] mt-0.5">{s.objective}</p>
            </div>
            {i < steps.length - 1 && <span className="text-[#dedbd6]">→</span>}
          </div>
        ))}
      </div>
      <p className="text-[12px] text-[#7b7b78] mt-3">
        Lead outbound "sim-e-sumiu": T1 é substituído pelo nudge (+
        {definition.outbound_nudge.offset_hours}h, dentro da janela de 24h da Meta). Toque
        que vence com a janela fechada vira template de reabertura e os seguintes se
        dobram nele (aguardando reabertura). O objetivo de cada toque é prompt de LLM e
        vive no código — por isso esta esteira é só leitura.
      </p>
    </>
  );
}

/** `message_templates.status`: o sync local grava minúsculo, a Meta manda 'APPROVED'. */
function aprovado(status: string | null | undefined): boolean {
  return (status ?? "").toLowerCase() === "approved";
}

/** Vazio vira `null` de propósito: no backend, `null` explícito é "apaga a
 *  sobreposição e volta a valer o código" — é o botão de desfazer desta tela. */
function numeroOuNulo(valor: string): number | null {
  const limpo = valor.trim();
  if (!limpo) return null;
  const n = Number(limpo);
  return Number.isFinite(n) ? Math.trunc(n) : null;
}

/**
 * A recusa do backend, transformada em algo que uma pessoa lê.
 *
 * O formato real é `400 {"detail": {"problemas": [...]}}` (FastAPI embrulha o `detail`).
 * Tolerar também `{"problemas": [...]}` na raiz é barato e cobre proxy que desembrulhe.
 * E o último recurso NUNCA é silêncio: sem lista, mostra o texto do erro ou o status —
 * "a tela ficou muda" é exatamente a falha de 16/09/2026 que esta função existe para
 * impedir.
 */
function extrairProblemas(corpo: unknown, status: number): Problema[] {
  const raiz = (corpo ?? {}) as Record<string, unknown>;
  const detail = raiz.detail;
  const candidatas = [
    (detail as Record<string, unknown> | undefined)?.problemas,
    raiz.problemas,
  ];
  for (const lista of candidatas) {
    if (Array.isArray(lista) && lista.length > 0) return lista as Problema[];
  }
  const texto =
    typeof detail === "string"
      ? detail
      : typeof raiz.error === "string"
        ? raiz.error
        : null;
  return [
    {
      codigo: "recusado",
      mensagem: texto ?? `O backend respondeu ${status} e não disse por quê.`,
    },
  ];
}

function rotuloDoFunil(funis: JoaoFunil[], funil: string | null | undefined): string {
  if (!funil) return "";
  return funis.find((f) => f.codigo === funil)?.rotulo ?? funil;
}

/**
 * A cadência do job DENTRO da definição — casa `metadata.funil` com o código do funil
 * e `metadata.cadencia` com o da cadência.
 *
 * Os dois códigos são necessários: `novo`, `em_conversa` e `proposta` existem nos DOIS
 * funis de prospecção, e `em_atencao` nos dois de Reposição. Procurar só pela cadência
 * acharia a homônima do funil errado — que hoje tem o mesmo rótulo, mas é configurada
 * em separado e nada garante que continue tendo.
 *
 * Devolve `null` enquanto a definição não chegou (a tabela carrega antes dela) e
 * quando o job não é do João. Quem chama trata os dois casos do mesmo jeito: sem
 * rótulo, e NUNCA um mapa de código → rótulo escrito aqui.
 */
function cadenciaDoJob(
  definition: CadenceDefinition | null,
  job: Pick<BoardJob, "funil" | "cadencia">,
): JoaoCadenciaDoFunil | null {
  if (!definition?.joao || !job.funil || !job.cadencia) return null;
  const funil = definition.joao.funis.find((f) => f.codigo === job.funil);
  return funil?.cadencias.find((c) => c.codigo === job.cadencia) ?? null;
}

/**
 * A segunda metade do relógio do gatilho — CONDICIONAL, e é aqui que se erra fácil.
 *
 * Silêncio `0` NÃO vira frase: as duas cadências de Reposição disparam só por tempo de
 * ETAPA, e escrever "0 dia(s) sem conversa" seria mentir sobre o que a RPC filtra. A
 * frase aparece em AND com a de etapa ("...parado 2 dia(s) na etapa Novo E 2 dia(s)
 * sem conversa") porque é assim que `get_deals_stage_stagnant` combina os dois
 * parâmetros. Os dois números aparecem, só o de etapa é editável (spec §5).
 */
function fraseDoSilencio(c: JoaoCadenciaDoFunil): string {
  if (!c.gatilho_silencio_dias) return "";
  return ` e ${c.gatilho_silencio_dias} dia(s) sem conversa`;
}

/**
 * O destino do card no fim da cadência — CONDICIONAL, e a condição é o RÓTULO.
 *
 * Quem decide se a frase existe é `etapa_final_rotulo`, NUNCA `dias_ate_mover`: o
 * backend manda `dias_ate_mover: 1` mesmo sem destino (é o default da dataclass), então
 * olhar o número escreveria "move o card para null" nas cadências de Reposição, que não
 * movem card nenhum.
 */
function fraseDoMove(c: JoaoCadenciaDoFunil): string {
  if (!c.etapa_final_rotulo) return "";
  const espera = c.dias_ate_mover === 1 ? "1 dia" : `${c.dias_ate_mover} dias`;
  return ` · depois do último toque, espera ${espera} e move o card para ${c.etapa_final_rotulo}`;
}

/**
 * A JORNADA INTEIRA — só quando a cadência move o card no MEIO dela (spec §7 de
 * 2026-09-26). Hoje é o caso das duas de Reposição, e de nenhuma outra.
 *
 * "Entra em Cliente Ativo · o 1º toque move para Já chamado · no fim move para Em
 * atenção". A frase existe porque a jornada dessa esteira passa por três etapas, e
 * contá-la em pedaços ("dispara em X", "no fim vai para Y") esconde justamente o
 * passo do meio — o que faz o operador procurar no funil errado o card que sumiu de
 * "Cliente Ativo".
 *
 * Os RÓTULOS são todos do payload: `gatilho_stage_rotulo`, `move_para_rotulo` de cada
 * toque e `etapa_final_rotulo`. Nenhum nome de etapa é escrito aqui — a mesma key
 * significa coisas diferentes em funis diferentes (`novo` é "Novo" na prospecção e
 * "Cliente Ativo" na Reposição), e é o backend que faz essa tradução, por cadência.
 *
 * Sem toque que move, devolve "" e NADA muda: as outras oito cadências seguem com o
 * cabeçalho de sempre, incluindo o ` · depois do último toque…` de `fraseDoMove`.
 */
function fraseDaJornada(c: JoaoCadenciaDoFunil): string {
  const movem = c.toques.filter((t) => t.move_para_rotulo);
  if (movem.length === 0) return "";
  const passos = [
    `Entra em ${c.gatilho_stage_rotulo}`,
    ...movem.map((t) => `o ${t.sequence}º toque move para ${t.move_para_rotulo}`),
  ];
  // O destino final entra no MESMO período, e é por isso que `fraseDoMove` sai da
  // linha de cima quando esta existe: dizer duas vezes para onde o card vai no fim é
  // o tipo de repetição em que o operador lê uma metade e ignora a outra.
  if (c.etapa_final_rotulo) passos.push(`no fim move para ${c.etapa_final_rotulo}`);
  return passos.join(" · ");
}

/** "a", "a e b", "a, b e c" — a lista humana, sem o "e" solto do `join`. */
function listar(itens: string[]): string {
  if (itens.length <= 1) return itens[0] ?? "";
  return `${itens.slice(0, -1).join(", ")} e ${itens[itens.length - 1]}`;
}

/**
 * Onde a esteira SEGUE VIVA — só quando são mais de uma etapa (spec §2.1).
 *
 * É a metade não óbvia da jornada: o card indo para "Já chamado" no 1º toque NÃO
 * cancela os toques 2, 3 e 4. A guarda de 25/09 cancela todo toque cujo card saiu da
 * etapa vigiada, então sem esta frase o comportamento parece um bug — e é o oposto:
 * é a correção que permitiu o toque que move existir.
 *
 * Lista vazia ou de um elemento (o default `etapas_vivas=()` do backend, e o de um
 * backend antigo que não manda a chave) → sem frase.
 */
function fraseDasEtapasVivas(c: JoaoCadenciaDoFunil): string {
  const etapas = c.etapas_vivas_rotulos ?? [];
  if (etapas.length < 2) return "";
  return `A esteira segue viva em ${listar(etapas)}: sair de ${etapas[0]} não cancela os toques que faltam.`;
}

/**
 * O que a RESPOSTA do lead faz com os toques restantes (spec 2026-09-25 §4).
 *
 * Existe porque o comportamento é invisível: desde 25/09/2026 responder não mata mais
 * a esteira, ela ADIA — e um toque chegando três dias depois de uma conversa, sem nada
 * no cabeçalho explicando, é lido como atraso do motor. Vale para as CINCO esteiras:
 * as de Reposição também passaram a adiar em vez de morrer.
 *
 * O NÚMERO VEM DO PAYLOAD, sempre. Escrever "3" aqui seria uma segunda fonte de
 * verdade para uma constante que mora em `cadence_joao.ADIAMENTO_RESPOSTA`, e o dia em
 * que o motor mudasse para 4 esta frase seguiria dizendo 3 — calada, convincente e
 * errada. É exatamente a classe de defeito que mandou `{{nome}}` literal para clientes
 * no WhatsApp em setembro.
 *
 * Ausente ou 0 → SEM frase. O CRM e o FastAPI sobem separados, então um backend de
 * ontem serve este componente sem a chave; calar é melhor que "esperam undefined
 * dias". Mesma leitura de `fraseDoSilencio` para o silêncio 0.
 */
function fraseDaResposta(c: JoaoCadenciaDoFunil): string {
  if (c.resposta_encerra) {
    return "Se o lead responder, a sequência para e o vendedor assume.";
  }
  const dias = c.adiamento_resposta_dias;
  if (!dias) return "";
  return `Se o lead responder, os toques restantes esperam ${
    dias === 1 ? "1 dia" : `${dias} dias`
  } e continuam de onde pararam.`;
}

/**
 * A frase do selo "Aceita adiamento" — e ela deixou de ser texto fixo em 26/09/2026.
 *
 * Até então dizia "adia 60 dias" em código, e o motor já adiava 60. Agora o número é
 * `adiamento_estoque_dias`, editável logo acima nesta mesma tela: um "60" escrito
 * aqui viraria uma frase calada, convincente e errada no instante em que alguém
 * salvasse 30 — a mesma classe de defeito que mandou `{{nome}}` literal para clientes
 * no WhatsApp em setembro.
 *
 * Sem o bloco `ajustes` (backend antigo) a frase existe sem o número, em vez de
 * escrever "adia undefined dias".
 */
function fraseDoBotaoEstoque(ajustes: JoaoAjustes | null | undefined): string {
  const base = 'O template deste toque traz o botão "Ainda tenho estoque".';
  if (!ajustes) {
    return `${base} A resposta adia a esteira sem recomeçá-la, pelo prazo configurado no motor.`;
  }
  const dias = ajustes.adiamento_estoque_dias;
  return `${base} A resposta adia ${
    dias === 1 ? "1 dia" : `${dias} dias`
  } sem recomeçar a cadência — o prazo é o ajuste global desta tela, não uma escolha deste toque.`;
}

const CAMPO =
  "border border-[#dedbd6] rounded-[4px] px-2 py-1 text-[13px] text-[#111111] bg-white";
const ROTULO_CAMPO = "text-[11px] uppercase tracking-[0.6px] text-[#7b7b78]";

/**
 * Os dois ajustes do MOTOR — fora do bloco por-cadência, porque é o que eles são.
 *
 * O teto diário conta os disparos das cinco esteiras somadas e o adiamento do botão é
 * uma constante do motor: pendurá-los dentro de uma cadência criaria cinco cópias do
 * mesmo número e a pergunta "qual delas vale?" — a ambiguidade que o ramo do João já
 * pagou caro uma vez.
 *
 * NENHUM número é escrito aqui. O valor, o padrão e o rótulo do padrão vêm todos do
 * payload; o componente sabe apenas que existem duas chaves e como desenhá-las.
 *
 * O PUT vai para a MESMA rota do PUT de cadência (`/api/cadence/joao`), distinguido
 * pela chave `ajustes` no corpo — o CRM proxia o FastAPI rota por rota, e uma rota
 * nova sem proxy é um 404 que só aparece quando alguém clica em Salvar em produção.
 */
function AjustesDoMotor({ ajustes: iniciais }: { ajustes: JoaoAjustes }) {
  const [ajustes, setAjustes] = useState<JoaoAjustes>(iniciais);
  const [rascunho, setRascunho] = useState<Partial<Record<ChaveDeAjuste, number | null>>>({});
  const [problemas, setProblemas] = useState<Problema[] | null>(null);
  const [sucesso, setSucesso] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);

  useEffect(() => setAjustes(iniciais), [iniciais]);

  const numero = (valor: unknown): number | null =>
    typeof valor === "number" ? valor : null;
  const efetivo = (chave: ChaveDeAjuste): number | null =>
    chave in rascunho ? (rascunho[chave] ?? null) : numero(ajustes[chave]);
  // Só o que o payload trouxe: backend antigo manda duas chaves e a caixa fica como era.
  const visiveis = CHAVES_DE_AJUSTE.filter((chave) => numero(ajustes[chave]) !== null);
  const ehInterruptor = (chave: ChaveDeAjuste) => ajustes._tipos?.[chave] === "booleano";
  const temFila = visiveis.includes("teto_diario_ligado");
  const semTeto = temFila && efetivo("teto_diario_ligado") === 0;

  const editar = (chave: ChaveDeAjuste, valor: number | null) => {
    setProblemas(null);
    setSucesso(null);
    setRascunho((prev) => ({ ...prev, [chave]: valor }));
  };

  const salvar = async () => {
    setProblemas(null);
    setSucesso(null);
    if (Object.keys(rascunho).length === 0) {
      setSucesso("Nada mudou para salvar.");
      return;
    }
    setSalvando(true);
    try {
      const res = await fetch("/api/cadence/joao", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ajustes: rascunho }),
      });
      const body = await res.json().catch(() => null);
      // A recusa TEM que aparecer — é o erro de 16/09/2026, e um teto recusado em
      // silêncio deixa o operador achando que gravou o número que ele digitou.
      if (!res.ok) {
        setProblemas(extrairProblemas(body, res.status));
        return;
      }
      // Só aceita a resposta se ela TEM a forma de ajustes: a mesma rota devolve
      // cadência no outro caminho, e engolir aquele objeto aqui apagaria os campos.
      if (body && typeof body === "object" && CHAVES_DE_AJUSTE[0] in (body as object)) {
        setAjustes(body as JoaoAjustes);
      }
      setRascunho({});
      setSucesso("Ajustes salvos.");
    } catch (e) {
      setProblemas([
        { codigo: "rede", mensagem: `Não deu para falar com o servidor: ${e}` },
      ]);
    } finally {
      setSalvando(false);
    }
  };

  return (
    <div className="border border-[#dedbd6] rounded-[6px] bg-[#faf9f6] p-3 mb-4">
      <p className="text-[13px] font-medium text-[#111111]">
        Ajustes do motor
        <span className="text-[12px] text-[#7b7b78] font-normal">
          {" "}
          · valem para as cinco esteiras do João, não para uma cadência
        </span>
      </p>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 mt-2">
        {visiveis.map((chave) => {
          const padrao = numero(ajustes[`${chave}_codigo`]);
          if (ehInterruptor(chave)) {
            return (
              <label key={chave} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  role="switch"
                  aria-label={AJUSTE_ROTULOS[chave].rotulo}
                  checked={efetivo(chave) === 1}
                  onChange={(e) => editar(chave, e.target.checked ? 1 : 0)}
                />
                <span className={ROTULO_CAMPO}>{AJUSTE_ROTULOS[chave].rotulo}</span>
                <span className="text-[11px] text-[#7b7b78]">
                  padrão {padrao === 1 ? "ligado" : "desligado"} · {AJUSTE_ROTULOS[chave].ajuda}
                </span>
              </label>
            );
          }
          return (
            <div key={chave} className="flex items-center gap-2">
              <span className={ROTULO_CAMPO}>{AJUSTE_ROTULOS[chave].rotulo}</span>
              <input
                type="number"
                min={1}
                aria-label={AJUSTE_ROTULOS[chave].rotulo}
                value={efetivo(chave) ?? ""}
                placeholder={String(padrao ?? "")}
                onChange={(e) => editar(chave, numeroOuNulo(e.target.value))}
                className={`${CAMPO} w-[84px]`}
              />
              <span className="text-[11px] text-[#7b7b78]">
                padrão {padrao} · vazio volta ao padrão · {AJUSTE_ROTULOS[chave].ajuda}
              </span>
            </div>
          );
        })}
      </div>

      {temFila && (
        <p className="mt-3 text-[12px] text-[#111111]">
          {semTeto ? (
            <strong>SEM TETO: nenhum disparo é segurado. </strong>
          ) : (
            <>Todo disparo automático passa pela fila: o que não cabe no teto de hoje espera amanhã. </>
          )}
          Quando o teto aperta, entram nesta ordem: {ORDEM_DA_FILA}. A abertura do repasse
          não conta no teto e nunca é segurada.
        </p>
      )}

      {problemas && problemas.length > 0 && (
        <div
          role="alert"
          className="mt-3 border border-[#c41c1c]/30 bg-[#c41c1c]/5 rounded-[6px] p-3"
        >
          <p className="text-[13px] font-medium text-[#c41c1c]">
            O backend recusou — nada foi gravado:
          </p>
          <ul className="mt-2 space-y-1.5">
            {problemas.map((p, i) => (
              <li key={`${p.codigo}-${i}`} className="text-[12px] text-[#111111]">
                {p.mensagem}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 mt-3">
        <button
          onClick={salvar}
          disabled={salvando}
          className="bg-transparent text-[#111111] border border-[#111111] px-[14px] py-1.5 rounded-[4px] text-[13px] disabled:opacity-50"
        >
          {salvando ? "Salvando..." : "Salvar ajustes"}
        </button>
        {sucesso && <span className="text-[13px] text-[#0f9d43]">{sucesso}</span>}
      </div>
    </div>
  );
}

/**
 * O editor das cadências do João, navegado por FUNIL primeiro (spec 2026-09-21).
 *
 * Nível 1: os cinco funis (`funil.rotulo` — nome completo, ex. "João - Reposição
 * Atacado"). Nível 2, dentro do funil selecionado: as cadências dele — TRÊS em Atacado
 * e Private Label desde 23/09/2026 ("Proposta Enviada" entrou sozinha, sem código de
 * navegação novo, porque este nível renderiza `funil.cadencias` inteiro), duas nos de
 * Reposição. Recuperação (`cadencias: []`) é espaço reservado de propósito — mostra
 * um estado vazio em vez de tentar renderizar um editor sem nada para editar.
 *
 * Dentro de uma cadência: dias de cada toque, template de cada toque, prazo do
 * gatilho, liga/desliga. NÃO existe "adicionar toque" — mudar a forma da cadência é
 * mudança de código, e é isso que impede esta tela de virar um builder de novo. O
 * backend recusa `sequence` fora do que o código declara, então um botão aqui só
 * produziria uma recusa.
 */
function JoaoEditor({
  funis: iniciais,
  ajustes,
}: {
  funis: JoaoFunil[];
  /** Ausente = backend antigo servindo frontend novo (eles sobem separados). A seção
   * inteira some, que é melhor que dois campos escrevendo `undefined` em cima de uma
   * configuração que o operador acha que está editando. */
  ajustes?: JoaoAjustes | null;
}) {
  const [funis, setFunis] = useState<JoaoFunil[]>(iniciais);
  const [funilCodigo, setFunilCodigo] = useState<string>(iniciais[0]?.codigo ?? "");
  const [cadenciaCodigo, setCadenciaCodigo] = useState<string>(
    iniciais[0]?.cadencias[0]?.codigo ?? "",
  );
  const [rascunhos, setRascunhos] = useState<Record<string, Rascunho>>({});
  // O objeto INTEIRO, e não `{name, status}`: `/api/templates` já devolve corpo,
  // cabeçalho, rodapé e botões (ela parseia `components` antes de responder), e é isso
  // que a prévia do "…" mostra. Guardar só dois campos obrigaria uma segunda busca
  // para exibir o que a primeira já tinha trazido.
  const [templates, setTemplates] = useState<MessageTemplate[] | null>(null);
  /** O template cuja mensagem está aberta na prévia. Guardado por NOME e não por
   *  objeto: se a lista for recarregada com a prévia aberta, o nome continua
   *  resolvendo para a versão nova em vez de congelar a antiga na tela. */
  const [previaDe, setPreviaDe] = useState<string | null>(null);
  const [problemas, setProblemas] = useState<Problema[] | null>(null);
  const [sucesso, setSucesso] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);

  useEffect(() => setFunis(iniciais), [iniciais]);

  // A MESMA fonte de templates do builder de campanhas (`/api/templates`, que lê
  // `message_templates` e já colapsa a linha-espelho por canal). Uma segunda fonte
  // divergiria da primeira no primeiro sync.
  useEffect(() => {
    let vivo = true;
    fetch("/api/templates")
      .then((r) => (r.ok ? r.json() : []))
      .then((d) => {
        if (vivo) setTemplates(Array.isArray(d) ? d : []);
      })
      .catch(() => {
        if (vivo) setTemplates([]);
      });
    return () => {
      vivo = false;
    };
  }, []);

  const aprovados = useMemo(() => {
    const nomes = new Set<string>();
    for (const t of templates ?? []) if (aprovado(t.status)) nomes.add(t.name);
    return Array.from(nomes).sort();
  }, [templates]);

  // `/api/templates` já colapsa a linha-espelho por canal, mas o mesmo nome ainda pode
  // vir em mais de um idioma. A primeira ocorrência basta: a conta só tem pt_BR, e a
  // prévia mostra o idioma que estiver exibindo.
  const porNome = useMemo(() => {
    const mapa = new Map<string, MessageTemplate>();
    for (const t of templates ?? []) if (!mapa.has(t.name)) mapa.set(t.name, t);
    return mapa;
  }, [templates]);

  const previa = previaDe ? porNome.get(previaDe) ?? null : null;

  const funil = funis.find((f) => f.codigo === funilCodigo) ?? funis[0];
  const cadencia =
    funil?.cadencias.find((c) => c.codigo === cadenciaCodigo) ?? funil?.cadencias[0] ?? null;
  const chave = chaveRascunho(funil?.codigo ?? "", cadencia?.codigo ?? "");
  const rascunho = rascunhos[chave] ?? RASCUNHO_VAZIO;

  const editado = (sequence: number): ToqueEditado => rascunho.toques[sequence] ?? {};
  const diasEfetivo = (t: JoaoTouch): number | null => {
    const e = editado(t.sequence);
    return "dias" in e ? (e.dias ?? null) : t.dias;
  };
  const templateEfetivo = (t: JoaoTouch): string | null => {
    const e = editado(t.sequence);
    return "template_name" in e ? (e.template_name ?? null) : t.template_name;
  };
  const gatilhoEfetivo =
    "gatilho_dias" in rascunho ? (rascunho.gatilho_dias ?? null) : (cadencia?.gatilho_dias ?? null);
  const ativaEfetiva = "ativa" in rascunho ? !!rascunho.ativa : !!cadencia?.ativa;

  const limparAvisos = () => {
    setProblemas(null);
    setSucesso(null);
  };

  const selecionarFunil = (codigo: string) => {
    setFunilCodigo(codigo);
    const alvo = funis.find((f) => f.codigo === codigo);
    setCadenciaCodigo(alvo?.cadencias[0]?.codigo ?? "");
    limparAvisos();
  };

  const selecionarCadencia = (codigo: string) => {
    setCadenciaCodigo(codigo);
    limparAvisos();
  };

  const editarToque = (sequence: number, campos: ToqueEditado) => {
    limparAvisos();
    setRascunhos((prev) => {
      const atual = prev[chave] ?? RASCUNHO_VAZIO;
      const novosToques = { ...atual.toques, [sequence]: { ...(atual.toques[sequence] ?? {}), ...campos } };
      return { ...prev, [chave]: { ...atual, toques: novosToques } };
    });
  };

  const editarCadencia = (campos: Partial<Rascunho>) => {
    limparAvisos();
    setRascunhos((prev) => {
      const atual = prev[chave] ?? RASCUNHO_VAZIO;
      return { ...prev, [chave]: { ...atual, ...campos } };
    });
  };

  const salvar = async () => {
    limparAvisos();
    if (!funil || !cadencia) return;

    // SEMPRE 1 PUT por rascunho: já não existe "aplicar nas duas linhas" (Atacado e
    // Private Label deixaram de estar acoplados, spec §2 decisão 1) — cada par
    // (funil, cadência) é uma entidade só sua.
    const corpo: Record<string, unknown> = { funil: funil.codigo, cadencia: cadencia.codigo };
    let temAlgo = false;
    if (Object.keys(rascunho.toques).length > 0) {
      corpo.toques = rascunho.toques;
      temAlgo = true;
    }
    if ("gatilho_dias" in rascunho) {
      corpo.gatilho_dias = rascunho.gatilho_dias;
      temAlgo = true;
    }
    if ("ativa" in rascunho) {
      corpo.ativa = rascunho.ativa;
      temAlgo = true;
    }

    if (!temAlgo) {
      setSucesso("Nada mudou para salvar.");
      return;
    }

    setSalvando(true);
    try {
      const res = await fetch("/api/cadence/joao", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(corpo),
      });
      const body = await res.json().catch(() => null);
      // A recusa TEM que aparecer. Seguir em frente aqui — ou tratar 400 como
      // sucesso — é literalmente o bug de 16/09/2026 no builder de campanhas: o
      // backend recusava certo e a interface ficava muda.
      if (!res.ok) {
        setProblemas(extrairProblemas(body, res.status));
        return;
      }
      if (body && typeof body === "object" && "codigo" in (body as object)) {
        const atualizada = body as JoaoCadenciaDoFunil;
        const funilAlvo = funil;
        setFunis((prev) =>
          prev.map((f) =>
            f.codigo === funilAlvo.codigo
              ? {
                  ...f,
                  cadencias: f.cadencias.map((c) =>
                    c.codigo === atualizada.codigo ? atualizada : c,
                  ),
                }
              : f,
          ),
        );
      }
      setRascunhos((prev) => {
        const copia = { ...prev };
        delete copia[chave];
        return copia;
      });
      setSucesso("Configuração salva.");
    } catch (e) {
      setProblemas([
        { codigo: "rede", mensagem: `Não deu para falar com o servidor: ${e}` },
      ]);
    } finally {
      setSalvando(false);
    }
  };

  return (
    <>
      {ajustes && <AjustesDoMotor ajustes={ajustes} />}

      <div className="flex flex-wrap gap-2 mb-4">
        {funis.map((f) => (
          <button
            key={f.codigo}
            onClick={() => selecionarFunil(f.codigo)}
            aria-pressed={f.codigo === funil?.codigo}
            className={`px-3 py-1.5 rounded-[4px] text-[13px] border transition-colors ${
              f.codigo === funil?.codigo
                ? "bg-[#111111] text-white border-[#111111]"
                : "bg-transparent text-[#7b7b78] border-[#dedbd6] hover:text-[#111111]"
            }`}
          >
            {f.rotulo}
          </button>
        ))}
      </div>

      {funil && funil.cadencias.length === 0 && (
        <p className="text-[13px] text-[#7b7b78]">
          Nenhuma cadência configurada ainda para este funil.
        </p>
      )}

      {funil && cadencia && (
        <>
          <div className="flex flex-wrap gap-2 mb-4">
            {funil.cadencias.map((c) => (
              <button
                key={c.codigo}
                onClick={() => selecionarCadencia(c.codigo)}
                aria-pressed={c.codigo === cadencia.codigo}
                className={`px-3 py-1.5 rounded-[4px] text-[13px] border transition-colors ${
                  c.codigo === cadencia.codigo
                    ? "bg-[#111111] text-white border-[#111111]"
                    : "bg-transparent text-[#7b7b78] border-[#dedbd6] hover:text-[#111111]"
                }`}
              >
                {c.rotulo}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h4 className="text-[15px] font-medium text-[#111111]">{cadencia.rotulo}</h4>
              <p className="text-[12px] text-[#7b7b78] mt-0.5">
                {cadencia.regua_por_ciclo ? (
                  <>Dispara pelo ciclo do cliente, com o card na etapa {cadencia.gatilho_stage_rotulo}</>
                ) : (
                  <>
                    Dispara com o card parado {gatilhoEfetivo ?? cadencia.gatilho_dias_codigo} dia(s)
                    na etapa {cadencia.gatilho_stage_rotulo}
                  </>
                )}
                {fraseDoSilencio(cadencia)}
                {cadencia.repete_ultimo && " · o último toque se repete até o lead pedir para parar"}
                {/* O destino final só entra AQUI quando não há jornada: com um move no
                    meio, ele é o último passo da frase de baixo, e dizer duas vezes
                    para onde o card vai no fim é repetição em que se lê uma metade. */}
                {!fraseDaJornada(cadencia) && fraseDoMove(cadencia)}
              </p>
              {/* A JORNADA — linha própria, e só nas cadências que movem o card no
                  MEIO delas (hoje as duas de Reposição). As outras oito não ganham
                  linha nenhuma: o cabeçalho delas é, literalmente, o de antes. */}
              {fraseDaJornada(cadencia) && (
                <p className="text-[12px] text-[#7b7b78] mt-0.5">
                  {fraseDaJornada(cadencia)}
                </p>
              )}
              {fraseDasEtapasVivas(cadencia) && (
                <p className="text-[12px] text-[#7b7b78] mt-0.5">
                  {fraseDasEtapasVivas(cadencia)}
                </p>
              )}
              {/* LINHA PRÓPRIA, não mais um ` · ` na frase de cima: a de cima é o
                  RELÓGIO da cadência (quando começa, quando termina, para onde o card
                  vai) e esta é o que o LEAD provoca. Emendar as duas produziria um
                  parágrafo em que o operador precisa achar onde um assunto vira o
                  outro — e é o assunto novo que ele ainda não conhece. */}
              {fraseDaResposta(cadencia) && (
                <p className="text-[12px] text-[#7b7b78] mt-0.5">
                  {fraseDaResposta(cadencia)}
                </p>
              )}
            </div>
            <label className="flex items-center gap-2 text-[13px] text-[#111111]">
              <input
                type="checkbox"
                aria-label="Ligar cadência"
                checked={ativaEfetiva}
                onChange={(e) => editarCadencia({ ativa: e.target.checked })}
              />
              <span>{ativaEfetiva ? "Ativa" : "Desligada"}</span>
            </label>
          </div>

          {cadencia.regua_por_ciclo ? (
            <p className="text-[12px] text-[#111111] mt-3">
              Dias pelo ciclo do cliente: 1º toque no ciclo do cliente + 10 dias depois do
              último pedido, os seguintes 30 e 60 dias depois do 1º. Sem ciclo próprio (1
              pedido), vale o ciclo do atacado. Nenhum toque depois de 3 ciclos ou 180 dias.
            </p>
          ) : (
          <div className="flex items-center gap-2 mt-3">
            <span className={ROTULO_CAMPO}>Prazo do gatilho (dias)</span>
            <input
              type="number"
              min={1}
              aria-label="Prazo do gatilho (dias)"
              value={gatilhoEfetivo ?? ""}
              placeholder={String(cadencia.gatilho_dias_codigo)}
              onChange={(e) => editarCadencia({ gatilho_dias: numeroOuNulo(e.target.value) })}
              className={`${CAMPO} w-[84px]`}
            />
            <span className="text-[11px] text-[#7b7b78]">
              padrão {cadencia.gatilho_dias_codigo} · vazio volta ao padrão
            </span>
          </div>
          )}

          <div className="border-t border-[#f0ede8] mt-4 pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[13px] font-medium text-[#111111]">Toques</p>
              {cadencia.toques_sem_template.length > 0 && (
                <span className="text-[11px] text-[#c41c1c]">
                  {cadencia.toques_sem_template.length} toque(s) sem template — não dá para ligar
                </span>
              )}
            </div>
            <div className="mt-2 space-y-2">
              {cadencia.toques.map((t) => {
                const dias = diasEfetivo(t);
                const template = templateEfetivo(t);
                return (
                  <div key={t.sequence} className="flex flex-wrap items-center gap-2">
                    <span className="text-[12px] font-medium text-[#111111] w-[28px]">
                      T{t.sequence}
                    </span>
                    {cadencia.regua_por_ciclo ? null : (<>
                    <input
                      type="number"
                      min={0}
                      aria-label={`Dias do toque ${t.sequence}`}
                      value={dias ?? ""}
                      placeholder={String(t.dias_codigo)}
                      onChange={(e) =>
                        editarToque(t.sequence, { dias: numeroOuNulo(e.target.value) })
                      }
                      className={`${CAMPO} w-[74px]`}
                    />
                    <span className="text-[11px] text-[#7b7b78]">dias · padrão {t.dias_codigo}</span>
                    </>)}
                    {templates === null ? (
                      <span className="text-[12px] text-[#7b7b78]">carregando templates…</span>
                    ) : (
                      <select
                        aria-label={`Template do toque ${t.sequence}`}
                        value={template ?? ""}
                        onChange={(e) =>
                          editarToque(t.sequence, {
                            template_name: e.target.value || null,
                          })
                        }
                        className={`${CAMPO} min-w-[230px]`}
                      >
                        <option value="">— sem template —</option>
                        {/* O que está gravado, mas não está entre os aprovados, continua
                            visível: esconder trocaria o valor do banco por um vazio no
                            primeiro clique em Salvar, sem ninguém pedir. */}
                        {template && !aprovados.includes(template) && (
                          <option value={template}>{template} (fora dos aprovados)</option>
                        )}
                        {aprovados.map((nome) => (
                          <option key={nome} value={nome}>
                            {nome}
                          </option>
                        ))}
                      </select>
                    )}
                    {/* A PRÉVIA. Só aparece quando o template escolhido está entre os
                        que a lista trouxe: sem o objeto não há corpo nem botões para
                        mostrar, e um "…" que abre um painel vazio é pior que "…"
                        nenhum. É o caso do template gravado "fora dos aprovados" e o
                        da lista que falhou ao carregar. */}
                    {template && porNome.has(template) && (
                      <button
                        type="button"
                        onClick={() => setPreviaDe(template)}
                        title="Ver a mensagem e os botões"
                        aria-label={`Ver a mensagem do toque ${t.sequence} (${template})`}
                        className="flex items-center justify-center h-[27px] w-[27px] rounded-[4px] border border-[#dedbd6] bg-white text-[#7b7b78] transition-colors hover:text-[#111111] hover:border-[#b0aca6] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#111111]/20"
                      >
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                          <circle cx="5" cy="12" r="2" />
                          <circle cx="12" cy="12" r="2" />
                          <circle cx="19" cy="12" r="2" />
                        </svg>
                      </button>
                    )}
                    {t.aceita_adiamento && (
                      <span
                        title={fraseDoBotaoEstoque(ajustes)}
                        className="text-[10px] uppercase tracking-[0.6px] text-[#7b7b78] border border-[#dedbd6] rounded-[4px] px-1.5 py-0.5"
                      >
                        Aceita adiamento
                      </span>
                    )}
                    {!template && (
                      <span className="text-[11px] text-[#c41c1c]">sem template</span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {problemas && problemas.length > 0 && (
            <div
              role="alert"
              className="mt-4 border border-[#c41c1c]/30 bg-[#c41c1c]/5 rounded-[6px] p-3"
            >
              <p className="text-[13px] font-medium text-[#c41c1c]">
                O backend recusou — nada foi gravado:
              </p>
              <ul className="mt-2 space-y-1.5">
                {problemas.map((p, i) => (
                  <li key={`${p.codigo}-${i}`} className="text-[12px] text-[#111111]">
                    {p.sequence != null ? (
                      <strong className="font-medium">
                        Toque {p.sequence}
                        {p.funil ? ` · ${rotuloDoFunil(funis, p.funil)}` : ""} —{" "}
                      </strong>
                    ) : null}
                    {p.mensagem}
                  </li>
                ))}
              </ul>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3 mt-4">
            <button
              onClick={salvar}
              disabled={salvando}
              className="bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] disabled:opacity-50"
            >
              {salvando ? "Salvando..." : "Salvar"}
            </button>
            {sucesso && <span className="text-[13px] text-[#0f9d43]">{sucesso}</span>}
            {!cadencia.pode_ligar && (
              <span className="text-[12px] text-[#7b7b78]">
                Ligar exige template aprovado em todo toque desta cadência.
              </span>
            )}
          </div>
        </>
      )}
      {/* O MESMO painel da aba Templates, não um parecido: a prévia da mensagem já
          existe, é a que o time reconhece, e mantê-la única significa que melhorar a
          bolha num lugar melhora nos dois. Fica FORA do `cadencia &&` acima para não
          desmontar junto ao trocar de cadência com a prévia aberta. */}
      <TemplateDetailSheet template={previa} onClose={() => setPreviaDe(null)} />
    </>
  );
}

/**
 * A faixa da definição — agora com DOIS motores.
 *
 * O seletor só aparece quando o backend manda o bloco `joao`: CRM e FastAPI sobem
 * separados, e um frontend novo contra um backend antigo tem de continuar mostrando a
 * esteira da ValerIA, que é o único follow-up que roda em produção hoje.
 */
export function DefinitionStrip({ definition }: { definition: CadenceDefinition | null }) {
  const [motor, setMotor] = useState<"valeria" | "joao">("valeria");

  if (!definition) {
    return (
      <div className="bg-white border border-[#dedbd6] rounded-[8px] p-5">
        <p className="text-[13px] text-[#7b7b78]">Definição da cadência indisponível</p>
      </div>
    );
  }

  const funisJoao = definition.joao?.funis ?? [];
  const temJoao = funisJoao.length > 0;
  const noJoao = temJoao && motor === "joao";

  return (
    <div className="bg-white border border-[#dedbd6] rounded-[8px] p-5">
      {temJoao && (
        <div className="flex gap-2 mb-4" role="group" aria-label="Motor de follow-up">
          {(["valeria", "joao"] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMotor(m)}
              aria-pressed={motor === m}
              className={`px-3 py-1.5 rounded-[4px] text-[13px] border transition-colors ${
                motor === m
                  ? "bg-[#111111] text-white border-[#111111]"
                  : "bg-transparent text-[#7b7b78] border-[#dedbd6] hover:text-[#111111]"
              }`}
            >
              {m === "valeria" ? "Valéria" : "João"}
            </button>
          ))}
        </div>
      )}
      {noJoao ? (
        <JoaoEditor funis={funisJoao} ajustes={definition.joao?.ajustes} />
      ) : (
        <ValeriaStrip definition={definition} />
      )}
    </div>
  );
}

export function FollowupBoard() {
  const router = useRouter();
  const [definition, setDefinition] = useState<CadenceDefinition | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [statusFilter, setStatusFilter] = useState<BoardStatus>("pending");
  const [jobs, setJobs] = useState<BoardRow[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<BoardRow | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  /** Vazio enquanto a definição não chegou — a tabela carrega antes dela, e nesse
   * intervalo a coluna mostra o CÓDIGO do funil em vez do rótulo. */
  const funisJoao = definition?.joao?.funis ?? [];

  const loadSummary = useCallback(() => {
    fetch("/api/followups/summary")
      .then((r) => r.json())
      .then((d) => setSummary(d.error ? null : d))
      .catch(() => setSummary(null));
  }, []);

  const loadJobs = useCallback((status: BoardStatus) => {
    setJobs(null);
    setLoadError(null);
    fetch(`/api/followups?status=${status}&limit=100`)
      .then((r) => r.json())
      .then((d) => {
        if (Array.isArray(d)) setJobs(d);
        else setLoadError(d.error ?? "Resposta inesperada");
      })
      .catch((e) => setLoadError(String(e)));
  }, []);

  useEffect(() => {
    fetch("/api/cadence/definition")
      .then((r) => r.json())
      .then((d) => setDefinition(d.error ? null : d))
      .catch(() => setDefinition(null));
    loadSummary();
  }, [loadSummary]);

  useEffect(() => {
    loadJobs(statusFilter);
  }, [statusFilter, loadJobs]);

  const confirmCancel = async () => {
    if (!cancelTarget) return;
    setCancelling(true);
    try {
      const res = await fetch(`/api/followups/${cancelTarget.id}/cancel`, { method: "POST" });
      const body = await res.json();
      if (!res.ok) {
        setToast(`Não foi possível cancelar: ${body.error ?? res.statusText}`);
      } else {
        setToast("Toque cancelado");
        loadJobs(statusFilter);
        loadSummary();
      }
    } catch (e) {
      setToast(`Erro de rede: ${e}`);
    } finally {
      setCancelling(false);
      setCancelTarget(null);
      setTimeout(() => setToast(null), 6000);
    }
  };

  return (
    <div className="space-y-6">
      <DefinitionStrip definition={definition} />

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 md:gap-4">
        <KpiCard label="Pendentes" value={summary?.pending ?? null} />
        <KpiCard label="Aguardando reabertura" value={summary?.awaiting_reopen ?? null} />
        <KpiCard label="Enviados hoje" value={summary?.sent_today ?? null} />
        <KpiCard label="Enviados (7 dias)" value={summary?.sent_week ?? null} />
      </div>

      <div className="bg-white border border-[#dedbd6] rounded-[8px]">
        <div className="p-4 border-b border-[#dedbd6] flex flex-wrap items-center gap-2">
          {BOARD_STATUSES.map((s) => (
            <button
              key={s}
              onClick={() => setStatusFilter(s)}
              className={`px-3 py-1.5 rounded-[4px] text-[13px] border transition-colors ${
                statusFilter === s
                  ? "bg-[#111111] text-white border-[#111111]"
                  : "bg-transparent text-[#7b7b78] border-[#dedbd6] hover:text-[#111111]"
              }`}
            >
              {STATUS_FILTER_LABELS[s]}
            </button>
          ))}
        </div>

        {loadError && (
          <p className="text-[14px] text-[#c41c1c] p-6">Erro ao carregar: {loadError}</p>
        )}
        {!loadError && jobs === null && (
          <div className="p-6 space-y-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-10 rounded-[4px] animate-pulse bg-[#f0ede8]" />
            ))}
          </div>
        )}
        {!loadError && jobs !== null && jobs.length === 0 && (
          <p className="text-[14px] text-[#7b7b78] p-6 text-center">
            Nenhum toque {STATUS_FILTER_LABELS[statusFilter].toLowerCase()}
          </p>
        )}
        {!loadError && jobs !== null && jobs.length > 0 && (
          <div className="overflow-x-auto">
            {/* `min-w` faz o `overflow-x-auto` de cima virar rolagem DE VERDADE: com
                só `w-full` a tabela nunca passa da largura do container, e a sétima
                coluna seria espremida em vez de rolada — no celular as duas linhas da
                célula nova quebrariam letra a letra. */}
            <table className="w-full min-w-[860px] text-left">
              <thead>
                <tr className="text-[11px] uppercase tracking-[0.6px] text-[#7b7b78] border-b border-[#dedbd6]">
                  <th className="px-4 py-3 font-medium">Lead</th>
                  <th className="px-4 py-3 font-medium">Toque</th>
                  <th className="px-4 py-3 font-medium">Funil / Etapa</th>
                  <th className="px-4 py-3 font-medium">Objetivo</th>
                  <th className="px-4 py-3 font-medium">Situação</th>
                  <th className="px-4 py-3 font-medium">Quando (BRT)</th>
                  <th className="px-4 py-3 font-medium text-right">Ação</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id} className="border-b border-[#f0ede8] last:border-0 hover:bg-[#faf9f6]">
                    <td className="px-4 py-3">
                      <button
                        onClick={() => j.lead_id && router.push(`/conversas?lead_id=${j.lead_id}`)}
                        className="text-[14px] text-[#111111] hover:underline text-left"
                        title="Abrir conversa"
                      >
                        {j.lead_name || j.lead_phone || "—"}
                      </button>
                      {j.lead_name && j.lead_phone && (
                        <p className="text-[12px] text-[#7b7b78]">{j.lead_phone}</p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[14px] text-[#111111]">
                      {touchTypeLabel(j, cadenciaDoJob(definition, j)?.rotulo)}
                    </td>
                    <td className="px-4 py-3">
                      <FunilEtapaCell job={j} funis={funisJoao} />
                    </td>
                    <td className="px-4 py-3 text-[13px] text-[#7b7b78]">{objectiveLabel(j.objetivo)}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex items-center text-[10px] font-medium uppercase tracking-[0.6px] px-2 py-0.5 rounded-[4px] border ${STATUS_BADGE_STYLES[j.status] ?? STATUS_BADGE_STYLES.cancelled}`}
                      >
                        {touchStateLabel(j)}
                      </span>
                      {j.status === "cancelled" && j.cancel_reason && (
                        <p className="text-[11px] text-[#7b7b78] mt-1">{j.cancel_reason}</p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-[13px] text-[#7b7b78]">{formatBRT(displayInstant(j))}</td>
                    <td className="px-4 py-3 text-right">
                      {isCancellable(j) && (
                        <button
                          onClick={() => setCancelTarget(j)}
                          className="text-[13px] text-[#c41c1c] border border-[#c41c1c]/30 px-3 py-1 rounded-[4px] hover:bg-[#c41c1c]/5 transition-colors"
                        >
                          Cancelar
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {cancelTarget && (
        <div className="fixed inset-0 bg-[#111111]/40 z-50 flex items-center justify-center p-4">
          <div className="bg-white border border-[#dedbd6] rounded-[8px] w-full max-w-md p-6">
            <h2 className="text-[16px] font-medium text-[#111111] mb-2">Cancelar toque?</h2>
            <p className="text-[14px] text-[#7b7b78] mb-4">
              {touchTypeLabel(cancelTarget, cadenciaDoJob(definition, cancelTarget)?.rotulo)} de{" "}
              <span className="text-[#111111]">
                {cancelTarget.lead_name || cancelTarget.lead_phone || "lead"}
              </span>{" "}
              agendado para {formatBRT(displayInstant(cancelTarget))} não será enviado. Essa
              ação não pode ser desfeita.
            </p>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setCancelTarget(null)}
                className="bg-transparent text-[#111111] border border-[#111111] px-[14px] py-2 rounded-[4px] text-[14px]"
              >
                Voltar
              </button>
              <button
                onClick={confirmCancel}
                disabled={cancelling}
                className="bg-[#c41c1c] text-white px-[14px] py-2 rounded-[4px] text-[14px] disabled:opacity-50"
              >
                {cancelling ? "Cancelando..." : "Cancelar toque"}
              </button>
            </div>
          </div>
        </div>
      )}

      {toast && (
        <div className="fixed bottom-6 right-6 z-50 bg-[#111111] text-white text-[14px] px-4 py-3 rounded-[6px] shadow-lg flex items-center gap-3">
          <span>{toast}</span>
          <button onClick={() => setToast(null)} className="text-white/60 hover:text-white leading-none text-lg">
            &times;
          </button>
        </div>
      )}
    </div>
  );
}
