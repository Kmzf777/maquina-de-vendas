// frontend/src/components/config/quick-replies-modal.tsx
"use client";

import { useState, useEffect, useCallback } from "react";
import type { QuickReply } from "@/lib/types";

/**
 * Gerenciador de respostas rápidas (N16, J5, H2): criar, editar e apagar.
 *
 * O João dizia que não conseguia editar. O lápis e a lixeira existiam, mas a única entrada da
 * conversa abria direto o formulário de CRIAR, com a lista embaixo; e, se salvar falhava, nada
 * aparecia. Agora abre na lista, cada resposta mostra o texto inteiro e os botões "Editar" e
 * "Apagar" escritos; apagar pede confirmação com o nome; erro aparece na tela.
 */

interface Props {
  open: boolean;
  onClose: () => void;
  /** Abrir já no formulário de criar (link de Configurações com `?new=1`). */
  initialCreate?: boolean;
}

const VARIABLES = ["primeiro_nome", "nome_completo", "telefone", "empresa"];

const botaoCheio =
  "bg-[#111111] text-white px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:opacity-85 transition-opacity disabled:opacity-40";
const botaoVazado =
  "bg-transparent text-[#111111] border border-[#111111] px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] hover:bg-[#faf9f6] transition-colors";
const botaoItem =
  "inline-flex items-center gap-1.5 px-3 py-2 min-h-[40px] rounded-[4px] border border-[#dedbd6] text-[13px] transition-colors";

async function mensagemDeErro(res: Response, padrao: string): Promise<string> {
  try {
    const corpo = (await res.json()) as { error?: unknown };
    return typeof corpo.error === "string" && corpo.error ? `${padrao} (${corpo.error})` : padrao;
  } catch {
    return padrao;
  }
}

/**
 * Fechar desmonta o painel: ao abrir de novo, tudo começa limpo (formulário, erro, confirmação),
 * sem efeito que zere estado.
 */
export function QuickRepliesModal({ open, onClose, initialCreate = false }: Props) {
  if (!open) return null;
  return <Painel onClose={onClose} initialCreate={initialCreate} />;
}

