"use client";

// Página admin "Representantes" (/representantes): cadastros do formulário "Seja nosso
// representante" do site. O botão abre o WhatsApp Web do admin direto no número (nova aba),
// sem passar pela integração de WhatsApp do CRM.
import { useEffect, useState } from "react";
import { useCurrentRole } from "@/hooks/use-current-role";
import { formatarWhatsApp, linkWhatsAppWeb, pontosDeVenda, type Representante } from "@/lib/representantes";

const dataHora = new Intl.DateTimeFormat("pt-BR", {
  timeZone: "America/Sao_Paulo",
  day: "2-digit",
  month: "2-digit",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export default function RepresentantesPage() {
  const { role, loading: roleLoading } = useCurrentRole();
  const [linhas, setLinhas] = useState<Representante[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    if (roleLoading || role !== "admin") return;
    let vivo = true;
    fetch("/api/admin/representantes", { cache: "no-store" })
      .then(async (r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return (await r.json()) as Representante[];
      })
      .then((d) => vivo && setLinhas(d))
      .catch(() => vivo && setErro("Não foi possível carregar os cadastros."));
    return () => {
      vivo = false;
    };
  }, [role, roleLoading]);

  if (!roleLoading && role !== "admin") {
    return <div className="p-8 text-[14px] text-[#7b7b78]">Acesso restrito a administradores.</div>;
  }

  return (
    <div className="flex flex-col h-full">
      <div className="border-b border-[#dedbd6] bg-white px-4 md:px-8 py-4 md:py-5 flex-shrink-0">
        <h1 style={{ letterSpacing: "-0.96px", lineHeight: "1.00" }} className="text-[24px] md:text-[32px] font-normal text-[#111111]">
          Representantes
        </h1>
        <p className="mt-1 text-[13px] text-[#7b7b78]">
          Cadastros do formulário &quot;Seja nosso representante&quot; do site, mais novos primeiro.
          {linhas ? ` ${linhas.length} no total.` : ""}
        </p>
      </div>

      <div className="flex-1 overflow-auto px-4 md:px-8 py-4">
        {erro && <p className="text-[14px] text-[#c41c1c]">{erro}</p>}
        {!erro && linhas === null && <p className="text-[14px] text-[#7b7b78]">Carregando…</p>}
        {!erro && linhas !== null && linhas.length === 0 && (
          <p className="text-[14px] text-[#7b7b78]">Nenhum cadastro ainda.</p>
        )}
        {!erro && linhas !== null && linhas.length > 0 && (
          <table className="w-full min-w-[960px] border-collapse text-[13px]">
            <thead>
              <tr className="text-left text-[12px] uppercase tracking-wide text-[#7b7b78] border-b border-[#dedbd6]">
                <th className="py-2 pr-3 font-medium">Recebido em</th>
                <th className="py-2 pr-3 font-medium">Nome</th>
                <th className="py-2 pr-3 font-medium">WhatsApp</th>
                <th className="py-2 pr-3 font-medium">E-mail</th>
                <th className="py-2 pr-3 font-medium">Pontos de venda</th>
                <th className="py-2 pr-3 font-medium">Marcas que vende</th>
                <th className="py-2 pr-3 font-medium">Vende por mês</th>
                <th className="py-2 pr-3 font-medium">Origem</th>
                <th className="py-2 font-medium" />
              </tr>
            </thead>
            <tbody>
              {linhas.map((r) => (
                <tr key={r.id} className="border-b border-[#efede9] align-top text-[#111111]">
                  <td className="py-2.5 pr-3 whitespace-nowrap text-[#7b7b78]">{dataHora.format(new Date(r.criado_em))}</td>
                  <td className="py-2.5 pr-3 font-medium" data-testid="representante-nome">{r.nome}</td>
                  <td className="py-2.5 pr-3 whitespace-nowrap">{formatarWhatsApp(r.whatsapp)}</td>
                  <td className="py-2.5 pr-3 break-all">{r.email ?? "—"}</td>
                  <td className="py-2.5 pr-3">{pontosDeVenda(r)}</td>
                  <td className="py-2.5 pr-3 whitespace-nowrap">{r.marcas_que_vende ?? "—"}</td>
                  <td className="py-2.5 pr-3 whitespace-nowrap">{r.vende_por_mes ?? "—"}</td>
                  <td className="py-2.5 pr-3 text-[#7b7b78]">{r.origem}</td>
                  <td className="py-2.5 whitespace-nowrap">
                    <a
                      href={linkWhatsAppWeb(r.whatsapp)}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={`Abrir WhatsApp Web de ${r.nome}`}
                      className="inline-flex items-center rounded-md bg-[#25d366] px-3 py-1.5 text-[12px] font-medium text-white hover:bg-[#1fb257]"
                    >
                      WhatsApp Web
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
