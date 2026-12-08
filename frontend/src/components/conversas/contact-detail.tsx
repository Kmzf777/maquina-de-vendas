"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { DealCreateModal } from "@/components/deals/deal-create-modal";
import { SaleCreateModal } from "@/components/sales/sale-create-modal";
import { QuoteCreateModal } from "@/components/quotes/quote-create-modal";
import { useLeadSales } from "@/hooks/use-lead-sales";
import { useLeadQuotes } from "@/hooks/use-lead-quotes";
import { useCurrentUserEmail } from "@/hooks/use-current-user";
import { WhatsappWindowIndicator } from "@/components/conversas/whatsapp-window-indicator";
import { LeadCabecalho } from "@/components/sales/lead-cabecalho";
import { MarcarPerdido } from "@/components/conversas/marcar-perdido";
import { PainelAcopladoContext } from "@/components/sales/painel-lateral";
import { CrmPerfilTab } from "./tabs/crm-perfil-tab";
import { CrmNotasTab } from "./tabs/crm-notas-tab";
import { CrmCampanhasTab } from "./tabs/crm-campanhas-tab";
import { CrmMetricasTab } from "./tabs/crm-metricas-tab";
// Componente do P3 (linha do tempo do lead) — criado em paralelo no pacote P3.
import { LeadTimeline } from "@/components/leads/lead-timeline";
import type { Lead, Tag, Conversation, Pipeline, Sale } from "@/lib/types";
import type { LeadDeal } from "@/lib/deal-rows";

type TabKey = "perfil" | "notas" | "campanhas" | "metricas" | "timeline";

const TABS: { key: TabKey; label: string; title?: string }[] = [
  { key: "perfil", label: "Perfil" },
  { key: "notas", label: "Notas" },
  { key: "campanhas", label: "Campanhas" },
  { key: "metricas", label: "Métricas" },
  // Rótulo curto: cinco abas dividem 320 px. O título completo vai no hover.
  { key: "timeline", label: "Histórico", title: "Linha do tempo do lead" },
];

interface ContactDetailProps {
  conversation: Conversation;
  tags: Tag[];
  leadTags: Tag[];
  onTagToggle: (tagId: string, add: boolean) => void;
  onBack?: () => void;
  aiEnabled?: boolean;
  togglingAi?: boolean;
  onToggleAi?: () => void | Promise<void>;
  followupEnabled?: boolean;
  togglingFollowup?: boolean;
  onToggleFollowup?: () => void | Promise<void>;
  onLeadUpdate?: (leadId: string, patch: Partial<Lead>) => void;
  onDealUpdate?: (dealId: string, patch: Record<string, unknown>) => Promise<void>;
  /**
   * Só em /conversas, tela larga: o painel de venda/orçamento abre como coluna
   * do layout (no lugar deste detalhe) em vez de sobreposto ao chat.
   */
  painelAcoplado?: boolean;
  /** Avisa a página quando um painel ACOPLADO abre/fecha (ela recolhe a lista). */
  onPainelAcopladoChange?: (aberto: boolean) => void;
  /** Avisa a página quando um painel de venda/orçamento abre/fecha, acoplado ou não (ela recolhe o menu). */
  onPainelAbertoChange?: (aberto: boolean) => void;
}

