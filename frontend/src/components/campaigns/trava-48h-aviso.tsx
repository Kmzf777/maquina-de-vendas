"use client";

import { useCallback, useEffect, useState } from "react";

/**
 * Aviso da trava 1 da H117 (16/12/2026) no detalhe do disparo. "9 A 10 A 11 A e opção de
 * enviar mesmo assim": quem recebeu mensagem automática do João nas últimas 48 h sai do
 * disparo sozinho (o worker garante, no servidor). Aqui só se MOSTRA quem sai e se oferece
 * "Enviar mesmo assim", que reinclui todos com um clique.
 */

type Sai = { lead_id: string; nome: string | null; telefone: string; ultimo_toque_em: string; template: string | null };

function quando(iso: string): string {
  const d = new Date(iso);
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${dd}/${mm} ${hh}:${mi}`;
}

const plural = (n: number, um: string, varios: string) => (n === 1 ? um : varios);

export function Trava48hAviso({ broadcastId, onMudou }: { broadcastId: string; onMudou?: () => void }) {
  const [saem, setSaem] = useState<Sai[]>([]);
  const [voltaram, setVoltaram] = useState(0);
  const [ocupado, setOcupado] = useState(false);
  const [falhou, setFalhou] = useState(false);

  const carregar = useCallback(async () => {
    const res = await fetch(`/api/broadcasts/${broadcastId}/trava-48h`);
    if (!res.ok) {
      setFalhou(true);
      return;
    }
    const data = (await res.json()) as { saem?: Sai[] };
    setFalhou(false);
    setSaem(data.saem ?? []);
  }, [broadcastId]);

  useEffect(() => {
    void carregar();
  }, [carregar]);

  const enviarMesmoAssim = async () => {
    if (ocupado) return;
    setOcupado(true);
    try {
      const res = await fetch(`/api/broadcasts/${broadcastId}/trava-48h`, { method: "POST" });
      if (!res.ok) {
        alert("Não consegui liberar. Tente de novo.");
        return;
      }
      const { liberados } = (await res.json()) as { liberados: number };
      setVoltaram(liberados);
      await carregar();
      onMudou?.();
    } finally {
      setOcupado(false);
    }
  };

  if (falhou) {
    return (
      <div className="mb-4 rounded border border-[#e5c07b] bg-[#fdf6e3] p-3 text-[13px] text-[#111111]">
        Não consegui conferir quem recebeu mensagem automática do João nas últimas 48 h. O envio
        continua pulando esses leads.
      </div>
    );
  }

  if (!saem.length && !voltaram) return null;

  if (!saem.length) {
    return (
      <div className="mb-4 rounded border border-[#cfe3cf] bg-[#f3faf3] p-3 text-[13px] text-[#111111]">
        {voltaram} {plural(voltaram, "lead voltou para o disparo", "leads voltaram para o disparo")} (enviar mesmo assim).
      </div>
    );
  }

  return (
    <div className="mb-4 rounded border border-[#e5c07b] bg-[#fdf6e3] p-3 text-[13px] text-[#111111]">
      <p className="font-semibold">
        {saem.length} {plural(saem.length, "lead sai deste disparo", "leads saem deste disparo")}
      </p>
      <p className="mt-1">
        Eles receberam mensagem automática do João nas últimas 48 h. A regra é no máximo 1
        mensagem de marketing a cada 48 h; o envio pula esses leads.
      </p>
      <ul className="mt-2 space-y-1">
        {saem.map((s) => (
          <li key={s.lead_id} className="flex gap-3">
            <span>{s.nome ?? s.telefone}</span>
            <span className="text-[#6b6b6b]">último toque {quando(s.ultimo_toque_em)}</span>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={enviarMesmoAssim}
        disabled={ocupado}
        className="mt-3 rounded border border-[#111111] px-3 py-1 text-[13px] disabled:opacity-50"
      >
        Enviar mesmo assim
      </button>
    </div>
  );
}
