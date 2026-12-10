"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import type { TeamUser, Sale } from "@/lib/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { CheckIcon } from "lucide-react";
import { BlingOrderForm } from "@/components/sales/bling-order-form";
import {
  BlingContactResolver,
  type BlingContactCandidate,
} from "@/components/sales/bling-contact-resolver";
import {
  linesFromSaleItems,
  type BlingProduct,
  type OrderPayloadResult,
} from "@/lib/bling-order-state";
import { useBlingStatus } from "@/hooks/use-bling-status";
import { blingGate } from "@/lib/bling-gate";
import { productSummary } from "@/lib/bling";
import { divergenceFrom, type Divergence } from "@/lib/bling-divergence";
import { blingErrorMessage } from "@/lib/bling-error";
import { CONTA_PADRAO } from "@/lib/bling-accounts";
import { JaEraClienteToggle } from "@/components/sales/ja-era-cliente-toggle";
import {
  defaultsDoContato,
  precisaPerguntarJaEraCliente,
  salvarJaEraCliente,
  useLeadCliente,
} from "@/components/sales/lead-cliente";
import { PainelLateral, comNome } from "@/components/sales/painel-lateral";
import { LeadPicker, type LeadEscolhido } from "@/components/sales/lead-picker";
import { ProdutoCatalogoPicker } from "@/components/sales/produto-catalogo-picker";
import { rotuloTipoVenda, tipoDoProduto, type TipoVenda } from "@/lib/sales/tipo-venda";

/**
 * `bling_account` ainda nao esta no tipo `Sale` compartilhado — adiciona-lo
 * pertence a quem mantem `lib/types.ts` (fora do escopo desta task, ver
 * `frontend/src/lib/**` na lista de arquivos vedados). A coluna existe desde a
 * migration da segunda conta e `/api/sales` ja devolve `select("*")`, entao o
 * dado chega no JSON de qualquer forma — esta e so a extensao de tipo local
 * para o TypeScript aceitar a leitura.
 */
type SaleComConta = Sale & { bling_account?: string | null };

/**
 * Deriva a conta travada de uma venda em edicao — extraida para ser testada
 * sem montar o modal inteiro (mesmo padrao de `bling-accounts.ts`).
 *
 * Editar um pedido que ja existe no Bling nao pode trocar de conta: o
 * `bling_order_id` so existe naquele CNPJ, e IDs de contato/produto nao
 * coincidem entre contas (mesma invariante da conversao de orcamento, design
 * secao 7). `bling_account` so falta em vendas de antes da migration da
 * segunda conta — ai cai no fallback de CONTA_PADRAO, o mesmo valor que a
 * migration usou para o backfill dessas linhas.
 */
export function contaTravadaDaVenda(
  venda: SaleComConta | null | undefined,
  isEditing: boolean,
  blingEditable: boolean,
): { valor: string; dica: string } | undefined {
  if (!isEditing || !blingEditable || !venda?.bling_order_id) return undefined;
  return {
    valor: venda.bling_account ?? CONTA_PADRAO,
    dica: `Definido pelo pedido${venda.bling_order_number ? ` #${venda.bling_order_number}` : ""}`,
  };
}

interface LeadDeal {
  id: string;
  title: string;
  pipeline_stages?: { is_protected: boolean } | null;
}

interface Pipeline {
  id: string;
  name: string;
}

interface SaleCreateModalProps {
  leadId?: string;
  pickLead?: boolean;
  lockedDealId?: string;
  lockedDealTitle?: string;
  conversationId?: string | null;
  currentUserEmail?: string;
  editingSale?: Sale | null;
  /**
   * Força o modo Bling, no qual o pedido é montado com itens do catálogo e
   * lançado no ERP em vez de gravar produto em texto livre.
   *
   * **Omitir é o normal:** sem a prop, o modal consulta `/api/bling/status`
   * pelo `useBlingStatus` e decide sozinho. Informar a prop VENCE a consulta —
   * serve para forçar o modo sem depender de rede, não para uso corriqueiro.
   *
   * Cuidado: até 21/08/2026 omitir significava "modo legado", e como nenhum dos
   * quatro chamadores passava a prop, o modo Bling era inalcançável em produção.
   */
  blingEnabled?: boolean;
  /** `condicao_pagamento` do contato no Bling, quando quem abre o modal a conhece. */
  blingCondicaoPagamento?: string | null;
  onClose: () => void;
  onSaved: () => void;
}

interface ContactResolution {
  status: "ambiguous" | "suggested" | "missing";
  reason?: string;
  candidates: BlingContactCandidate[];
}

const fieldLabel = "text-[11px] uppercase tracking-[0.6px] text-[#7b7b78] block mb-1";
const fieldInput =
  "w-full bg-white border border-[#dedbd6] rounded-[4px] px-3 py-2 text-[14px] text-[#111111] focus:border-[#111111] focus:outline-none focus:ring-0";