export function ContactDetail({
  conversation,
  tags,
  leadTags,
  onTagToggle,
  onBack,
  aiEnabled,
  togglingAi,
  onToggleAi,
  onLeadUpdate,
  onDealUpdate,
  painelAcoplado = false,
  onPainelAcopladoChange,
  onPainelAbertoChange,
}: ContactDetailProps) {
  const [activeTab, setActiveTab] = useState<TabKey>("perfil");
  const [deals, setDeals] = useState<LeadDeal[]>([]);
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [showCreateDeal, setShowCreateDeal] = useState(false);
  const [showCreateSale, setShowCreateSale] = useState(false);
  const [editingSale, setEditingSale] = useState<Sale | null>(null);
  const [showCreateQuote, setShowCreateQuote] = useState(false);
  // Os painéis de venda/orçamento são não-modais: o vendedor troca de conversa
  // com eles abertos. O modal guarda o lead no estado de abertura, então
  // sobreviver à troca gravaria a venda com o lead de uma conversa e o
  // `conversation_id` da outra (inclusive o pedido no Bling). Fecha na troca —
  // durante o render, não num efeito, para o modal nunca ver a conversa nova.
  const [conversaDosPaineis, setConversaDosPaineis] = useState(conversation.id);
  if (conversaDosPaineis !== conversation.id) {
    setConversaDosPaineis(conversation.id);
    setShowCreateDeal(false);
    setShowCreateSale(false);
    setEditingSale(null);
    setShowCreateQuote(false);
  }
  const currentUserEmail = useCurrentUserEmail();
  const lead = conversation.leads as Lead | undefined | null;

  // Modo do painel (acoplado × sobreposto) fixado na ABERTURA: se a janela
  // cruzar o ponto de corte com o painel aberto, trocar de modo trocaria a
  // árvore do PainelLateral e remontaria o formulário no meio do pedido.
  const painelAberto = !!lead && (showCreateSale || !!editingSale || showCreateQuote);
  const [modoNaAbertura, setModoNaAbertura] = useState<boolean | null>(null);
  if (painelAberto && modoNaAbertura === null) setModoNaAbertura(painelAcoplado);
  if (!painelAberto && modoNaAbertura !== null) setModoNaAbertura(null);
  const acoplado = painelAberto && (modoNaAbertura ?? painelAcoplado);
  useEffect(() => {
    if (!acoplado || !onPainelAcopladoChange) return;
    onPainelAcopladoChange(true);
    return () => onPainelAcopladoChange(false);
  }, [acoplado, onPainelAcopladoChange]);
  useEffect(() => {
    if (!painelAberto || !onPainelAbertoChange) return;
    onPainelAbertoChange(true);
    return () => onPainelAbertoChange(false);
  }, [painelAberto, onPainelAbertoChange]);

  const { sales, refetch: refetchSales } = useLeadSales(lead?.id);
  const { quotes, refetch: refetchQuotes } = useLeadQuotes(lead?.id);
  const channel = conversation.channels;
  const displayName = lead?.name || lead?.phone || "Desconhecido";

  const dealsReqRef = useRef(0);

  const fetchDeals = useCallback(async () => {
    if (!lead) return;
    const reqId = ++dealsReqRef.current;
    const res = await fetch(`/api/leads/${lead.id}/deals`);
    // Lança em vez de sair calado: se o PATCH deu certo e só o refetch falhou,
    // o select voltaria ao valor antigo sem erro — dizendo ao vendedor que a
    // mudança não pegou quando ela pegou.
    if (!res.ok) throw new Error("Não foi possível recarregar as oportunidades.");
    const data = await res.json();
    // Descarta resposta obsoleta: com N linhas editáveis, dois PATCH quase
    // simultâneos disparam dois refetch, e o mais antigo chegando por último
    // reverteria a linha mais nova sem erro nenhum.
    if (reqId !== dealsReqRef.current) return;
    setDeals(Array.isArray(data) ? data : []);
  }, [lead?.id]);

  useEffect(() => {
    // Carga inicial não tem ação a reverter nem linha onde mostrar o erro; o
    // painel só fica sem oportunidades. Quem precisa do erro é o PATCH.
    fetchDeals().catch(() => {});
  }, [fetchDeals]);

  useEffect(() => {
    fetch("/api/pipelines")
      .then((r) => r.json())
      .then((data) => setPipelines(Array.isArray(data) ? data : []));
  }, []);

  async function updateLeadField(field: string, value: string | null) {
    if (!lead) return;
    onLeadUpdate?.(lead.id, { [field]: value } as Partial<Lead>);
    try {
      const res = await fetch(`/api/leads/${lead.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [field]: value }),
      });
      if (!res.ok) throw new Error(`status ${res.status}`);
    } catch {
      onLeadUpdate?.(lead.id, { [field]: (lead as unknown as Record<string, unknown>)[field] } as Partial<Lead>);
    }
  }

  async function handleCreateDeal(data: {
    lead_id: string;
    title: string;
    value: number;
    category: string;
    expected_close_date: string;
    pipeline_id?: string;
  }) {
    if (!data.pipeline_id) return;
    const res = await fetch("/api/deals", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    if (res.ok) {
      // O card já foi criado. Deixar o refetch estourar aqui faria o modal
      // exibir "Erro ao criar card" para uma criação que deu certo.
      await fetchDeals().catch(() => {});
    }
  }

  // Lança de propósito: o `if (res.ok)` anterior engolia 403 do guard de funil e
  // 500 em silêncio — o select voltava sozinho e o vendedor não sabia por quê.
  // Quem chama (DealStageRow) captura e mostra o erro na própria linha.
  async function handleDealUpdate(dealId: string, patch: Record<string, unknown>) {
    const res = await fetch(`/api/deals/${dealId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || `Erro ao atualizar oportunidade (${res.status}).`);
    }
    await fetchDeals();
  }

  return (
    <>
    {/* Com o painel acoplado, o detalhe cede a coluna a ele (só escondido, não
        desmontado: aba aberta e edições em curso continuam lá ao fechar). */}
    <div
      data-slot="detalhe-contato"
      className={acoplado ? "hidden" : "w-full md:w-[320px] bg-white border-l-0 md:border-l border-[#dedbd6] flex flex-col h-full"}
    >
      {onBack && (
        <div className="md:hidden border-b border-[#dedbd6] px-4 py-3 flex flex-col gap-3 flex-shrink-0 bg-[#faf9f6]">
          <div className="flex items-center gap-3">
            <button
              onClick={onBack}
              className="w-8 h-8 flex items-center justify-center rounded-[4px] text-[#313130] hover:bg-[#dedbd6]/60 transition-colors"
              aria-label="Voltar"
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M15.75 19.5L8.25 12l7.5-7.5" />
              </svg>
            </button>
            <span className="text-[14px] font-medium text-[#111111]">Informações do Lead</span>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            {onToggleAi && conversation.channels?.mode !== "human" && (
              <button
                type="button"
                onClick={() => onToggleAi()}
                disabled={togglingAi}
                className={`inline-flex items-center gap-2 rounded-[4px] px-3 py-1.5 text-xs font-medium transition-colors ${
                  aiEnabled
                    ? "bg-[#ff5600] text-white hover:bg-[#e64e00]"
                    : "bg-[#dedbd6] text-[#111111] hover:bg-[#cbc7c0]"
                } ${togglingAi ? "opacity-60 cursor-not-allowed" : ""}`}
                aria-pressed={aiEnabled}
              >
                <span className={`inline-block h-1.5 w-1.5 rounded-full ${aiEnabled ? "bg-white animate-pulse" : "bg-[#7b7b78]"}`} aria-hidden />
                Valéria IA · {aiEnabled ? "Ativa" : "Pausada"}
              </button>
            )}
            <WhatsappWindowIndicator
              expiresAt={conversation.whatsapp_window_expires_at ?? null}
              variant="header"
            />
          </div>
        </div>
      )}

      <div className="flex items-center gap-3 px-4 py-4 border-b border-[#dedbd6] flex-shrink-0">
        <div className="w-10 h-10 rounded-full bg-[#8a8a80] flex-shrink-0 flex items-center justify-center text-white text-sm font-medium">
          {displayName.charAt(0).toUpperCase()}
        </div>
        <div className="min-w-0 flex-1">
          <h3 className="text-[14px] font-medium text-[#111111] truncate">{displayName}</h3>
          <p className="text-[12px] text-[#7b7b78] truncate">{lead?.phone || ""}</p>
          <div className="flex items-center gap-1.5 mt-1 flex-wrap">
            {channel && (
              <span className="text-[11px] px-1.5 py-0.5 rounded-[4px] bg-[#dedbd6]/60 text-[#7b7b78]">
                {channel.name}
              </span>
            )}
            {lead?.on_hold && (
              <span className="px-1.5 py-0.5 rounded-[4px] text-[11px] bg-[#dedbd6]/60 text-[#7b7b78]">
                Em espera
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Topo do lead estilo RD (call de 01/10): telefone, e-mail, CNPJ e
          "Já é cliente?" sem precisar abrir a aba Perfil. */}
      {lead && (
        <LeadCabecalho
          lead={lead}
          currentUserEmail={currentUserEmail}
          onSaveField={updateLeadField}
        />
      )}

      {/* H69: o João marca o card do lead como perdido sem ir ao quadro. */}
      {lead && <MarcarPerdido deals={deals} onMudou={fetchDeals} />}

      <div className="flex border-b border-[#dedbd6] flex-shrink-0">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            onClick={() => setActiveTab(tab.key)}
            title={tab.title}
            className={`flex-1 py-2 text-[12px] font-medium border-b-2 transition-colors ${
              activeTab === tab.key
                ? "text-[#111111] border-[#111111]"
                : "text-[#7b7b78] border-transparent hover:text-[#111111]"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto">
        {lead ? (
          <>
            {activeTab === "perfil" && (
              <CrmPerfilTab
                lead={lead}
                onSaveField={updateLeadField}
                deals={deals}
                tags={tags}
                leadTags={leadTags}
                onTagToggle={onTagToggle}
                onCreateDeal={() => setShowCreateDeal(true)}
                onDealUpdate={onDealUpdate ?? handleDealUpdate}
                sales={sales}
                onCreateSale={() => setShowCreateSale(true)}
                onEditSale={(s) => setEditingSale(s)}
                onDeleteSale={async (saleId) => {
                  if (!window.confirm("Excluir esta venda? Esta ação não pode ser desfeita.")) return;
                  const res = await fetch(`/api/sales/${saleId}`, { method: "DELETE" });
                  if (res.ok) refetchSales(); else alert("Erro ao excluir venda.");
                }}
                quotes={quotes}
                onCreateQuote={() => setShowCreateQuote(true)}
              />
            )}
            {activeTab === "notas" && (
              <CrmNotasTab leadId={lead.id} />
            )}
            {activeTab === "campanhas" && (
              <CrmCampanhasTab leadId={lead.id} />
            )}
            {activeTab === "metricas" && (
              <CrmMetricasTab lead={lead} />
            )}
            {activeTab === "timeline" && (
              <LeadTimeline leadId={lead.id} />
            )}
          </>
        ) : (
          <div className="p-4">
            <div className="bg-white border border-[#dedbd6] rounded-[8px] p-3">
              <p className="text-[#111111] text-[13px] font-medium">Contato sem lead</p>
              <p className="text-[#7b7b78] text-[12px] mt-1">Este contato nao esta cadastrado como lead no CRM.</p>
            </div>
          </div>
        )}
      </div>
    </div>

      {showCreateDeal && lead && (
        <DealCreateModal
          leads={[lead]}
          pipelines={pipelines}
          preselectedLead={lead}
          onClose={() => setShowCreateDeal(false)}
          onCreate={handleCreateDeal}
        />
      )}
      {/* Fora do <div> do detalhe: acoplado, o painel é um irmão dele no flex
          da página, ou seja, uma coluna ao lado do chat. Sobreposto, vai para o
          portal do Sheet e a posição aqui não importa. */}
      <PainelAcopladoContext value={acoplado}>
      {(showCreateSale || editingSale) && lead && (
        <SaleCreateModal
          leadId={lead.id}
          conversationId={conversation.id}
          currentUserEmail={currentUserEmail}
          editingSale={editingSale}
          onClose={() => { setShowCreateSale(false); setEditingSale(null); }}
          onSaved={() => { refetchSales(); setShowCreateSale(false); setEditingSale(null); }}
        />
      )}
      {showCreateQuote && lead && (
        <QuoteCreateModal
          leadId={lead.id}
          conversationId={conversation.id}
          currentUserEmail={currentUserEmail}
          onClose={() => setShowCreateQuote(false)}
          onSaved={() => { refetchQuotes(); setShowCreateQuote(false); }}
        />
      )}
      </PainelAcopladoContext>
    </>
  );
}
