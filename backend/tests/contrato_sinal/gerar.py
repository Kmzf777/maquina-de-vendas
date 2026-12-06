"""Gera a referência do contrato do sinal: o que `conversions.sweep.build_candidates` devolve,
numa árvore do backend, para os leads fixos de `casos.json`. Sem rede e sem banco (função pura).

Uso (a árvore de referência é a de produção, `origin/master`):

    git worktree add --detach <pasta> origin/master
    python tests/contrato_sinal/gerar.py <pasta>/backend tests/contrato_sinal/referencia_master.json

O teste `tests/test_contrato_sinal_2026_12_05.py` compara a árvore atual com esse arquivo.
A árvore de referência antiga não conhece `ramo`/`clicado`/`regra`: só recebe o que aceita.
"""
import inspect
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CHAVES = ("CONVERSIONS_QUALIFIED_RULE", "CONVERSIONS_META_PURCHASE_WINDOW_DAYS",
          "CONVERSIONS_BACKFILL_DAYS", "CONVERSIONS_OPPORTUNITY_ENABLED")


def rodar(build_candidates, dados: dict) -> dict:
    """`{nome do caso: [linhas ordenadas por dedupe_key]}` com as chaves de ambiente no padrão."""
    aceita = inspect.signature(build_candidates).parameters
    now = datetime.fromisoformat(dados["now"])
    saida = {}
    for c in dados["casos"]:
        opp = datetime.fromisoformat(c["opportunity_at"]) if c.get("opportunity_at") else None
        kw = {k: c.get(k) for k in ("ramo", "clicado") if k in aceita}
        linhas = build_candidates(lead=c["lead"], entradas=c["entradas"], sales=c["sales"],
                                  opportunity_at=opp, values={}, now=now, **kw)
        saida[c["nome"]] = sorted(linhas, key=lambda r: r["dedupe_key"])
    return saida


def main() -> None:
    backend, destino = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    sys.path.insert(0, str(backend))
    os.environ.update(SUPABASE_URL="http://127.0.0.1:9", SUPABASE_SERVICE_KEY="invalid",
                      REDIS_URL="redis://127.0.0.1:9", GEMINI_API_KEY="test-key",
                      SUPABASE_JWT_SECRET="test-jwt-secret-32-chars-minimum!")
    for k in CHAVES:
        os.environ.pop(k, None)
    from app.conversions.sweep import build_candidates
    dados = json.loads((AQUI / "casos.json").read_text(encoding="utf-8"))
    commit = subprocess.run(["git", "-C", str(backend), "rev-parse", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    destino.write_text(json.dumps({"commit": commit, "linhas": rodar(build_candidates, dados)},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"referência de {commit[:8]} gravada em {destino}")


if __name__ == "__main__":
    main()