export function SaleCreateModal({
  leadId: leadIdDaAbertura,
  pickLead,
  lockedDealId,
  lockedDealTitle,
  conversationId: conversaDaAbertura,
  currentUserEmail,
  editingSale,
  blingEnabled,
  blingCondicaoPagamento,
  onClose,
  onSaved,
}: SaleCreateModalProps) {
  const isEditing = !!editingSale;
  // Lead e conversa ficam CONGELADOS no estado de abertura. O painel é
  // não-modal e a conversa por trás pode mudar com ele aberto: sem isto a
  // gravação sairia com o lead de uma conversa e o `conversation_id` de outra.
  const [leadId] = useState(leadIdDaAbertura);
  const [conversationId] = useState(conversaDaAbertura);
  // Editar venda com o Bling ligado agora dá PUT no pedido do ERP (Fase E) —
  // ver `blingMode` abaixo, que também exige que a venda tenha um pedido
  // (`bling_order_id`) para ter o que alterar.
  const blingStatus = useBlingStatus();
  const [skipBling, setSkipBling] = useState(false);
  const gateInputBase = {
    loading: blingStatus.loading,
    error: blingStatus.error,
    // A prop continua existindo e VENCE quando informada: quem quiser forcar o
    // modo (teste, chamador especifico) nao passa a depender de rede.
    enabled: blingEnabled ?? blingStatus.enabled,
    isEditing,
  };
  const gate = blingGate({ ...gateInputBase, skipBling });
  // Gate hipotetico ignorando a escolha do vendedor: e ele que diz se a
  // escapatoria faz sentido nesta tela. Sem isto, marcar a caixa faria o proprio
  // `gate` virar "legacy" e a caixa sumiria da tela ao ser marcada.
  const gateSemSkip = blingGate({ ...gateInputBase, skipBling: false });
  // Editar exige mais que o Bling estar ligado: só faz sentido dar PUT numa
  // venda que já tem pedido no ERP. Vendas de antes desta integração (ou
  // registradas em modo legado) não têm `bling_order_id` — continuam editando
  // local mesmo com o Bling ligado, porque não há pedido para alterar.
  const blingEditable = !isEditing || !!editingSale?.bling_order_id;
  // So na CRIACAO. Ao editar uma venda que ja tem pedido no Bling, a alteracao
  // precisa passar por PUT no ERP (Fase E) ou ser marcada como divergente —
  // deixar escapar aqui gravaria a divergencia em silencio, que e o defeito que
  // `bling_divergent` foi criado para tornar visivel.
  const podeEscaparDoBling =
    !isEditing && blingEditable && (gateSemSkip.mode === "bling" || gateSemSkip.mode === "error");
  const blingMode = gate.mode === "bling" && blingEditable;
  // Layout: `loading` ainda nao sabe o modo, mas abrir pequeno e pular para
  // grande quando o status chega e pior do que abrir grande. Tratar loading
  // como Bling aqui evita o salto de tamanho.
  const blingLayout = (gate.mode === "bling" || gate.mode === "loading") && blingEditable;

  // ── conta Bling ──────────────────────────────────────────────────────────
  // Fonte da verdade da conta selecionada mora AQUI (nao em BlingOrderForm):
  // este modal tambem fala com o Bling por fora dele (POST/PUT do pedido,
  // BlingContactResolver), entao precisa saber a conta atual sem depender de
  // ler de volta um estado interno do filho.
  const [conta, setConta] = useState<string | null>(null);
  const contaTravada = contaTravadaDaVenda(
    editingSale as SaleComConta | null | undefined,
    isEditing,
    blingEditable,
  );

  const [selectedLeadId, setSelectedLeadId] = useState(
    editingSale?.lead_id ?? leadId ?? ""
  );
  const [product, setProduct] = useState(editingSale?.product ?? "");
  // S3a (K4, K5): na venda manual o produto vem do catálogo (o id vai junto) e o tipo, kit ou
  // pedido, sai dele. `tipoEscolhido` é só a correção explícita do vendedor; sem ela vale o
  // tipo do produto e, na edição, o que a venda já tem.
  const [produtoEscolhido, setProdutoEscolhido] = useState<BlingProduct | null>(null);
  const [tipoEscolhido, setTipoEscolhido] = useState<TipoVenda | null>(null);
  const tipoGravado: TipoVenda | null = editingSale?.tipo ?? null;
  const tipoDaVenda: TipoVenda | null =
    tipoEscolhido ?? tipoDoProduto(produtoEscolhido?.id) ?? tipoGravado;
  const [value, setValue] = useState(
    editingSale ? String(editingSale.value) : ""
  );
  const [soldAt, setSoldAt] = useState(
    (editingSale?.sold_at ?? new Date().toISOString()).slice(0, 10)
  );
  // `soldBy` e derivado, nao estado puro: e a escolha explicita do vendedor
  // OU, enquanto ninguem escolheu, o usuario logado. Guardar so a escolha
  // resolve a corrida de graca — `currentUserEmail` chega de forma assincrona
  // (useCurrentUserEmail), e com estado puro o valor inicial "" ficaria
  // congelado, gravando sold_by = NULL. Derivando, o e-mail entra sozinho
  // assim que chega, e a escolha manual no dropdown sempre vence.
  const [soldByEscolhido, setSoldBy] = useState<string | null>(
    editingSale?.sold_by ?? null
  );
  const soldBy = soldByEscolhido ?? currentUserEmail ?? "";

  const [dealId, setDealId] = useState(lockedDealId ?? "");
  const [creatingDeal, setCreatingDeal] = useState(false);
  const [newDealTitle, setNewDealTitle] = useState("");
  const [newDealPipeline, setNewDealPipeline] = useState("");
  const [notes, setNotes] = useState(editingSale?.notes ?? "");

  // Lead escolhido no seletor (modo `pickLead`) — o objeto inteiro, para o
  // rótulo do gatilho e como reserva do pré-preenchimento.
  const [leadEscolhido, setLeadEscolhido] = useState<LeadEscolhido | null>(null);

  const [users, setUsers] = useState<TeamUser[]>([]);
  const [deals, setDeals] = useState<LeadDeal[]>([]);
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // ── modo Bling ───────────────────────────────────────────────────────────
  const [orderResult, setOrderResult] = useState<OrderPayloadResult | null>(null);
  const [resolution, setResolution] = useState<ContactResolution | null>(null);
  const [sucesso, setSucesso] = useState<{ titulo: string; detalhe: string } | null>(
    null
  );
  // Deal criado inline numa tentativa anterior: sem guardar o id, cada retentativa
  // depois do 409 criaria um deal novo para a mesma venda.
  const [createdDealId, setCreatedDealId] = useState<string | null>(null);
  const orderPayloadRef = useRef<Record<string, unknown> | null>(null);

  // ── edição em modo Bling (PUT no pedido) ────────────────────────────────
  // 422: o Bling recusou a alteração. Fica pendente até o vendedor decidir —
  // "Salvar só no CRM" marca divergência; cancelar mantém o pedido como está
  // nos dois lados.
  const [pendingBlingUpdate, setPendingBlingUpdate] = useState<{
    message: string;
    payload: OrderPayloadResult["payload"];
    total: number;
  } | null>(null);

  // ── lead e "Já é cliente?" ───────────────────────────────────────────────
  // Cadastro do lead POR ID — vale para qualquer porta de entrada (conversa,
  // card, painel de vendas). Antes vinha da lista do `pickLead`, vazia quando o
  // modal era aberto pela conversa, e o vendedor redigitava tudo no cadastro
  // do Bling (call de 01/10).
  const resolvedLeadId = selectedLeadId || leadId || "";
  const {
    lead: leadCliente,
    carregando: carregandoLead,
    erro: erroLead,
    atualizar: atualizarLeadCliente,
  } = useLeadCliente(isEditing ? null : resolvedLeadId);
  // Sem o lead carregado não se sabe se "Já é cliente?" é obrigatório: salvar
  // antes disso registraria a venda sem a pergunta.
  const leadPendente = !isEditing && !!resolvedLeadId && (carregandoLead || !!erroLead);
  // Obrigatório só quando o banco não sabe (decisão de 06/10: automático
  // quando há evidência, o vendedor responde só na dúvida). Edição não pergunta.
  const perguntarCliente = !isEditing && precisaPerguntarJaEraCliente(leadCliente);
  const [respostaCliente, setRespostaCliente] = useState<boolean | null>(null);
  const faltaRespostaCliente = perguntarCliente && respostaCliente === null;

  /**
   * Grava a resposta no lead ANTES da venda: o trigger do banco só marca
   * "auto" em lead ainda nulo, então a resposta do vendedor precisa chegar
   * primeiro para não ser atropelada. `false` = falhou, não registrar a venda.
   */
  async function gravarRespostaCliente(): Promise<boolean> {
    if (!perguntarCliente) return true;
    if (respostaCliente === null) {
      setError("Responda “Já é cliente?” para registrar a venda");
      return false;
    }
    setSaving(true);
    setError(null);
    try {
      await salvarJaEraCliente(resolvedLeadId, respostaCliente, currentUserEmail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erro ao salvar “Já é cliente?”");
      setSaving(false);
      return false;
    }
    atualizarLeadCliente({ ja_era_cliente: respostaCliente, ja_era_cliente_fonte: "vendedor" });
    return true;
  }

  // ── initial data fetches ─────────────────────────────────────────────────
  useEffect(() => {
    fetch("/api/users")
      .then((r) => r.json())
      .then((d) => setUsers(Array.isArray(d) ? d : []));

    if (!isEditing && !lockedDealId) {
      fetch("/api/pipelines")
        .then((r) => r.json())
        .then((d) => setPipelines(Array.isArray(d) ? d : []));
    }
  }, [isEditing, lockedDealId]);

  // ── fetch deals when selectedLeadId changes ──────────────────────────────
  useEffect(() => {
    if (isEditing || lockedDealId || !selectedLeadId) return;
    fetch(`/api/leads/${selectedLeadId}/deals`)
      .then((r) => r.json())
      .then((d) =>
        setDeals(
          (Array.isArray(d) ? d : []).filter(
            (x: LeadDeal) => !x.pipeline_stages?.is_protected
          )
        )
      );
  }, [selectedLeadId, isEditing, lockedDealId]);

  // ── pedido no Bling ──────────────────────────────────────────────────────
  /**
   * Posta em `/api/bling/orders` e trata os quatro desfechos do contrato:
   * 201 criado, 202 na fila, 409 contato não resolvido, 422 recusa do Bling.
   */
  const postBlingOrder = useCallback(
    async (payload: Record<string, unknown>) => {
      orderPayloadRef.current = payload;
      setSaving(true);
      setError(null);

      const res = await fetch("/api/bling/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).catch(() => null);
      const body: Record<string, unknown> = res
        ? await res.json().catch(() => ({}))
        : {};
      setSaving(false);

      if (!res) {
        setError("Não foi possível falar com o servidor. Tente de novo.");
        return;
      }

      if (res.status === 201) {
        const numero = body.bling_order_number ?? body.bling_order_id;
        setResolution(null);
        // `onSaved` fica para o "Concluir": nos chamadores ele desmonta o modal,
        // e o número do pedido sumiria antes de o vendedor conseguir lê-lo.
        setSucesso({
          titulo: `Pedido #${numero} criado no Bling`,
          detalhe: "A venda também já está registrada no CRM.",
        });
        return;
      }

      if (res.status === 202) {
        setResolution(null);
        setSucesso({
          titulo: "Venda registrada",
          detalhe:
            "O pedido está sendo enviado ao Bling e aparece por lá assim que o ERP responder.",
        });
        return;
      }

      if (res.status === 409) {
        // O backend não chuta o contato: quem decide é o vendedor. Nada foi
        // criado — nem contato, nem venda —, então o formulário segue montado.
        const status = body.status;
        setResolution({
          status:
            status === "ambiguous" || status === "suggested" ? status : "missing",
          reason: typeof body.reason === "string" ? body.reason : undefined,
          candidates: Array.isArray(body.candidates)
            ? (body.candidates as BlingContactCandidate[])
            : [],
        });
        return;
      }

      if (res.status === 422) {
        // Motivo do Bling campo a campo (`fields`) ou, sem ele, a mensagem
        // original — é ela que diz o que corrigir.
        setError(blingErrorMessage(body, "O Bling recusou o pedido."));
        return;
      }

      setError(
        (body.message as string) ??
          (body.error as string) ??
          "Erro ao lançar o pedido no Bling"
      );
    },
    []
  );

  const retryAfterContact = useCallback(() => {
    setResolution(null);
    if (orderPayloadRef.current) void postBlingOrder(orderPayloadRef.current);
  }, [postBlingOrder]);

  /**
   * PATCH local que fecha a edição em modo Bling, tanto no caminho feliz (200,
   * sem divergência) quanto na decisão de "salvar só no CRM" (422, marcando
   * divergência). `product`/`value` vêm dos itens do pedido, não dos campos de
   * texto livre — esses ficam escondidos enquanto `blingMode` está ativo.
   */
  const saveLocalAfterBlingPut = useCallback(
    async (
      payload: OrderPayloadResult["payload"],
      total: number,
      divergencia: { bling_divergent: boolean; bling_divergence: Divergence | null }
    ) => {
      setSaving(true);
      setError(null);
      const res = await fetch(`/api/sales/${editingSale!.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product: productSummary(payload.items),
          value: total,
          sold_at: new Date(soldAt + "T12:00:00").toISOString(),
          // O dropdown não oferece mais "__none__" (removido — venda sem
          // vendedor não tem motivo legítimo neste modal), mas a checagem
          // sobrevive: vendas antigas em edição podem ter esse valor gravado
          // de quando a opção existia, e ela também cobre `soldBy` vazio.
          sold_by: soldBy && soldBy !== "__none__" ? soldBy : null,
          notes: notes.trim() || null,
          // Frete gravado na venda para a próxima edição nascer com ele — sem
          // isso, reabrir e salvar mandaria frete zero no PUT e apagaria o
          // frete do pedido no Bling. `value` (acima) já inclui o frete.
          freight: payload.freight,
          freight_mode: payload.freight_mode,
          ...divergencia,
        }),
      });
      setSaving(false);
      if (!res.ok) {
        const msg = res.headers.get("content-type")?.includes("json")
          ? (await res.json().catch(() => ({}))).error
          : null;
        setError(msg ?? "Erro ao salvar venda");
        return;
      }
      onSaved();
      onClose();
    },
    [editingSale, soldAt, soldBy, notes, onSaved, onClose]
  );

  /**
   * PUT em `/api/bling/orders/{bling_order_id}` e trata os quatro desfechos:
   * 200 alterado (grava local, limpa divergência), 202 erro transitório (não
   * salva nada — é retentativa, não recusa), 409 contato não resolvido, 422
   * recusa de validação (fica pendente até o vendedor decidir).
   */
  const putBlingOrder = useCallback(
    async (payload: OrderPayloadResult["payload"], total: number) => {
      setSaving(true);
      setError(null);

      const orderId = editingSale?.bling_order_id;
      // A conta de um pedido que ja existe e fixa (`contaTravada` acima nunca
      // deixa o vendedor trocar) — manda mesmo assim, pelo mesmo motivo do
      // `update_quote_endpoint`: o backend e livre para ignorar e derivar da
      // propria linha, mas o corpo nao pode ficar OMISSO por acidente.
      const res = await fetch(`/api/bling/orders/${orderId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...payload, account: conta ?? undefined }),
      }).catch(() => null);
      const body: Record<string, unknown> = res
        ? await res.json().catch(() => ({}))
        : {};
      setSaving(false);

      if (!res) {
        setError("Não foi possível falar com o servidor. Tente de novo.");
        return;
      }

      if (res.status === 200) {
        await saveLocalAfterBlingPut(payload, total, {
          bling_divergent: false,
          bling_divergence: null,
        });
        return;
      }

      if (res.status === 202) {
        // Erro TRANSITÓRIO: não é recusa, é retentativa. Não salva nada local
        // e não marca divergência — confundir os dois viraria ruído permanente.
        setError(
          "Bling indisponível no momento. Tente salvar de novo em instantes."
        );
        return;
      }

      if (res.status === 422) {
        // Mensagem original do Bling — é ela que diz por que recusou.
        const message = blingErrorMessage(body, "O Bling recusou a alteração.");
        setPendingBlingUpdate({ message, payload, total });
        return;
      }

      if (res.status === 409) {
        setError(
          (body.reason as string) ??
            "Não foi possível confirmar o contato vinculado no Bling."
        );
        return;
      }

      setError(
        (body.message as string) ??
          (body.error as string) ??
          "Erro ao atualizar o pedido no Bling"
      );
    },
    [editingSale, conta, saveLocalAfterBlingPut]
  );

  /** "Salvar só no CRM" após o Bling recusar (422): grava local e marca divergência. */
  const confirmSaveLocalOnly = useCallback(async () => {
    if (!pendingBlingUpdate) return;
    const { payload, total } = pendingBlingUpdate;
    const divergencia = divergenceFrom(
      {
        value: editingSale!.value,
        product: editingSale!.product,
        notes: editingSale!.notes,
      },
      { value: total, product: productSummary(payload.items), notes: notes.trim() || null },
      new Date().toISOString()
    );
    setPendingBlingUpdate(null);
    await saveLocalAfterBlingPut(payload, total, {
      bling_divergent: true,
      bling_divergence: divergencia,
    });
  }, [pendingBlingUpdate, editingSale, notes, saveLocalAfterBlingPut]);

  // ── submit ───────────────────────────────────────────────────────────────
  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (resolution || sucesso || pendingBlingUpdate) return;
    if (!blingMode && !isEditing && !produtoEscolhido) {
      setError("Escolha o produto no catálogo");
      return;
    }
    if (!blingMode && (!product.trim() || !value)) {
      setError("Produto e valor são obrigatórios");
      return;
    }

    if (isEditing) {
      // Bling ligado e venda com pedido no ERP: a edição vira PUT no pedido,
      // não PATCH direto — o Bling precisa aceitar a mudança primeiro.
      if (blingMode) {
        if (!orderResult?.valid) {
          setError(
            "Escolha ao menos um produto com quantidade e a forma de pagamento"
          );
          return;
        }
        await putBlingOrder(orderResult.payload, orderResult.total);
        return;
      }

      setSaving(true);
      setError(null);
      const res = await fetch(`/api/sales/${editingSale!.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          product: product.trim(),
          value: parseFloat(value),
          sold_at: new Date(soldAt + "T12:00:00").toISOString(),
          sold_by: soldBy && soldBy !== "__none__" ? soldBy : null,
          notes: notes.trim() || null,
          // Só vai quando o vendedor mexeu: a rota grava como correção dele (K5).
          ...(tipoEscolhido && tipoEscolhido !== tipoGravado ? { tipo: tipoEscolhido } : {}),
        }),
      });
      if (!res.ok) {
        const msg = res.headers.get("content-type")?.includes("json")
          ? (await res.json().catch(() => ({}))).error
          : null;
        setError(msg ?? "Erro ao salvar venda");
        setSaving(false);
        return;
      }
      onSaved();
      onClose();
      return;
    }

    if (!selectedLeadId) {
      setError("Selecione o lead");
      return;
    }

    const linkExisting = !!dealId && !creatingDeal;
    const linkNew =
      creatingDeal && !!newDealTitle.trim() && !!newDealPipeline;

    if (!lockedDealId && !linkExisting && !linkNew) {
      setError("Vincule a um deal existente ou crie um novo deal");
      return;
    }

    if (blingMode) {
      if (!orderResult?.valid) {
        setError(
          "Escolha ao menos um produto com quantidade e a forma de pagamento"
        );
        return;
      }
      if (!(await gravarRespostaCliente())) return;

      // `/api/bling/orders` recebe `deal_id` pronto — o deal inline é criado
      // antes, e o id fica guardado para a retentativa não criar um segundo.
      let deal: string | null = lockedDealId ?? (linkExisting ? dealId : createdDealId);
      if (!deal && linkNew) {
        setSaving(true);
        setError(null);
        const criado = await fetch("/api/deals", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            lead_id: selectedLeadId,
            title: newDealTitle.trim(),
            pipeline_id: newDealPipeline,
          }),
        }).catch(() => null);
        const corpo = criado ? await criado.json().catch(() => ({})) : {};
        if (!criado?.ok || !corpo?.id) {
          setError(corpo?.error ?? "Não foi possível criar o deal");
          setSaving(false);
          return;
        }
        deal = corpo.id as string;
        setCreatedDealId(deal);
      }

      // `conversation_id` não passa pelo `buildOrderPayload` (é do modal, não do
      // pedido), mas é a rastreabilidade que o caminho não-Bling já grava: quem
      // registra a venda a partir do chat vê a venda ligada ao atendimento que a
      // gerou. A retentativa pós-409 reenvia o payload inteiro, então herda o campo.
      //
      // `account` idem: ausente do `OrderPayloadResult` (e logica de
      // `bling-order-state.ts`, fora do escopo desta task) — `undefined` quando
      // `conta` ainda nao resolveu (zero contas conectadas) some do JSON e o
      // backend cai no proprio default, igual ao comportamento de antes desta
      // funcionalidade existir.
      await postBlingOrder({
        ...orderResult.payload,
        deal_id: deal ?? null,
        conversation_id: conversationId || null,
        account: conta ?? undefined,
      });
      return;
    }

    if (!(await gravarRespostaCliente())) return;

    setSaving(true);
    setError(null);

    const payload: Record<string, unknown> = {
      lead_id: selectedLeadId,
      conversation_id: conversationId || null,
      product: product.trim(),
      value: parseFloat(value),
      sold_at: new Date(soldAt + "T12:00:00").toISOString(),
      sold_by: soldBy && soldBy !== "__none__" ? soldBy : null,
      notes: notes.trim() || null,
      bling_product_id: produtoEscolhido?.id ?? null,
      tipo: tipoDaVenda,
    };

    if (lockedDealId) {
      payload.deal_id = lockedDealId;
    } else if (linkExisting) {
      payload.deal_id = dealId;
    } else {
      payload.new_deal = {
        title: newDealTitle.trim(),
        pipeline_id: newDealPipeline,
      };
    }

    const res = await fetch("/api/sales", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const msg = res.headers.get("content-type")?.includes("json")
        ? (await res.json().catch(() => ({}))).error
        : null;
      setError(msg ?? "Erro ao salvar venda");
      setSaving(false);
      return;
    }
    onSaved();
    onClose();
  }

  // ── helpers ───────────────────────────────────────────────────────────────

  /** Fecha avisando o chamador quando o pedido já foi lançado (recarrega a lista). */
  function fecharModal() {
    if (sucesso) onSaved();
    onClose();
  }

  return (
    // Painel lateral sem overlay (call de 01/10): o `Dialog` borrava e
    // bloqueava a conversa, e o vendedor fechava o pedido para copiar um dado
    // do chat. O corpo é o único trecho que rola; header e ações ficam presos.
    <PainelLateral
      titulo={
        isEditing
          ? "Editar Venda"
          : comNome("Registrar venda", leadCliente?.name ?? leadEscolhido?.name)
      }
      largura={blingLayout ? "lg" : "md"}
      onFechar={fecharModal}
    >

        {/* Form — fica montado (só escondido) enquanto o resolvedor de contato
            aparece, senão o vendedor perderia o pedido inteiro que já digitou. */}
        <form
          onSubmit={handleSubmit}
          className={
            resolution || sucesso || pendingBlingUpdate
              ? "hidden"
              : "flex min-h-0 flex-1 flex-col"
          }
        >
          {/* Corpo rolável. `min-h-0` é obrigatório: item de flex nasce com
              `min-height: auto`, que se recusa a encolher abaixo do conteúdo e
              anularia o `overflow-y-auto` — o teto do modal vazaria de novo. */}
          <div className="min-h-0 flex-1 overflow-y-auto p-5 space-y-4">

            {/* Seletor de lead — busca no servidor (só no modo pickLead, criando) */}
            {pickLead && !isEditing && (
              <div>
                <label className={fieldLabel}>Lead *</label>
                <LeadPicker
                  selecionado={leadEscolhido}
                  onEscolher={(l) => {
                    setSelectedLeadId(l.id);
                    setLeadEscolhido(l);
                    setRespostaCliente(null);
                    setDealId("");
                    setCreatingDeal(false);
                    setNewDealTitle("");
                    setNewDealPipeline("");
                  }}
                />
              </div>
            )}

            {perguntarCliente && (
              <div className="p-3 bg-[#faf9f6] border border-[#dedbd6] rounded-[4px] space-y-1">
                <JaEraClienteToggle
                  obrigatorio
                  valor={respostaCliente}
                  onEscolher={setRespostaCliente}
                />
                <p className="text-[11px] text-[#7b7b78]">
                  O sistema não sabe se este lead já comprava antes de chegar. A
                  resposta fica gravada no lead.
                </p>
              </div>
            )}

            {/* Itens do Bling — substituem produto em texto livre e valor único.
                Sem `blingEditable` (edição de venda sem pedido no ERP) nem vale
                esperar o status carregar: o resultado nunca muda essa venda para
                modo Bling, então mostrar o formulário legado direto evita um
                "verificando conexão" que não leva a lugar nenhum. */}
            {podeEscaparDoBling && (
              <label className="flex items-start gap-2 px-1 py-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={skipBling}
                  onChange={(e) => setSkipBling(e.target.checked)}
                  className="mt-[3px] h-[14px] w-[14px] accent-[#111111]"
                />
                <span className="text-[13px] leading-[1.4] text-[#111111]">
                  Registrar sem enviar ao Bling
                  <span className="block text-[12px] text-[#7b7b78]">
                    Use para pedidos que já foram lançados na outra empresa. A venda
                    entra no CRM e nenhum pedido é criado no Bling.
                  </span>
                </span>
              </label>
            )}

            {gate.mode === "loading" && blingEditable ? (
              <div className="px-5 py-8 text-center text-[13px] text-[#7b7b78]">
                Verificando conexão com o Bling…
              </div>
            ) : blingMode ? (
              <BlingOrderForm
                meta={{
                  leadId: resolvedLeadId,
                  dealId: lockedDealId ?? (dealId || null),
                  soldAt,
                  soldBy: soldBy && soldBy !== "__none__" ? soldBy : null,
                  notes: notes.trim(),
                }}
                condicaoPagamento={blingCondicaoPagamento}
                initialLines={
                  isEditing ? linesFromSaleItems(editingSale?.sale_items) : undefined
                }
                showFreight
                // Mesmo motivo de `initialLines`: o PUT manda o que estiver no
                // formulário, então a edição precisa nascer com o frete gravado.
                initialFreight={isEditing ? (editingSale?.freight ?? 0) : undefined}
                initialFreightMode={
                  isEditing ? (editingSale?.freight_mode ?? null) : undefined
                }
                onChange={setOrderResult}
                conta={{
                  contas: blingStatus.accounts,
                  skipBling,
                  travada: contaTravada,
                  onChange: setConta,
                }}
              />
            ) : (
              <>
                {/* Product */}
                {isEditing ? (
                  <div>
                    <label className={fieldLabel}>Produto / Serviço *</label>
                    <Input
                      type="text"
                      value={product}
                      onChange={(e) => setProduct(e.target.value)}
                      className={fieldInput}
                      required
                    />
                  </div>
                ) : (
                  <div>
                    <label className={fieldLabel}>Produto do catálogo *</label>
                    <ProdutoCatalogoPicker
                      selecionado={produtoEscolhido}
                      contas={blingStatus.accounts.map((c) => c.account)}
                      onEscolher={(p) => {
                        setProdutoEscolhido(p);
                        setProduct(p.nome);
                        setTipoEscolhido(null);
                        if (!value && p.preco != null) setValue(String(p.preco));
                        setError(null);
                      }}
                    />
                  </div>
                )}

                {/* Tipo da venda (K5): sai do produto; o vendedor pode corrigir. */}
                <fieldset>
                  <legend className={fieldLabel}>Tipo da venda</legend>
                  <div className="flex gap-4">
                    {(["kit", "pedido"] as const).map((t) => (
                      <label key={t} className="flex items-center gap-1.5 text-[14px] text-[#111111] cursor-pointer">
                        <input
                          type="radio"
                          name="tipo-da-venda"
                          checked={tipoDaVenda === t}
                          onChange={() => setTipoEscolhido(t)}
                          className="h-[14px] w-[14px] accent-[#111111]"
                        />
                        {rotuloTipoVenda(t)}
                      </label>
                    ))}
                  </div>
                  {tipoDaVenda === "kit" && !isEditing && (
                    <p className="text-[11px] text-[#7b7b78] mt-1">
                      Venda de kit não fecha o card como Ganho: o lead vai para o funil de
                      Degustação.
                    </p>
                  )}
                  {tipoDaVenda === null && isEditing && (
                    <p className="text-[11px] text-[#7b7b78] mt-1">
                      Venda ainda não classificada. Marque se foi kit degustação ou pedido.
                    </p>
                  )}
                </fieldset>

                {/* Value */}
                <div>
                  <label className={fieldLabel}>Valor (R$) *</label>
                  <Input
                    type="number"
                    value={value}
                    onChange={(e) => setValue(e.target.value)}
                    placeholder="0,00"
                    min="0"
                    step="0.01"
                    className={fieldInput}
                    required
                  />
                </div>
              </>
            )}

            {/* Sale date */}
            <div>
              <label className={fieldLabel}>Data da Venda</label>
              <Input
                type="date"
                value={soldAt}
                onChange={(e) => setSoldAt(e.target.value)}
                className={fieldInput}
              />
            </div>

            {/* Sold by */}
            <div>
              <label className={fieldLabel}>Vendedor</label>
              <Select value={soldBy || undefined} onValueChange={setSoldBy}>
                <SelectTrigger className="w-full h-[37px] bg-white border border-[#dedbd6] rounded-[4px] px-3 text-[14px] text-[#111111] focus:border-[#111111] focus:ring-0">
                  <SelectValue placeholder="Nenhum" />
                </SelectTrigger>
                <SelectContent position="popper">
                  {users.map((u) => (
                    <SelectItem key={u.id} value={u.email}>
                      {u.name || u.email}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Deal block — hidden in edit mode */}
            {!isEditing && (
              <div>
                <label className={fieldLabel}>Deal{!lockedDealId ? " *" : ""}</label>

                {/* Locked deal — read-only */}
                {lockedDealId ? (
                  <div className="w-full bg-[#faf9f6] border border-[#dedbd6] rounded-[4px] px-3 py-2 text-[14px] text-[#111111]">
                    {lockedDealTitle ?? lockedDealId}
                  </div>
                ) : (
                  <>
                    {/* Existing deal selector (when not creating a new one) */}
                    {!creatingDeal && (
                      <>
                        <Select
                          value={dealId || undefined}
                          onValueChange={(v) => {
                            if (v === "__new__") {
                              setDealId("");
                              setCreatingDeal(true);
                            } else {
                              setDealId(v);
                            }
                          }}
                        >
                          <SelectTrigger className="w-full h-[37px] bg-white border border-[#dedbd6] rounded-[4px] px-3 text-[14px] text-[#111111] focus:border-[#111111] focus:ring-0">
                            <SelectValue placeholder="Selecione ou crie um deal" />
                          </SelectTrigger>
                          <SelectContent position="popper">
                            {deals.map((d) => (
                              <SelectItem key={d.id} value={d.id}>
                                {d.title}
                              </SelectItem>
                            ))}
                            <SelectItem value="__new__">
                              + Criar novo deal
                            </SelectItem>
                          </SelectContent>
                        </Select>
                        {dealId && dealId !== "__new__" && (
                          <p className="text-[11px] text-[#7b7b78] mt-1">
                            O deal será movido para Fechado Ganho automaticamente.
                          </p>
                        )}
                      </>
                    )}

                    {/* Inline new deal form */}
                    {creatingDeal && (
                      <div className="space-y-3 mt-1 p-3 bg-[#faf9f6] border border-[#dedbd6] rounded-[4px]">
                        <div>
                          <label className={fieldLabel}>Título do Deal *</label>
                          <Input
                            type="text"
                            value={newDealTitle}
                            onChange={(e) => setNewDealTitle(e.target.value)}
                            placeholder="Ex: Proposta Café 5kg"
                            className={fieldInput}
                          />
                        </div>
                        <div>
                          <label className={fieldLabel}>Funil *</label>
                          <Select
                            value={newDealPipeline || undefined}
                            onValueChange={setNewDealPipeline}
                          >
                            <SelectTrigger className="w-full h-[37px] bg-white border border-[#dedbd6] rounded-[4px] px-3 text-[14px] text-[#111111] focus:border-[#111111] focus:ring-0">
                              <SelectValue placeholder="Selecione o funil" />
                            </SelectTrigger>
                            <SelectContent position="popper">
                              {pipelines.map((p) => (
                                <SelectItem key={p.id} value={p.id}>
                                  {p.name}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            setCreatingDeal(false);
                            setNewDealTitle("");
                            setNewDealPipeline("");
                          }}
                          className="text-[12px] text-[#7b7b78] hover:text-[#111111] transition-colors underline underline-offset-2"
                        >
                          Cancelar novo deal
                        </button>
                      </div>
                    )}
                  </>
                )}
              </div>
            )}

            {/* Notes */}
            <div>
              <label className={fieldLabel}>Observação</label>
              <Textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                rows={2}
                placeholder="Observações opcionais"
                className="w-full bg-white border border-[#dedbd6] rounded-[4px] px-3 py-2 text-[14px] text-[#111111] focus:border-[#111111] focus:outline-none focus:ring-0 resize-none min-h-0"
              />
            </div>

          </div>

          {/* Ações fixas, fora do scroll: com o corpo rolando, deixar o botão no
              fim da lista obrigaria a rolar até embaixo para salvar. Os avisos
              vêm junto porque erro de submit precisa aparecer onde o vendedor
              está olhando — no botão — e não no ponto do formulário onde ele
              tiver parado a rolagem. */}
          <div className="shrink-0 border-t border-[#dedbd6] px-5 py-4 space-y-2">
            {/* Error */}
            {error && (
              <p className="text-[12px] text-red-600 whitespace-pre-line">{error}</p>
            )}

            {/* Por que o botão está desabilitado */}
            {blingMode && !error && !orderResult?.valid && (
              <p className="text-[11px] text-[#7b7b78]">
                Escolha ao menos um produto com quantidade e a forma de pagamento
                para lançar o pedido.
              </p>
            )}

            {erroLead && !isEditing && (
              <p className="text-[12px] text-red-600">
                Não foi possível carregar o lead ({erroLead}). Feche o painel e
                abra de novo.
              </p>
            )}

            {faltaRespostaCliente && !error && (
              <p className="text-[11px] text-[#7b7b78]">
                Responda “Já é cliente?” para registrar a venda.
              </p>
            )}

            {gate.message && (
              <p className="text-[12px] text-red-600">{gate.message}</p>
            )}

            {/* Actions */}
            <div className="flex gap-2">
              <button
                type="button"
                onClick={onClose}
                className="flex-1 py-2 text-[13px] text-[#7b7b78] border border-[#dedbd6] rounded-[4px] hover:bg-[#faf9f6] transition-colors"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={
                  saving ||
                  !gate.canSubmit ||
                  (blingMode && !orderResult?.valid) ||
                  faltaRespostaCliente ||
                  leadPendente
                }
                className="flex-1 py-2 text-[13px] font-medium text-white rounded-[4px] transition-colors bg-[#1f9d57] hover:bg-[#1b8a4c] disabled:bg-[#7b7b78]"
              >
                {saving
                  ? "Salvando..."
                  : isEditing
                    ? "Salvar"
                    : blingMode
                      ? "Lançar pedido no Bling"
                      : "Registrar Venda"}
              </button>
            </div>
          </div>
        </form>

        {/* 409 — o vendedor decide qual é o cliente no Bling.
            Este painel e os dois abaixo substituem o formulário dentro da mesma
            coluna com teto de altura, então cada um precisa rolar por si: a
            lista de candidatos do resolvedor passa fácil da altura do modal. */}
        {resolution && (
          <div className="min-h-0 overflow-y-auto p-5">
            <BlingContactResolver
              leadId={resolvedLeadId}
              status={resolution.status}
              reason={resolution.reason}
              candidates={resolution.candidates}
              defaults={defaultsDoContato(leadCliente ?? leadEscolhido)}
              // Fallback para CONTA_PADRAO so e alcancado com zero contas
              // conectadas (`conta` nunca resolveu) — mesmo comportamento de
              // antes desta funcionalidade existir, nunca pior.
              conta={conta ?? CONTA_PADRAO}
              onResolved={retryAfterContact}
              onCancel={() => setResolution(null)}
            />
          </div>
        )}

        {/* 201/202 — o número do pedido é a informação que o vendedor procura */}
        {sucesso && (
          <div className="min-h-0 overflow-y-auto p-5 text-center space-y-3">
            <div className="mx-auto w-10 h-10 rounded-full bg-[#1f9d57]/10 flex items-center justify-center">
              <CheckIcon className="size-5 text-[#1f9d57]" />
            </div>
            <p className="text-[15px] text-[#111111]">{sucesso.titulo}</p>
            <p className="text-[12px] text-[#7b7b78]">{sucesso.detalhe}</p>
            <button
              type="button"
              onClick={fecharModal}
              className="w-full py-2 text-[13px] font-medium text-white rounded-[4px] bg-[#1f9d57] hover:bg-[#1b8a4c] transition-colors"
            >
              Concluir
            </button>
          </div>
        )}

        {/* 422 na edição — o Bling recusou a alteração (pedido já faturado,
            tipicamente); o vendedor decide se a mudança vale só no CRM. */}
        {pendingBlingUpdate && (
          <div className="min-h-0 overflow-y-auto p-5 space-y-3">
            <p className="text-[13px] text-[#111111]">
              O Bling recusou a alteração:
            </p>
            <p className="text-[12px] text-red-600 whitespace-pre-line">
              {pendingBlingUpdate.message}
            </p>
            <p className="text-[12px] text-[#7b7b78]">
              Você pode salvar essa alteração só no CRM. A venda ficará marcada
              como divergente do Bling até alguém revisar.
            </p>
            <div className="flex gap-2 pt-2">
              <button
                type="button"
                onClick={() => setPendingBlingUpdate(null)}
                className="flex-1 py-2 text-[13px] text-[#7b7b78] border border-[#dedbd6] rounded-[4px] hover:bg-[#faf9f6] transition-colors"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={confirmSaveLocalOnly}
                disabled={saving}
                className="flex-1 py-2 text-[13px] font-medium text-white rounded-[4px] transition-colors bg-[#1f9d57] hover:bg-[#1b8a4c] disabled:bg-[#7b7b78]"
              >
                {saving ? "Salvando..." : "Salvar só no CRM"}
              </button>
            </div>
          </div>
        )}
    </PainelLateral>
  );
}
