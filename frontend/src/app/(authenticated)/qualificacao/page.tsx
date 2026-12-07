"use client";

import { useState, useEffect, useRef } from "react";
import { useRealtimeLeads } from "@/hooks/use-realtime-leads";
import { useDragScroll } from "@/hooks/use-drag-scroll";
import { AGENT_STAGES } from "@/lib/constants";
import { leadCasaAgentStage } from "@/lib/segmento";
import { KanbanColumn } from "@/components/kanban-column";
import { KanbanMetricsBar } from "@/components/kanban-metrics-bar";
import { KanbanFilters } from "@/components/kanban-filters";
import { QuickAddLead } from "@/components/quick-add-lead";
import { ChatPanel } from "@/components/chat-panel";
import { lerLeadTags, type LeadTag } from "@/lib/mapa-de-tags";
import { lerUltimasMensagens } from "@/lib/ultima-mensagem";
import { createClient } from "@/lib/supabase/client";
import type { Lead, Tag } from "@/lib/types";

export default function QualificacaoPage() {
  const { leads, loading } = useRealtimeLeads();
  const [selectedLead, setSelectedLead] = useState<Lead | null>(null);
  const [search, setSearch] = useState("");
  const [showActive, setShowActive] = useState(true);
  const [tags, setTags] = useState<Tag[]>([]);
  const [leadTagsMap, setLeadTagsMap] = useState<Record<string, Tag[]>>({});
  const [lastMessagesMap, setLastMessagesMap] = useState<Record<string, string>>({});
  const supabase = createClient();
  /** lead → `last_msg_at` da última leitura da prévia. */
  const ultimaLidaRef = useRef(new Map<string, string>());
  const { ref: kanbanRef, onMouseDown: kanbanMouseDown, onMouseMove: kanbanMouseMove, onMouseUp: kanbanMouseUp, onMouseLeave: kanbanMouseLeave } = useDragScroll();

  useEffect(() => {
    async function loadTags() {
      const { data: tagsData } = await supabase.from("tags").select("*");
      if (!tagsData) return;
      setTags(tagsData);

      // Em páginas (S14): `lead_tags` tem mais de 1.000 linhas e vinha cortada.
      let ltData: LeadTag[];
      try {
        ltData = await lerLeadTags(supabase);
      } catch (err) {
        console.error("[qualificacao] tags dos leads não lidas:", err);
        return;
      }

      const map: Record<string, Tag[]> = {};
      ltData.forEach((row) => {
        const tag = tagsData.find((t: Tag) => t.id === row.tag_id);
        if (tag) {
          if (!map[row.lead_id]) map[row.lead_id] = [];
          map[row.lead_id].push(tag);
        }
      });
      setLeadTagsMap(map);
    }
    loadTags();
  }, []);

  useEffect(() => {
    if (leads.length === 0) return;
    async function loadLastMessages() {
      // S14: uma linha por lead, pela função do banco `ultima_mensagem_por_lead`. Antes era um
      // pedido só com "5 mensagens por lead", cortado em 1.000 mensagens no total.
      // Só pede os leads cuja última mensagem mudou desde a leitura anterior: `leads` muda a
      // cada mensagem que chega, e reler a base inteira a cada vez seria uma rajada de pedidos.
      const mudaram = leads.filter((l) => ultimaLidaRef.current.get(l.id) !== (l.last_msg_at ?? ""));
      if (mudaram.length === 0) return;
      try {
        const novas = await lerUltimasMensagens(supabase, mudaram.map((l) => l.id));
        for (const l of mudaram) ultimaLidaRef.current.set(l.id, l.last_msg_at ?? "");
        setLastMessagesMap((atual) => ({ ...atual, ...novas }));
      } catch (err) {
        console.error("[qualificacao] última mensagem não lida:", err);
      }
    }
    loadLastMessages();
  }, [leads]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="flex items-center gap-3">
          <div className="w-5 h-5 border-2 border-[#dedbd6] border-t-transparent rounded-full animate-spin" />
          <span className="text-[14px] text-[#7b7b78]">Carregando...</span>
        </div>
      </div>
    );
  }

  const filteredLeads = leads.filter((l) => {
    if (search) {
      const q = search.toLowerCase();
      const match =
        (l.name || "").toLowerCase().includes(q) ||
        (l.company || "").toLowerCase().includes(q) ||
        (l.nome_fantasia || "").toLowerCase().includes(q) ||
        l.phone.includes(q);
      if (!match) return false;
    }
    return true;
  });

  return (
    <div className="flex flex-col h-full">
      {/* Page Header */}
      <div className="border-b border-[#dedbd6] bg-white px-4 md:px-8 py-3 md:py-5 flex-shrink-0">
        <h1 style={{ letterSpacing: "-0.96px", lineHeight: "1.00" }} className="text-[32px] font-normal text-[#111111]">Visão Agent AI</h1>
        <p className="text-[14px] text-[#7b7b78] mt-0.5">Leads qualificados pelo agente</p>
      </div>

      <div className="px-4 md:px-8 py-4 md:py-8 overflow-auto flex-1 bg-[#faf9f6]">
        <KanbanMetricsBar leads={filteredLeads} />
        <KanbanFilters
          search={search}
          onSearchChange={setSearch}
          showActive={showActive}
          onToggleActive={() => setShowActive(!showActive)}
        />

        <div
          ref={kanbanRef}
          className="flex gap-3 overflow-x-auto touch-pan-x pb-4"
          onMouseDown={kanbanMouseDown}
          onMouseMove={kanbanMouseMove}
          onMouseUp={kanbanMouseUp}
          onMouseLeave={kanbanMouseLeave}
        >
          {AGENT_STAGES.map((stage) => {
            // Coluna por SEGMENTO (leads.segmento, reserva no stage antigo) + "Em triagem".
            const stageLeads = filteredLeads.filter((l) => leadCasaAgentStage(l, stage.key));
            return (
              <KanbanColumn
                key={stage.key}
                title={stage.label}
                leads={stageLeads}
                dotColor={stage.dotColor}
                tintColor={stage.tintColor}
                avatarColor={stage.avatarColor}
                onLeadClick={setSelectedLead}
                leadTagsMap={leadTagsMap}
                lastMessagesMap={lastMessagesMap}
                footer={<QuickAddLead stage={stage.key} />}
              />
            );
          })}
        </div>
      </div>

      {selectedLead && (
        <ChatPanel
          lead={selectedLead}
          onClose={() => setSelectedLead(null)}
        />
      )}
    </div>
  );
}
