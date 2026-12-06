#!/usr/bin/env python3
"""Desfaz UMA fusão de leads duplicados feita por `mesclar_duplicados_telefone.py`.

POR QUE EXISTE: a fusão apaga o lead duplicado e não tinha desfazer (validação de 04/12/2026:
"restauração manual, nunca ensaiada"). Mas ela deixa tudo o que é preciso:
  - no banco, o evento `lead_events` de tipo `mesclagem` (dedupe_key `mesclagem:<duplicado>`), com
    o lead duplicado inteiro (`metadata.duplicado`) e a lista do que foi movido, fundido, apagado
    por colisão e cancelado (`metadata.movidos`);
  - no arquivo `backup-<data>.json` da rodada, o estado anterior do lead que fica
    (`sobrevivente_antes`) e as linhas completas dos follow-ups e matrículas do duplicado.

O QUE ELE DEVOLVE (uma transação só):
  1. o lead que fica volta a ter os campos de antes (telefone, notas, opt-out, metadata…);
  2. o lead duplicado renasce, com o mesmo id;
  3. a conversa apagada renasce, com o mesmo id; a conversa que ficou volta ao estado de antes;
     as mensagens (e vendas, follow-ups, orçamentos) que tinham ido para ela voltam;
  4. tudo o que tinha trocado de lead (cards, vendas, eventos, notas, mensagens…) volta;
  5. o que foi apagado por colisão renasce; o que foi cancelado volta ao status do backup;
  6. o evento `mesclagem` é apagado.

O QUE ELE NÃO DEVOLVE (dito com franqueza):
  - o que aconteceu DEPOIS da fusão no lead que ficou: mensagem nova, card movido, venda nova,
    campo editado. Mensagem nova fica na conversa do lead que ficou; campo editado é sobrescrito
    pelo valor de antes da fusão. Quanto mais tempo passa, menos fiel é a volta;
  - evento de conversão que tenha sido enviado à Meta ou ao Google por causa da fusão;
  - linhas que o evento não lista (tabela criada depois e que a fusão não conhecia).
  Por isso: restaurar logo, e conferir o lead na mão depois.

Os gatilhos ficam desligados dentro da transação (`session_replication_role = replica`), para a
volta não gerar evento novo na linha do tempo nem mexer em data de etapa. Isso exige superusuário
(`supabase_admin` em produção). Com `--com-gatilhos` roda como usuário comum.

USO (simulação é o padrão: só imprime o SQL):
  python3 scripts/leads/restaurar_fusao_telefone.py \\
      --psql "docker exec -i <supabase_db> psql -U supabase_admin -d postgres" \\
      --backup /caminho/backup-AAAAMMDD-HHMMSS.json --duplicado <uuid>
  ... --aplicar        # executa (SÓ com o ok do Rafael)

ENSAIO: 06/12/2026, banco de rascunho `s2fusao` do contêiner `crm-scratch-pg-7b143561` (estrutura
de produção, um grupo copiado). Depois de fundir e restaurar, as tabelas ficaram idênticas às de
antes, linha a linha. Nunca foi executado em produção. Só stdlib.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

# Registros do evento que NÃO são nome de tabela, e o que cada um desfaz.
_REAPONTADAS = {"sales_reapontadas": "sales", "follow_up_jobs_reapontados": "follow_up_jobs",
                "messages_archive_reapontadas": "messages_archive", "quotes_reapontadas": "quotes"}
_ESPECIAIS = {"conversas_fundidas", "conversas_apagadas", "messages_fundidas", *_REAPONTADAS}


def _ident(nome):
    if not isinstance(nome, str) or not _IDENT.match(nome):
        raise ValueError(f"nome de tabela ou coluna inesperado no evento: {nome!r}")
    return nome


def _uuid(valor):
    if not isinstance(valor, str) or not _UUID.match(valor):
        raise ValueError(f"id inesperado: {valor!r}")
    return valor.lower()


def _lit(valor):
    """Literal SQL de um valor simples."""
    if valor is None:
        return "null"
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, (int, float)):
        return str(valor)
    return "'" + str(valor).replace("'", "''") + "'"


def _json(valor):
    return "'" + json.dumps(valor, ensure_ascii=False).replace("'", "''") + "'::jsonb"


def _colunas(tabela, linha, colunas):
    """Colunas de `linha` que existem em `tabela` e podem ser gravadas (as calculadas ficam fora)."""
    reais = colunas.get(tabela)
    if not reais:
        raise ValueError(f"não sei as colunas de {tabela}: não dá para restaurar com segurança")
    return [_ident(c) for c in reais if c in linha]


def _inserir(tabela, linha, colunas):
    cols = _colunas(tabela, linha, colunas)
    lista = ", ".join(cols)
    return (f"insert into public.{_ident(tabela)} ({lista})\n  select {lista}"
            f" from jsonb_populate_record(null::public.{tabela}, {_json({c: linha[c] for c in cols if c in linha})});")


def _voltar_linha(tabela, alias, linha, colunas, onde):
    cols = [c for c in _colunas(tabela, linha, colunas) if c != "id"]
    return (f"update public.{_ident(tabela)} {alias} set ({', '.join(cols)}) =\n"
            f"  (select {', '.join('r.' + c for c in cols)}"
            f" from jsonb_populate_record(null::public.{tabela}, {_json({c: linha[c] for c in cols if c in linha})}) r)\n"
            f"{onde};")


def _onde_chave(chave):
    """Filtro de UMA chave composta gravada no evento ({coluna: valor})."""
    partes = []
    for coluna, valor in sorted(chave.items()):
        if valor is None:
            partes.append(f"{_ident(coluna)} is null")
        elif isinstance(valor, (dict, list)):
            partes.append(f"{_ident(coluna)} = {_json(valor)}")
        else:
            partes.append(f"{_ident(coluna)} = {_lit(valor)}")
    return "(" + " and ".join(partes) + ")"


def sql_restaurar(*, sobrevivente, duplicado, evento, antes, backup, colunas, com_gatilhos=False):
    """SQL (uma transação) que desfaz a fusão de `duplicado` em `sobrevivente`. Puro.

    `evento` = `lead_events.metadata` do evento `mesclagem`; `antes` = `sobrevivente_antes` do
    backup; `backup` = o grupo do backup (linhas completas de follow_up_jobs e
    campaign_enrollments); `colunas` = {tabela: colunas graváveis} do banco.
    """
    s, d = _uuid(sobrevivente), _uuid(duplicado)
    lead_dup = evento.get("duplicado") or {}
    movidos = evento.get("movidos") or {}
    if _uuid(str(lead_dup.get("id"))) != d or _uuid(str(antes.get("id"))) != s:
        raise ValueError("evento ou backup não são deste par de leads")
    for nome in movidos:
        if nome in _ESPECIAIS:
            continue
        _ident(nome[:-len("_apagados")] if nome.endswith("_apagados") else
               nome[:-len("_cancelados")] if nome.endswith("_cancelados") else nome)

    sql = ["begin;", "set local lock_timeout = '5s';"]
    if not com_gatilhos:
        # Sem gatilhos: a volta não gera evento novo nem mexe em data de etapa. Pede superusuário.
        sql.append("set local session_replication_role = replica;")
    sql += [
        "do $$ begin",
        f"  if not exists (select 1 from public.lead_events where dedupe_key = 'mesclagem:{d}') then",
        "    raise exception 'evento da fusao nao encontrado: ja restaurado, ou id errado';",
        "  end if;",
        f"  if exists (select 1 from public.leads where id = '{d}') then",
        "    raise exception 'o lead duplicado ja existe: nada a restaurar';",
        "  end if;",
        f"  if not exists (select 1 from public.leads where id = '{s}') then",
        "    raise exception 'o lead que ficou nao existe mais';",
        "  end if;",
        "end $$;",
        f"select 1 from public.leads where id = '{s}' for update;",
        # 1. o lead que fica volta ao estado de antes (libera o telefone, que é único)
        _voltar_linha("leads", "l", antes, colunas, f"where l.id = '{s}'"),
        # 2. o duplicado renasce
        _inserir("leads", lead_dup, colunas),
    ]
    # 3. conversas apagadas renascem; a que ficou volta ao estado de antes
    for conversa in movidos.get("conversas_apagadas") or []:
        sql.append(_inserir("conversations", conversa, colunas))
    for fusao in movidos.get("conversas_fundidas") or []:
        para = _uuid(fusao["para"])
        sql.append(_voltar_linha("conversations", "c", fusao["para_antes"], colunas,
                                 f"where c.id = '{para}'"))
    for m in movidos.get("messages_fundidas") or []:
        sql.append(f"update public.messages set conversation_id = '{_uuid(m['de'])}',"
                   f" lead_id = {_lit(m.get('lead_id'))} where id = '{_uuid(m['id'])}';")
    for registro, tabela in _REAPONTADAS.items():
        for linha in movidos.get(registro) or []:
            sql.append(f"update public.{tabela} set conversation_id = '{_uuid(linha['de'])}'"
                       f" where id = {_lit(linha['id'])};")
    # 4. o que trocou de lead volta para o duplicado
    for nome in sorted(movidos):
        if nome in _ESPECIAIS or nome.endswith("_apagados") or nome.endswith("_cancelados"):
            continue
        tabela, chaves = _ident(nome), movidos[nome] or []
        simples = [c for c in chaves if not isinstance(c, dict)]
        compostas = [c for c in chaves if isinstance(c, dict)]
        if simples:
            ids = ", ".join(_lit(c) for c in simples)
            sql.append(f"update public.{tabela} set lead_id = '{d}' where lead_id = '{s}'"
                       f" and id in ({ids});")
        if compostas:
            filtro = " or ".join(_onde_chave(c) for c in compostas)
            sql.append(f"update public.{tabela} set lead_id = '{d}' where lead_id = '{s}'"
                       f" and {filtro};")
    # 5. apagados por colisão renascem; cancelados voltam ao status do backup
    for nome in sorted(movidos):
        if nome.endswith("_apagados"):
            tabela = _ident(nome[:-len("_apagados")])
            for linha in movidos[nome] or []:
                sql.append(_inserir(tabela, linha, colunas))
        elif nome.endswith("_cancelados"):
            tabela = _ident(nome[:-len("_cancelados")])
            originais = {str(l.get("id")): l for l in (backup.get(tabela) or [])}
            for chave in movidos[nome] or []:
                original = originais.get(str(chave))
                if original is None:
                    raise ValueError(f"{tabela} {chave}: cancelado na fusão e sem linha no backup;"
                                     " não sei o status de antes")
                sets = [f"status = {_lit(original.get('status'))}"]
                if "cancel_reason" in (colunas.get(tabela) or []):
                    sets.append(f"cancel_reason = {_lit(original.get('cancel_reason'))}")
                sql.append(f"update public.{tabela} set {', '.join(sets)} where id = {_lit(chave)};")
    # 6. o registro da fusão sai por último
    sql.append(f"delete from public.lead_events where dedupe_key = 'mesclagem:{d}';")
    sql.append("commit;")
    return "\n".join(sql) + "\n"


class _Psql:
    def __init__(self, comando):
        self.cmd = shlex.split(comando)

    def rodar(self, sql, extra=("-At",)):
        r = subprocess.run(self.cmd + ["-X", "-q", "-v", "ON_ERROR_STOP=1", *extra],
                           input=sql, text=True, capture_output=True, encoding="utf-8")
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip())
        return r.stdout


def _ler_colunas(db):
    saida = db.rodar("select table_name || '|' || string_agg(column_name, ',' order by ordinal_position)"
                     " from information_schema.columns where table_schema = 'public'"
                     " and is_generated = 'NEVER' group by table_name;")
    return {l.split("|", 1)[0]: l.split("|", 1)[1].split(",") for l in saida.splitlines() if "|" in l}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Desfaz uma fusão de leads duplicados.")
    ap.add_argument("--psql", default=os.environ.get("MESCLAR_PSQL"), required=False)
    ap.add_argument("--backup", required=True, help="backup-<data>.json da rodada que fundiu")
    ap.add_argument("--duplicado", required=True, help="id do lead que foi apagado na fusão")
    ap.add_argument("--aplicar", action="store_true", help="executa (sem isto, só imprime o SQL)")
    ap.add_argument("--com-gatilhos", action="store_true",
                    help="não desliga os gatilhos (para rodar sem superusuário)")
    args = ap.parse_args(argv)
    if not args.psql:
        ap.error("informe --psql (ou MESCLAR_PSQL)")
    d = _uuid(args.duplicado)
    with open(args.backup, encoding="utf-8") as f:
        grupos = json.load(f)
    grupo = next((g for g in grupos if str((g.get("lead") or {}).get("id")).lower() == d), None)
    if grupo is None:
        raise SystemExit(f"o backup {args.backup} não tem o lead {d}")
    db = _Psql(args.psql)
    evento = db.rodar(f"select metadata::text from public.lead_events where dedupe_key = 'mesclagem:{d}';").strip()
    if not evento:
        raise SystemExit(f"evento mesclagem:{d} não encontrado no banco (já restaurado?)")
    sql = sql_restaurar(sobrevivente=grupo["sobrevivente"], duplicado=d, evento=json.loads(evento),
                        antes=grupo["sobrevivente_antes"], backup=grupo, colunas=_ler_colunas(db),
                        com_gatilhos=args.com_gatilhos)
    if not args.aplicar:
        print(sql)
        print("-- SIMULAÇÃO: nada foi executado. Use --aplicar (só com o ok do Rafael).", file=sys.stderr)
        return 0
    db.rodar(sql)
    print(json.dumps({"restaurado": d, "sobrevivente": grupo["sobrevivente"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
