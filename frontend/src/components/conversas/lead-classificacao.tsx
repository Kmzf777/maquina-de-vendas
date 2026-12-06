"use client";

import { useCallback, useEffect, useState } from "react";
import { LeadBomButton } from "@/components/conversas/lead-bom-button";
import { SegmentoSelector } from "@/components/conversas/segmento-selector";

/**
 * "Lead bom" e segmento no cabeçalho da conversa (S5, 05/12/2026; decisões M1, M4 e E25).
 *
 * Busca o próprio estado em `/api/leads/:id/classificacao` em vez de depender da consulta da
 * conversa: assim o frontend novo funciona com o banco ainda sem a migração (a rota responde
 * 503 e nada é desenhado) e nenhuma consulta existente ganha coluna nova.
 */
interface Estado {
  lead_bom: boolean;
  lead_bom_em: string | null;
  lead_bom_por: string | null;
  segmento: string | null;
  segmento_fonte: string | null;
  segmento_por: string | null;
}

interface CardMovido {
  acao: string;
  destino: string | null;
  feito?: boolean;
}

async function chamar(url: string, corpo?: unknown): Promise<{ ok: boolean; dados: Record<string, unknown> }> {
  try {
    const r = await fetch(url, corpo === undefined ? undefined : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corpo),
    });
    const dados = ((await r.json().catch(() => ({}))) ?? {}) as Record<string, unknown>;
    return { ok: r.ok, dados };
  } catch {
    return { ok: false, dados: {} };
  }
}

function avisoDosCards(cards: CardMovido[]): string {
  const movidos = cards.filter((c) => c.acao === "mover" && c.feito && c.destino).map((c) => c.destino);
  const falhos = cards.filter((c) => c.acao === "mover" && c.feito === false).length;
  if (falhos) return "Segmento trocado, mas o card não foi movido. Mova pelo Kanban.";
  if (movidos.length) return `Segmento trocado. Card movido para ${movidos.join(" e ")}.`;
  return "Segmento trocado.";
}

/** `key` por lead: trocar de conversa remonta o componente e zera estado e aviso. */
export function LeadClassificacao({ leadId }: { leadId: string }) {
  return <Classificacao key={leadId} leadId={leadId} />;
}

function Classificacao({ leadId }: { leadId: string }) {
  const [estado, setEstado] = useState<Estado | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);

  useEffect(() => {
    let vivo = true;
    chamar(`/api/leads/${leadId}/classificacao`).then(({ ok, dados }) => {
      if (vivo && ok) setEstado(dados as unknown as Estado);
    });
    return () => {
      vivo = false;
    };
  }, [leadId]);

  useEffect(() => {
    if (!aviso) return;
    const t = setTimeout(() => setAviso(null), 6000);
    return () => clearTimeout(t);
  }, [aviso]);

  const alternarLeadBom = useCallback(
    async (marcado: boolean) => {
      const antes = estado;
      if (!antes) return;
      setOcupado(true);
      setEstado({ ...antes, lead_bom: marcado });
      const { ok, dados } = await chamar(`/api/leads/${leadId}/lead-bom`, { marcado });
      setEstado(ok ? { ...antes, ...(dados as Partial<Estado>) } : antes);
      if (!ok) setAviso("Não foi possível gravar o lead bom. Tente de novo.");
      setOcupado(false);
    },
    [estado, leadId],
  );

  const trocarSegmento = useCallback(
    async (segmento: string) => {
      const antes = estado;
      if (!antes) return;
      setOcupado(true);
      const { ok, dados } = await chamar(`/api/leads/${leadId}/segmento`, { segmento });
      if (ok) {
        setEstado({ ...antes, ...(dados as Partial<Estado>) });
        setAviso(avisoDosCards((dados.cards as CardMovido[] | undefined) ?? []));
      } else {
        setAviso(String(dados.detail ?? dados.error ?? "Não foi possível trocar o segmento."));
      }
      setOcupado(false);
    },
    [estado, leadId],
  );

  if (!estado) return null;

  return (
    <div className="relative flex items-center gap-2 flex-shrink-0">
      <SegmentoSelector
        segmento={estado.segmento}
        fonte={estado.segmento_fonte}
        por={estado.segmento_por}
        ocupado={ocupado}
        onEscolher={trocarSegmento}
      />
      <LeadBomButton
        marcado={estado.lead_bom === true}
        por={estado.lead_bom_por}
        em={estado.lead_bom_em}
        ocupado={ocupado}
        onAlternar={alternarLeadBom}
      />
      {aviso && (
        <div
          role="status"
          className="absolute right-0 top-full mt-1 w-64 rounded-[6px] border border-[#dedbd6] bg-white px-3 py-2 text-[12px] text-[#111111] shadow-lg z-50"
        >
          {aviso}
        </div>
      )}
    </div>
  );
}
