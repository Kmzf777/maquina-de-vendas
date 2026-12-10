"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { modoDoAviso, novaLicenca, opcoesDe, type ModoAviso } from "@/lib/aviso-joao";
import type { ItemTela } from "@/lib/aviso-joao-servidor";
import { agendarConsulta, ATRASOS } from "@/lib/consulta-espalhada";

/**
 * Estado do aviso "João, leia" no navegador (S12): a fila vinda de `/api/me/pendencias`,
 * a licença de atendimento e os toques. A verdade é sempre o servidor; aqui é só a tela.
 */

/** Licença de atendimento: no `localStorage` para valer em todas as abas do CRM. */
export const CHAVE_LICENCA = "aviso-joao:licenca";
/** Fila relida de tempos em tempos (outra aba respondeu, o Rafael carregou mais, algo caducou). */
const INTERVALO_MS = 60_000;
/** Quanto tempo o "Desfazer" fica na tela depois de um toque. */
const DESFAZER_NA_TELA_MS = 6_000;

interface Fila {
  total: number;
  itens: ItemTela[];
}

export interface UltimaResposta {
  id: string;
  texto: string;
}

function lerLicenca(): string | null {
  try {
    return localStorage.getItem(CHAVE_LICENCA);
  } catch {
    return null;
  }
}

function gravarLicenca(valor: string): void {
  try {
    localStorage.setItem(CHAVE_LICENCA, valor);
  } catch {
    // navegador sem armazenamento: a licença vale só nesta aba (estado em memória)
  }
}