function Painel({ onClose, initialCreate }: { onClose: () => void; initialCreate: boolean }) {
  const [items, setItems] = useState<QuickReply[]>([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(initialCreate);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [shortcut, setShortcut] = useState("");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [apagando, setApagando] = useState<QuickReply | null>(null);

  /** Lê a lista. Devolve a mensagem de erro, ou null; quem chama decide o que fazer com ela. */
  const lerLista = useCallback(async (): Promise<{ lista: QuickReply[] | null; erro: string | null }> => {
    try {
      const res = await fetch("/api/quick-replies");
      if (res.ok) return { lista: (await res.json()) as QuickReply[], erro: null };
      return { lista: null, erro: await mensagemDeErro(res, "Não consegui carregar as respostas rápidas.") };
    } catch {
      return { lista: null, erro: "Não consegui carregar as respostas rápidas." };
    }
  }, []);

  async function fetchItems() {
    const { lista, erro: falha } = await lerLista();
    if (lista) setItems(lista);
    if (falha) setErro(falha);
    setLoading(false);
  }

  function resetForm() {
    setShortcut(""); setTitle(""); setContent(""); setEditingId(null); setShowForm(false);
  }
  function startCreate() {
    setShortcut(""); setTitle(""); setContent(""); setEditingId(null); setErro(null); setApagando(null); setShowForm(true);
  }
  function startEdit(it: QuickReply) {
    setEditingId(it.id); setShortcut(it.shortcut ?? ""); setTitle(it.title); setContent(it.content);
    setErro(null); setApagando(null); setShowForm(true);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!title.trim() || !content.trim()) {
      setErro("Preencha o título e o texto.");
      return;
    }
    const payload = { shortcut: shortcut.trim() || null, title: title.trim(), content };
    setSaving(true);
    setErro(null);
    try {
      const res = editingId
        ? await fetch(`/api/quick-replies/${editingId}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
        : await fetch("/api/quick-replies", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (res.ok) {
        resetForm();
        await fetchItems();
      } else {
        setErro(await mensagemDeErro(res, "Não consegui salvar."));
      }
    } catch {
      setErro("Não consegui salvar. Confira a internet e tente de novo.");
    }
    setSaving(false);
  }

  async function confirmarApagar() {
    if (!apagando) return;
    const alvo = apagando;
    setSaving(true);
    setErro(null);
    try {
      const res = await fetch(`/api/quick-replies/${alvo.id}`, { method: "DELETE" });
      if (res.ok) {
        setApagando(null);
        if (editingId === alvo.id) resetForm();
        await fetchItems();
      } else {
        setApagando(null);
        setErro(await mensagemDeErro(res, `Não consegui apagar “${alvo.title}”.`));
      }
    } catch {
      setApagando(null);
      setErro(`Não consegui apagar “${alvo.title}”. Confira a internet e tente de novo.`);
    }
    setSaving(false);
  }

  // Primeira leitura ao abrir; o estado só muda na volta da rede.
  useEffect(() => {
    let vivo = true;
    lerLista().then(({ lista, erro: falha }) => {
      if (!vivo) return;
      if (lista) setItems(lista);
      if (falha) setErro(falha);
      setLoading(false);
    });
    return () => { vivo = false; };
  }, [lerLista]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="bg-white rounded-[8px] border border-[#dedbd6] w-full max-w-2xl max-h-[85vh] overflow-y-auto p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between mb-1">
          <h2 className="text-[18px] font-normal text-[#111111]">Respostas Rápidas</h2>
          <button onClick={onClose} className="text-[#7b7b78] hover:text-[#111111] transition-colors p-2" aria-label="Fechar">✕</button>
        </div>
        <p className="text-[13px] text-[#7b7b78] mb-5">
          Mensagens prontas que entram na conversa quando você digita &quot;/&quot;. Você pode criar, editar e apagar.
        </p>

        {erro && (
          <p role="alert" className="mb-4 rounded-[6px] border border-[#f3c5c5] bg-[#fdecec] px-3 py-2 text-[13px] text-[#c41c1c]">
            {erro}
          </p>
        )}

        {!showForm && (
          <button onClick={startCreate} className={`mb-5 ${botaoCheio}`}>
            + Nova resposta
          </button>
        )}

        {showForm && (
          <form onSubmit={handleSubmit} className="mb-6 p-4 bg-[#faf9f6] border border-[#dedbd6] rounded-[8px] space-y-3">
            <p className="text-[13px] text-[#313130]">{editingId ? "Editando resposta" : "Nova resposta"}</p>
            <div className="flex flex-col sm:flex-row gap-3">
              <input
                value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Título" autoFocus maxLength={80}
                className="flex-1 bg-white border border-[#dedbd6] rounded-[6px] px-3 py-2 text-[14px] focus:border-[#111111] focus:outline-none"
              />
              <input
                value={shortcut} onChange={(e) => setShortcut(e.target.value)} placeholder="atalho (opcional)" maxLength={40}
                className="sm:w-40 bg-white border border-[#dedbd6] rounded-[6px] px-3 py-2 text-[14px] focus:border-[#111111] focus:outline-none"
              />
            </div>
            <textarea
              value={content} onChange={(e) => setContent(e.target.value)} placeholder="Mensagem... use {{primeiro_nome}} para personalizar"
              rows={6}
              className="w-full bg-white border border-[#dedbd6] rounded-[6px] px-3 py-2 text-[14px] focus:border-[#111111] focus:outline-none resize-y"
            />
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[12px] text-[#7b7b78]">Inserir variável:</span>
              {VARIABLES.map((v) => (
                <button
                  key={v} type="button" onClick={() => setContent((c) => c + `{{${v}}}`)}
                  className="text-[12px] px-2 py-1 rounded-[4px] border border-[#dedbd6] text-[#111111] hover:bg-[#faf9f6] transition-colors"
                >
                  {`{{${v}}}`}
                </button>
              ))}
            </div>
            <div className="flex gap-2">
              <button type="submit" disabled={saving} className={botaoCheio}>
                {editingId ? "Salvar" : "Criar"}
              </button>
              <button type="button" onClick={() => { resetForm(); setErro(null); }} className={botaoVazado}>
                Cancelar
              </button>
            </div>
          </form>
        )}

        {loading && items.length === 0 ? (
          <p className="text-[#7b7b78] text-[14px] py-4">Carregando...</p>
        ) : items.length === 0 ? (
          <p className="text-[#7b7b78] text-[14px] py-4">Nenhuma resposta rápida criada ainda.</p>
        ) : (
          <ul className="space-y-2">
            {items.map((it) => (
              <li key={it.id} className="p-3 bg-white border border-[#dedbd6] rounded-[8px]">
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-[14px] text-[#111111] font-medium">{it.title}</span>
                  {it.shortcut && <span className="text-[12px] text-[#7b7b78]">/{it.shortcut}</span>}
                </div>
                <p className="text-[13px] text-[#313130] whitespace-pre-wrap break-words">{it.content}</p>

                {apagando?.id === it.id ? (
                  <div role="alertdialog" aria-label={`Apagar ${it.title}`} className="mt-3 rounded-[6px] border border-[#f3c5c5] bg-[#fdecec] p-3">
                    <p className="text-[13px] text-[#111111] mb-2">
                      Apagar a resposta “{it.title}”? Ela some para todos e não dá para desfazer.
                    </p>
                    <div className="flex gap-2">
                      <button type="button" disabled={saving} onClick={confirmarApagar}
                        className="bg-[#c41c1c] text-white px-[14px] py-2 rounded-[4px] text-[14px] min-h-[40px] disabled:opacity-40">
                        Apagar
                      </button>
                      <button type="button" onClick={() => setApagando(null)} className={botaoVazado}>
                        Não apagar
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button type="button" onClick={() => startEdit(it)} aria-label={`Editar ${it.title}`}
                      className={`${botaoItem} text-[#111111] hover:border-[#111111]`}>
                      Editar
                    </button>
                    <button type="button" onClick={() => { setErro(null); setApagando(it); }} aria-label={`Apagar ${it.title}`}
                      className={`${botaoItem} text-[#c41c1c] hover:border-[#c41c1c]`}>
                      Apagar
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
