# backend/scripts/f8_alertas_auto_resolver.py
"""F8, decisão 50: fecha em lote os alertas cuja condição já sumiu.

Sem argumento é SIMULAÇÃO: só conta, por tipo e motivo, e não grava nada.
A mesma contagem sai de `scripts/f8/simulacao_alertas.sql` (só leitura, pelo psql).

Onde roda: a imagem da API NÃO leva esta pasta. Na VPS, pelo executor, que guarda a saída
(inclusive o instante do lote, que é a chave para desfazer):

    scripts/f8/acerto.sh f8_alertas_auto_resolver            # simulação
    scripts/f8/acerto.sh f8_alertas_auto_resolver --aplicar  # grava (só com o ok do Rafael)

Todos os alertas do lote levam o mesmo `resolved_at`, impresso no fim. Para desfazer:
    update system_alerts set resolved = false, resolved_at = null where resolved_at = '<instante>';
"""
import json
import sys

from app.alerts.auto_resolve import resolver_alertas


def main() -> None:
    aplicar = "--aplicar" in sys.argv[1:]
    resultado = resolver_alertas(aplicar=aplicar)
    print("APLICADO" if aplicar else "SIMULACAO (nada foi gravado)")
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
