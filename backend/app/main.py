import asyncio
import logging
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from app.config import settings
from app.buffer.flusher import run_flusher
from app.buffer.recovery import recover_orphaned_buffers
from app.logging_setup import setup_logging
from app.observability import init_sentry
from app.watchdog.service import run_watchdog
from app.whatsapp.meta import close_shared_client

setup_logging()
init_sentry()

logger = logging.getLogger(__name__)


async def _wait_for_redis(redis: aioredis.Redis, max_wait: float = 30.0) -> None:
    """Espera o Redis aceitar conexões antes de prosseguir o startup.

    No Windows/WSL2, o Docker pode levar vários segundos para mapear a porta 6379 no
    host no primeiro boot. `aioredis.from_url` é preguiçoso (não conecta), então o
    primeiro comando real falharia com ConnectionRefusedError [WinError 1225] e
    derrubaria o FastAPI ("Application startup failed"). Aqui fazemos PING com backoff
    por até max_wait segundos (≈6-8 tentativas) antes de desistir, dando tempo ao WSL2.
    """
    loop = asyncio.get_event_loop()
    deadline = loop.time() + max_wait
    attempt = 0
    while True:
        attempt += 1
        try:
            await redis.ping()
            if attempt > 1:
                logger.info("Redis disponível após %d tentativa(s)", attempt)
            return
        except Exception as e:
            if loop.time() >= deadline:
                logger.error(
                    "Redis indisponível após %.0fs — abortando startup: %s", max_wait, e
                )
                raise
            delay = min(1.0 * attempt, 2.0)
            logger.warning(
                "Redis ainda não pronto (tentativa %d): %s — retry em %.1fs",
                attempt, e, delay,
            )
            await asyncio.sleep(delay)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.redis = aioredis.from_url(
        settings.redis_url, decode_responses=True,
        socket_connect_timeout=5, socket_timeout=5,
    )
    # Tolerância à inicialização: aguarda o Redis aceitar conexões (Docker/Windows
    # pode demorar a expor a porta) antes do primeiro comando real.
    await _wait_for_redis(app.state.redis)
    # Default buffer ON; can be overridden in Redis via POST /api/buffer.
    # setnx only sets the key if it does NOT exist — preserves runtime toggles across restarts.
    await app.state.redis.setnx("config:buffer_enabled", "1")

    await recover_orphaned_buffers(app.state.redis, require_no_deadline=False, source="startup")

    # Espelho visual do motor de follow-up no builder de Cadências (fail-open: o sync
    # loga warning e segue — a API nunca deixa de subir por causa da representação).
    from app.campaigns.system_cadence import sync_valeria_cadence_campaign
    await asyncio.to_thread(sync_valeria_cadence_campaign)

    # Esteiras do vendedor: cria as 4 campanhas que ainda não existem, em `draft`.
    # Ao contrário do espelho acima, o seed NÃO re-sincroniza — campanha já criada é
    # território do dono (prazo, template e etapa saem da tela `/campanhas > Esteiras`).
    # Mesmo fail-soft: a API nunca deixa de subir por causa do seed.
    try:
        from app.campaigns.esteiras import seed_esteiras
        await asyncio.to_thread(seed_esteiras)
    except Exception as exc:
        logger.error("[STARTUP] seed das esteiras falhou: %s", exc)

    # NAO ha seed das esteiras do Joao aqui, e isso e deliberado (18/09/2026). As 6
    # esteiras-campanha da reuniao de 10/09 foram descartadas: `engine._guard_broken`
    # cancela a matricula quando o card sai da coluna que o gatilho vigia, e a ata
    # manda mover o card no primeiro toque — a esteira de Reposicao morria no toque 1,
    # e o motor nao distingue "o vendedor moveu" de "a propria esteira moveu". O
    # follow-up do Joao passou a rodar como novos `job_type` no scheduler que ja
    # existe (docs/superpowers/specs/2026-09-18-motor-followup-joao-design.md).
    # As 6 linhas que o seed ja criou saem por `scripts/apaga_esteiras_joao.sql`,
    # aplicado a mao — so apagar as linhas nao bastaria enquanto este seed existisse,
    # porque ele as recriava a cada start da API.

    flusher_task = asyncio.create_task(run_flusher(app))
    watchdog_task = asyncio.create_task(run_watchdog(app))

    yield

    flusher_task.cancel()
    try:
        await flusher_task
    except asyncio.CancelledError:
        pass

    watchdog_task.cancel()
    try:
        await watchdog_task
    except asyncio.CancelledError:
        pass

    await close_shared_client()
    await app.state.redis.close()


