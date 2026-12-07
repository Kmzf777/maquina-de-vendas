import { PainelPesquisas } from "@/components/pesquisas/painel-pesquisas";

/** Pesquisa de perda, NPS e kit (S17). Aberta ao vendedor e ao administrador. */
export default function PesquisasPage() {
  return (
    <div className="p-4 md:p-6 max-w-[1100px]">
      <PainelPesquisas />
    </div>
  );
}