export function useAvisoJoao() {
  const pathname = usePathname();
  const leadNaUrl = useSearchParams()?.get("lead_id") ?? null;
  const [fila, setFila] = useState<Fila | null>(null);
  const [licenca, setLicenca] = useState<string | null>(() => lerLicenca());
  const [agora, setAgora] = useState(() => new Date());
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [ultima, setUltima] = useState<UltimaResposta | null>(null);
  // H70: conversa aberta pelo próprio aviso ("Abrir a conversa"). Saindo dela, as perguntas voltam.
  const [conversa, setConversa] = useState<{ lead: string; chegou: boolean } | null>(null);
  const vivo = useRef(true);

  const carregar = useCallback(async () => {
    try {
      const res = await fetch("/api/me/pendencias", { cache: "no-store" });
      if (!res.ok) return; // falha passageira: nunca trava o CRM por isso
      const corpo = (await res.json()) as Fila;
      if (vivo.current && typeof corpo?.total === "number" && Array.isArray(corpo.itens)) setFila(corpo);
    } catch {
      // idem
    }
  }, []);

  useEffect(() => {
    vivo.current = true;
    // Fatia 3 da S18: a consulta espera alguns segundos ao abrir a tela, não roda com a aba
    // escondida e, na volta à aba, sai uma vez só (rajada de renovação do login, 409).
    const pararConsulta = agendarConsulta(() => void carregar(), {
      atrasoMs: ATRASOS.avisoJoao,
      intervaloMs: INTERVALO_MS,
    });
    const relogio = setInterval(() => setAgora(new Date()), INTERVALO_MS);
    const aoVoltar = () => setAgora(new Date());
    const aoGravar = (e: StorageEvent) => {
      if (e.key === CHAVE_LICENCA) setLicenca(e.newValue);
    };
    window.addEventListener("focus", aoVoltar);
    window.addEventListener("storage", aoGravar);
    return () => {
      vivo.current = false;
      pararConsulta();
      clearInterval(relogio);
      window.removeEventListener("focus", aoVoltar);
      window.removeEventListener("storage", aoGravar);
    };
  }, [carregar]);

  // Quando a licença vence, a tela volta sem esperar o próximo minuto.
  useEffect(() => {
    const fim = licenca ? Date.parse(licenca) : NaN;
    if (!Number.isFinite(fim)) return;
    const falta = fim - Date.now();
    if (falta <= 0) return;
    const t = setTimeout(() => setAgora(new Date()), falta + 50);
    return () => clearTimeout(t);
  }, [licenca]);

  const liberar = useCallback(() => {
    const ate = novaLicenca(new Date());
    gravarLicenca(ate);
    setLicenca(ate);
    setAgora(new Date());
  }, []);

  /** "Preciso atender um cliente": CRM livre por 15 minutos, em qualquer página. */
  const atender = useCallback(() => {
    setConversa(null);
    liberar();
  }, [liberar]);

  /** "Abrir a conversa": CRM livre enquanto ele estiver naquela conversa (H70). */
  const abrirConversa = useCallback(
    (leadId: string) => {
      liberar();
      setConversa({ lead: leadId, chegou: false });
    },
    [liberar],
  );

  /** "Voltar às perguntas" (ou saiu da conversa aberta pelo aviso): a tela volta na mesma pergunta. */
  const voltarAsPerguntas = useCallback(() => {
    try {
      localStorage.removeItem(CHAVE_LICENCA);
    } catch {
      // sem armazenamento: basta o estado
    }
    setConversa(null);
    setLicenca(null);
    setAgora(new Date());
  }, []);

  // H70: chegou na conversa aberta pelo aviso? Saiu dela (voltar do navegador, outra página ou
  // /conversas sem cliente)? Trocar para outro cliente dentro de /conversas continua livre.
  useEffect(() => {
    if (!conversa) return;
    const numaConversa = pathname === "/conversas" && !!leadNaUrl;
    if (numaConversa) {
      if (!conversa.chegou && leadNaUrl === conversa.lead) setConversa({ lead: conversa.lead, chegou: true });
      return;
    }
    if (conversa.chegou) voltarAsPerguntas();
  }, [pathname, leadNaUrl, conversa, voltarAsPerguntas]);

  // "Atender agora" do pop-up de lead novo e o clique no aviso de mensagem nova levam a
  // /conversas?lead_id=…: o CRM fica livre. Depende do lead_id também, porque estando já em
  // /conversas só ele muda.
  useEffect(() => {
    if (pathname === "/conversas" && leadNaUrl) liberar();
  }, [pathname, leadNaUrl, liberar]);

  const modo: ModoAviso = modoDoAviso({
    userId: fila ? "logado" : null,
    admin: false,
    pendentes: fila?.total ?? 0,
    licencaAte: licenca,
    repasseNovoNaTela: false,
    agora,
  });
  const atual = fila?.itens[0] ?? null;

  const responder = useCallback(
    async (valor: string) => {
      if (!atual || enviando) return;
      setEnviando(true);
      setErro(null);
      try {
        const res = await fetch(`/api/me/pendencias/${encodeURIComponent(atual.id)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ resposta: valor }),
        });
        const corpo = (await res.json().catch(() => ({}))) as { error?: string };
        if (res.ok) {
          const rotulo = opcoesDe(atual.tipo).find((o) => o.valor === valor)?.rotulo ?? valor;
          const nome = atual.contexto?.primeiro_nome || "Cliente";
          setUltima({ id: atual.id, texto: valor === "nao_sei" ? `${nome}: volta em 7 dias.` : `${nome} → ${rotulo}. Gravado.` });
          // Some da tela na hora; a próxima já veio na consulta anterior.
          setFila((f) => (f ? { total: Math.max(0, f.total - 1), itens: f.itens.slice(1) } : f));
        } else if (res.status === 409) {
          // Já resolvida (por fora ou em outra aba): só passa para a próxima.
          setFila((f) => (f ? { total: Math.max(0, f.total - 1), itens: f.itens.slice(1) } : f));
        } else {
          setErro(corpo.error ?? "Não deu para gravar agora. Tente de novo.");
          return;
        }
        await carregar();
      } catch {
        setErro("Sem conexão. Tente de novo.");
      } finally {
        if (vivo.current) setEnviando(false);
      }
    },
    [atual, enviando, carregar],
  );

  useEffect(() => {
    if (!ultima) return;
    const t = setTimeout(() => setUltima(null), DESFAZER_NA_TELA_MS);
    return () => clearTimeout(t);
  }, [ultima]);

  const desfazer = useCallback(async () => {
    if (!ultima) return;
    const id = ultima.id;
    setUltima(null);
    try {
      const res = await fetch(`/api/me/pendencias/${encodeURIComponent(id)}/desfazer`, { method: "POST" });
      if (!res.ok) {
        const corpo = (await res.json().catch(() => ({}))) as { error?: string };
        setErro(corpo.error ?? "Não deu para desfazer. Peça ao Rafael.");
      }
    } catch {
      setErro("Sem conexão. Peça ao Rafael para desfazer.");
    }
    await carregar();
  }, [ultima, carregar]);

  return {
    modo,
    atual,
    faltam: fila?.total ?? 0,
    enviando,
    erro,
    ultima,
    responder,
    desfazer,
    liberar,
    atender,
    abrirConversa,
    voltarAsPerguntas,
    /** Botão "Voltar às perguntas": só na conversa aberta pelo aviso, com o aviso recolhido. */
    podeVoltar: !!conversa?.chegou && modo === "faixa" && (fila?.total ?? 0) > 0,
  };
}