app = FastAPI(title="ValerIA", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# CORS próprio do webhook de representantes (formulário do site). Adicionado DEPOIS do global
# para rodar antes dele: o global recusaria o preflight da origem do site.
from app.representantes.router import RepresentanteCorsMiddleware
from app.representantes.router import router as representantes_router

app.add_middleware(RepresentanteCorsMiddleware)

# --- Routers ---
from app.webhook.router import router as webhook_router
from app.webhook.meta_router import router as meta_webhook_router
from app.leads.router import router as leads_router
from app.leads.router_lead_bom import router as lead_bom_router
from app.broadcast.router import router as broadcast_router
# app.stats.router (agregação client-side truncada pelo max-rows=1000) e
# app.outbound (dispatch manual vestigial) deletados na limpeza de arquitetura
# 12/07 (Card 1) — /api/stats/* é servido pelas rotas Next.js via RPCs SQL.
from app.stats.pricing_router import router as pricing_router
from app.channels.router import router as channels_router
from app.agent_profiles.router import router as agent_profiles_router
from app.conversations.router import router as conversations_router
from app.dev_router.router import router as dev_router
from app.templates.router import router as templates_router
from app.follow_up.router import router as follow_up_router
from app.follow_up.api import router as cadence_api_router
from app.campaigns.router import router as campaigns_router
from app.campaigns.conversions_router import router as conversions_router
from app.conversions.router import router as conversions_ads_router
from app.campaigns.traffic_router import router as traffic_router
from app.campaigns.jornada_router import router as jornada_router
from app.automation.router import router as automation_router
from app.lp_webhook.router import router as lp_webhook_router
from app.fx.router import router as fx_router
from app.bling.webhook_router import router as bling_webhook_router
from app.bling.router import router as bling_router
from app.agente_pedidos.router import router as agente_pedidos_router
from app.quotes.router import router as quotes_router
from app.button_flow.valeria_flow_router import router as valeria_flow_router

app.include_router(webhook_router)
app.include_router(meta_webhook_router)
app.include_router(leads_router)
app.include_router(lead_bom_router)
app.include_router(broadcast_router)
app.include_router(pricing_router)
app.include_router(channels_router)
app.include_router(agent_profiles_router)
app.include_router(conversations_router)
app.include_router(dev_router)
app.include_router(templates_router)
app.include_router(follow_up_router)
app.include_router(cadence_api_router)
app.include_router(campaigns_router)
app.include_router(conversions_router)
app.include_router(conversions_ads_router)
app.include_router(traffic_router)
app.include_router(jornada_router)
app.include_router(automation_router)
app.include_router(lp_webhook_router)
app.include_router(fx_router)
app.include_router(bling_webhook_router)
app.include_router(bling_router)
app.include_router(agente_pedidos_router)
from app.feed.router import router as agente_feed_router  # noqa: E402
app.include_router(agente_feed_router)
app.include_router(quotes_router)
app.include_router(valeria_flow_router)
app.include_router(representantes_router)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/debug/agent")
async def debug_agent():
    """Diagnostic endpoint: tests Gemini connectivity and agent pipeline."""
    import traceback

    result = {"gemini_key_set": bool(settings.gemini_api_key)}

    try:
        from app.agent.gemini_client import generate, user_content

        resp = await generate(
            "gemini-2.5-flash",
            contents=[user_content("ping")],
            max_output_tokens=8,
            thinking_off=True,
        )
        result["gemini_test"] = "ok"
        result["gemini_response"] = resp.text
    except Exception as e:
        result["gemini_test"] = "error"
        result["gemini_error"] = str(e)
        result["gemini_traceback"] = traceback.format_exc()

    try:
        from app.agent.orchestrator import run_agent
        conv = {
            "id": "00000000-0000-0000-0000-000000000000",
            "stage": "secretaria",
            "leads": {"id": "00000000-0000-0000-0000-000000000001", "name": None, "phone": "5500000000000"},
        }
        resp = await run_agent(conv, "ping de diagnostico")
        result["agent_test"] = "ok"
        result["agent_response"] = resp[:100]
    except Exception as e:
        result["agent_test"] = "error"
        result["agent_error"] = str(e)
        result["agent_traceback"] = traceback.format_exc()

    return result


# --- Buffer toggle API ---

@app.get("/api/buffer")
async def get_buffer_status(request: Request):
    r = request.app.state.redis
    val = await r.get("config:buffer_enabled")
    enabled = val != "0"
    return {"enabled": enabled}


@app.post("/api/buffer")
async def set_buffer_status(request: Request):
    body = await request.json()
    r = request.app.state.redis
    enabled = body.get("enabled", True)
    await r.set("config:buffer_enabled", "1" if enabled else "0")
    return {"enabled": enabled}


# --- Web dashboard ---

@app.get("/web", response_class=HTMLResponse)
async def web_dashboard():
    return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ValerIA - Painel</title>
    <script src="https://unpkg.com/react@18/umd/react.production.min.js"></script>
    <script src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js"></script>
    <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
               background: #0a0a0a; color: #fafafa; min-height: 100vh;
               display: flex; align-items: center; justify-content: center; }
        .card { background: #18181b; border: 1px solid #27272a; border-radius: 16px;
                padding: 40px; width: 400px; text-align: center; }
        .logo { font-size: 32px; font-weight: 700; margin-bottom: 8px; }
        .logo span { color: #22c55e; }
        .subtitle { color: #71717a; font-size: 14px; margin-bottom: 32px; }
        .toggle-section { display: flex; align-items: center; justify-content: space-between;
                          background: #09090b; border: 1px solid #27272a; border-radius: 12px;
                          padding: 20px 24px; margin-bottom: 16px; }
        .toggle-label { font-size: 16px; font-weight: 500; }
        .toggle-status { font-size: 13px; color: #71717a; margin-top: 4px; }
        .toggle-status.on { color: #22c55e; }
        .toggle-status.off { color: #ef4444; }
        .switch { position: relative; width: 56px; height: 30px; cursor: pointer; }
        .switch input { opacity: 0; width: 0; height: 0; }
        .slider { position: absolute; top: 0; left: 0; right: 0; bottom: 0;
                  background: #3f3f46; border-radius: 30px; transition: 0.3s; }
        .slider:before { content: ""; position: absolute; height: 22px; width: 22px;
                         left: 4px; bottom: 4px; background: white; border-radius: 50%; transition: 0.3s; }
        input:checked + .slider { background: #22c55e; }
        input:checked + .slider:before { transform: translateX(26px); }
    </style>
</head>
<body>
    <div id="root"></div>
    <script type="text/babel">
        const { useState, useEffect } = React;
        function App() {
            const [bufferOn, setBufferOn] = useState(false);
            const [loading, setLoading] = useState(true);
            useEffect(() => {
                fetch('/api/buffer').then(r => r.json())
                    .then(d => { setBufferOn(d.enabled); setLoading(false); })
                    .catch(() => setLoading(false));
            }, []);
            const toggle = async () => {
                const next = !bufferOn;
                setBufferOn(next);
                await fetch('/api/buffer', {
                    method: 'POST', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({enabled: next}),
                });
            };
            if (loading) return <div className="card"><p>Carregando...</p></div>;
            return (
                <div className="card">
                    <div className="logo">Valer<span>IA</span></div>
                    <p className="subtitle">Painel de Controle</p>
                    <div className="toggle-section">
                        <div style={{textAlign: 'left'}}>
                            <div className="toggle-label">Buffer de Mensagens</div>
                            <div className={"toggle-status " + (bufferOn ? "on" : "off")}>
                                {bufferOn ? "Ativado — agrupa mensagens" : "Desativado — processa imediatamente"}
                            </div>
                        </div>
                        <label className="switch">
                            <input type="checkbox" checked={bufferOn} onChange={toggle} />
                            <span className="slider"></span>
                        </label>
                    </div>
                </div>
            );
        }
        ReactDOM.createRoot(document.getElementById('root')).render(<App />);
    </script>
</body>
</html>"""
