/**
 * Som e notificação do navegador do pop-up de repasse. Tudo aqui falha calado: aviso que
 * não saiu nunca pode derrubar a tela.
 */
import { rotuloMotivo, rotuloSegmento, type RepassePendente } from "@/lib/repasse-popup";

export type Permissao = "default" | "granted" | "denied" | "indisponivel";

/**
 * Três notas subindo, geradas na hora: é um som próprio, diferente do de mensagem nova
 * (`/notification_audio.mp3`), sem arquivo novo no repositório. O navegador só deixa tocar
 * depois de algum clique do usuário na página; antes disso, não toca e não dá erro.
 */
export function tocarSomDeLeadNovo(): void {
  try {
    const Ctx =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const inicio = ctx.currentTime;
    [659.25, 783.99, 1046.5].forEach((frequencia, i) => {
      const osc = ctx.createOscillator();
      const ganho = ctx.createGain();
      const t = inicio + i * 0.16;
      osc.type = "sine";
      osc.frequency.value = frequencia;
      ganho.gain.setValueAtTime(0.0001, t);
      ganho.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
      ganho.gain.exponentialRampToValueAtTime(0.0001, t + 0.3);
      osc.connect(ganho).connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.32);
    });
    setTimeout(() => void ctx.close().catch(() => {}), 1500);
  } catch {
    // sem áudio: segue só o pop-up
  }
}

export function permissaoDeNotificacao(): Permissao {
  if (typeof window === "undefined" || !("Notification" in window)) return "indisponivel";
  return Notification.permission;
}

/** Só pode ser chamado a partir de um clique: o navegador recusa pedido espontâneo. */
export async function pedirPermissaoDeNotificacao(): Promise<Permissao> {
  if (permissaoDeNotificacao() === "indisponivel") return "indisponivel";
  try {
    return await Notification.requestPermission();
  } catch {
    return permissaoDeNotificacao();
  }
}

/** Aviso do sistema para a aba em segundo plano. Clicar traz o CRM para a frente. */
export function notificarNavegador(repasse: RepassePendente): void {
  if (permissaoDeNotificacao() !== "granted") return;
  try {
    const aviso = new Notification(`Lead novo: ${repasse.primeiro_nome}`, {
      body: `${rotuloSegmento(repasse.segmento)} · ${rotuloMotivo(repasse.motivo_codigo, repasse.qualificado_regra)}`,
      tag: `repasse-${repasse.id}`, // o mesmo repasse em duas abas vira um aviso só
    });
    aviso.onclick = () => {
      window.focus();
      aviso.close();
    };
  } catch {
    // navegador sem suporte a Notification fora de service worker (alguns celulares)
  }
}
