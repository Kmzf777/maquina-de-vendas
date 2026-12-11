"""Fakes dos testes da central: Redis com lpop, provider do WhatsApp e Gemini."""
from app.agent.gemini_client import FunctionCall, GenerateResult, UsageMetadata

ADMIN = "553498861441"


class Redis(dict):
    async def get(self, k): return super().get(k)
    async def set(self, k, v, ex=None, **_): self[k] = v
    async def delete(self, *ks): [self.pop(k, None) for k in ks]
    async def rpush(self, k, *vs): self.setdefault(k, []).extend(vs)
    async def lrange(self, k, a, b): return list(super().get(k, []))
    async def lpop(self, k):
        lst = super().get(k) or []
        return lst.pop(0) if lst else None


class Provider:
    def __init__(self):
        self.enviados = []
        self.midia = (b"OGG", "audio/ogg; codecs=opus")

    async def send_text(self, to, body): self.enviados.append(("texto", to, body)); return {"messages": [{}]}
    async def send_interactive_buttons(self, to, body, buttons, image_url=None):
        self.enviados.append(("botoes", to, body, list(buttons))); return {"messages": [{}]}
    async def send_image_bytes(self, to, image_bytes, mimetype="image/png", caption=None):
        self.enviados.append(("imagem", to, caption)); return {"messages": [{}]}
    async def send_template(self, to, template_name, components=None, language_code="pt_BR"):
        self.enviados.append(("template", to, template_name)); return {"messages": [{}]}
    async def download_media(self, media_id):
        if isinstance(self.midia, Exception):
            raise self.midia
        return self.midia


class Gemini:
    """`generate` falso: devolve as respostas da fila, na ordem; Exception na fila é levantada."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    async def __call__(self, model, **kw):
        self.chamadas.append({"model": model, **kw})
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def texto(t: str) -> GenerateResult:
    return GenerateResult(content=None, text=t, usage_metadata=UsageMetadata(prompt_token_count=100, candidates_token_count=20))


def chamada(nome: str, **args) -> GenerateResult:
    return GenerateResult(content=None, text=None, function_calls=[FunctionCall(name=nome, args=args)],
                          usage_metadata=UsageMetadata(prompt_token_count=100, candidates_token_count=20))
