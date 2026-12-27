"""Technical AI readiness index of a site, from 0 to 100.

Scored checks and weights: llms.txt 25, robots.txt and AI bots 30, entity schema on
the home page 25, meta description 5, declared signal for AI agents 15, and visible
FAQ x FAQPage parity 3 (only when there is a FAQPage). PASS is worth the full weight,
PARTIAL half, FAIL zero. An advanced block is informative and not scored. The edge
probes request the home page with the public User-Agent of three AI bots.

Limitations: the weights are the author's, and the score is not a prediction of
citation by any AI. HTML is read with regular expressions, with no JavaScript. The
probes leave from your IP: a CDN that verifies bots by IP may block the probe
without blocking the real bot.
"""
from __future__ import annotations

import html as html_lib
import json
import re
import time
from urllib.parse import urlsplit

from .. import net
from ._html import load_bots

TIMEOUT = 10
ROTULO = {"pass": "PASS", "partial": "PARTIAL", "fail": "FAIL", "skip": "SKIP"}

BLOCO_JSONLD = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
TIPOS_ORG = {"organization", "localbusiness", "corporation", "professionalservice",
             "legalservice", "store"}
TIPOS_EXTRA = ("faqpage", "article", "blogposting", "website", "breadcrumblist",
               "product", "service")
ROBOS_BORDA = (
    ("gptbot", "Response to GPTBot (OpenAI)",
     "Mozilla/5.0 (compatible; GPTBot/1.0; +https://openai.com/gptbot)"),
    ("claudebot", "Response to ClaudeBot (Anthropic)",
     "Mozilla/5.0 (compatible; ClaudeBot/1.0; +https://www.anthropic.com/claude-bot)"),
    ("perplexitybot", "Response to PerplexityBot (Perplexity)",
     "Mozilla/5.0 (compatible; PerplexityBot/1.0; +https://perplexity.ai/perplexitybot)"),
)


# --------------------------------------------------------------------- network
class Cliente:
    """Requests with a delay and one retry on 429."""

    def __init__(self, session, delay: float) -> None:
        self.delay = max(0.0, delay)
        self.sessao = session
        self._ultima = 0.0
        self.log_429: list[str] = []
        self.notes: list[str] = []

    def get(self, url: str, ua: str = net.USER_AGENT, accept: str = "*/*",
            max_bytes: int = 65536, max_redirects: int = 3) -> dict:
        for tentativa in (1, 2):
            falta = self.delay - (time.monotonic() - self._ultima)
            if falta > 0:
                self.sessao.pause(falta)
            self.sessao.max_redirects = max_redirects
            try:
                resp = self.sessao.get(url, headers={"User-Agent": ua, "Accept": accept},
                                       timeout=TIMEOUT, max_bytes=max_bytes)
            except net.RequestException as exc:
                self._ultima = time.monotonic()
                self.notes.append(f"{url}: {exc}")
                return {"ok": False, "code": 0, "ctype": "", "body": ""}
            self._ultima = time.monotonic()
            if resp.status_code == 429 and tentativa == 1:
                espera = resp.headers.get("Retry-After", "")
                self.sessao.pause(min(int(espera) if espera.isdigit() else 5, 30))
                continue
            if resp.status_code == 429:
                self.log_429.append(url)
            break
        ctype = resp.headers.get("Content-Type", "").lower()
        return {"ok": True, "code": resp.status_code, "ctype": ctype,
                "body": net.decode_html(resp.content, ctype)}


# ------------------------------------------------------------ utilities
def carrega_bots() -> dict[str, str]:
    """Lowercase agent -> "busca" (counts in the score) or "outro".

    Only a search or user-access agent with an official page counts."""
    return {b["user_agent"].lower():
            "busca" if b["categoria"] == "busca" and b.get("papel") != "nao_confirmado" else "outro"
            for b in load_bots()}


def nos_jsonld(html: str) -> list[dict]:
    nos: list[dict] = []
    for bloco in BLOCO_JSONLD.findall(html or ""):
        try:
            dado = json.loads(bloco.strip())
        except json.JSONDecodeError:
            continue
        candidatos = dado if isinstance(dado, list) else [dado]
        for d in candidatos:
            if not isinstance(d, dict):
                continue
            grafo = d.get("@graph") if isinstance(d.get("@graph"), list) else [d]
            nos.extend(n for n in grafo if isinstance(n, dict))
    return nos


def tipos_do_no(no: dict) -> list[str]:
    t = no.get("@type")
    if not t:
        return []
    return [str(x).lower() for x in (t if isinstance(t, list) else [t])]


def texto_visivel(html: str) -> str:
    sem_script = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html or "")
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"(?s)<[^>]+>", " ", sem_script))).strip()


def res(status: str, detalhe: str) -> dict:
    return {"status": status, "detail": detalhe}


# ---------------------------------------------------------- scored checks
def checa_llms(r: dict, home_html: str) -> dict:
    if not (r["ok"] and 200 <= r["code"] < 300):
        return res("fail", f"/llms.txt did not respond successfully (HTTP {r['code'] or 'no response'}).")
    txt = r["body"].strip()
    tamanho = len(txt.encode("utf-8"))
    if tamanho < 50:
        return res("fail", f"/llms.txt exists but has {tamanho} bytes (under 50).")
    tem_links = bool(re.search(r"\]\(https?://", txt)) or txt.count("http") >= 2
    marca = ""
    m = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)["\']', home_html, re.I)
    if m:
        marca = m.group(1).strip()
    else:
        mt = re.search(r"(?is)<title[^>]*>(.*?)</title>", home_html)
        if mt:
            titulo = html_lib.unescape(re.sub(r"<[^>]+>", "", mt.group(1)))
            marca = re.split(r"[|\-–—]", titulo)[0].strip()
    cita_marca = bool(marca) and marca.lower() in txt.lower()
    parece_auto = tamanho < 300 and not tem_links
    rotulo_marca = f'"{marca}"' if marca else "(brand not identified on the home page)"
    if tem_links and cita_marca:
        return res("pass", f"/llms.txt with {tamanho} bytes, absolute links and a mention of the brand {rotulo_marca}.")
    if parece_auto:
        return res("partial", f"/llms.txt is short ({tamanho} bytes) and has no links: the pattern of a generic file.")
    falta = "absolute links to the main pages" if not tem_links else f"a mention of the brand {rotulo_marca}"
    return res("partial", f"/llms.txt with {tamanho} bytes, but without {falta}.")


def checa_robots(r: dict, bots: dict[str, str]) -> dict:
    if not (r["ok"] and 200 <= r["code"] < 400):
        return res("partial", f"/robots.txt unavailable (HTTP {r['code'] or 'no response'}); "
                              "access for AI bots is not declared.")
    grupos: list[dict] = []
    atual = None
    for linha in r["body"].lower().splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#"):
            continue
        m = re.match(r"^user-agent\s*:\s*(.+)$", linha)
        if m:
            if atual is None or atual["has_rule"]:
                atual = {"agents": [], "disallow_root": False, "has_rule": False}
                grupos.append(atual)
            atual["agents"].append(m.group(1).strip())
            continue
        m = re.match(r"^disallow\s*:\s*(.*)$", linha)
        if atual is not None and m:
            atual["has_rule"] = True
            if m.group(1).strip() == "/":
                atual["disallow_root"] = True
        elif atual is not None and re.match(r"^allow\s*:", linha):
            atual["has_rule"] = True

    liberados, bloqueados, estrela_bloqueada = set(), set(), False
    for g in grupos:
        for ua in g["agents"]:
            if ua == "*" and g["disallow_root"]:
                estrela_bloqueada = True
            if ua in bots:
                (bloqueados if g["disallow_root"] else liberados).add(ua)

    # Blocking training is the owner's choice and does not remove the site from AI search: no FAIL.
    sem_efeito = {ua for ua in bloqueados if bots[ua] != "busca"}
    busca = bloqueados - sem_efeito
    nota = (" Blocked with no effect on the score (training, other purpose or agent with no official page): "
            + ", ".join(sorted(sem_efeito)) + ".") if sem_efeito else ""
    if busca:
        return res("fail", "Disallow: / for AI search bot(s) by name: " + ", ".join(sorted(busca)) + "." + nota)
    if estrela_bloqueada and not any(bots[ua] == "busca" for ua in liberados):
        return res("fail", "Disallow: / for User-agent: *, with no named exception for AI search bots." + nota)
    if liberados:
        return res("pass", f"{len(liberados)} AI bot(s) named without Disallow: /." + nota)
    if sem_efeito:
        return res("partial", "No AI search bot named; access depends on the generic rule." + nota)
    return res("partial", "No AI bot named; access depends on the generic rule.")


def checa_entidade(html: str) -> dict:
    if not BLOCO_JSONLD.search(html):
        return res("fail", "The home page has no JSON-LD block.")
    nos = nos_jsonld(html)
    org = next((n for n in nos if set(tipos_do_no(n)) & TIPOS_ORG), None)
    if org is None:
        if any(tipos_do_no(n) for n in nos):
            return res("partial", "There is JSON-LD, but no Organization/LocalBusiness node (or listed subtype).")
        return res("fail", "No entity node with a valid @type in the JSON-LD of the home page.")
    faltando = []
    if not org.get("name"):
        faltando.append("name")
    if not org.get("url"):
        faltando.append("url")
    if not (org.get("logo") or org.get("image")):
        faltando.append("logo/image")
    if not org.get("sameAs"):
        faltando.append("sameAs")
    if not (org.get("address") or org.get("telephone")):
        faltando.append("address/telephone")
    completos = 5 - len(faltando)
    if completos == 5:
        return res("pass", "Entity node with name, url, logo, sameAs and address/telephone.")
    if completos >= 3:
        return res("partial", f"Entity node with {completos} of 5 fields. Missing: " + ", ".join(faltando) + ".")
    return res("fail", f"Entity node with {completos} of 5 fields. Missing: " + ", ".join(faltando) + ".")


def checa_descricao(html: str) -> dict:
    ok = bool(re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\'][^"\']{20,}["\']', html, re.I)
              or re.search(r'<meta[^>]+content=["\'][^"\']{20,}["\'][^>]+name=["\']description["\']', html, re.I))
    return res("pass", "Meta description with 20 characters or more.") if ok else \
        res("fail", "No meta description (or under 20 characters).")


def checa_declaracao(html: str) -> dict:
    sinais = []
    if re.search(r'<link[^>]+rel=["\']alternate["\'][^>]+type=["\']text/plain["\']', html, re.I):
        sinais.append('link rel="alternate" type="text/plain"')
    if re.search(r'<meta[^>]+name=["\']ai-(content-declaration|summary)["\']', html, re.I):
        sinais.append("meta ai-content-declaration/ai-summary")
    if re.search(r'<link[^>]+rel=["\']mcp["\']', html, re.I):
        sinais.append('link rel="mcp"')
    if sinais:
        return res("pass", "Signal declared on the home page: " + "; ".join(sinais) + ".")
    return res("partial", 'No link rel="alternate" text/plain, meta ai-* or link rel="mcp" on the home page.')


def checa_faq(html: str) -> dict | None:
    perguntas = []
    for no in nos_jsonld(html):
        if "faqpage" in tipos_do_no(no):
            me = no.get("mainEntity")
            for q in (me if isinstance(me, list) else [me] if isinstance(me, dict) else []):
                if isinstance(q, dict) and q.get("name"):
                    perguntas.append(re.sub(r"\s+", " ", str(q["name"])).strip())
    if not perguntas:
        return None
    visivel = texto_visivel(html).lower()
    ausentes = [q for q in perguntas if q.lower() not in visivel]
    achadas = len(perguntas) - len(ausentes)
    if achadas == 0:
        return res("fail", f"{len(perguntas)} question(s) in the FAQPage and none in the visible text.")
    if ausentes:
        ex = '"; "'.join(ausentes[:2])
        return res("partial", f"{achadas} of {len(perguntas)} FAQPage question(s) in the visible text. "
                              f'Missing (e.g.): "{ex}".')
    return res("pass", f"All {len(perguntas)} FAQPage question(s) appear in the visible text.")


# ------------------------------------------------------------ advanced block
def avancado(origem: str, robots: str, llms: str, html: str, cli: Cliente, sondas: bool) -> list[dict]:
    av = []

    def item(i, rotulo, r):
        av.append({"id": i, "label": rotulo, **r})

    tem_sitemap = bool(re.search(r"^\s*sitemap\s*:", robots or "", re.I | re.M))
    item("sitemap", "Sitemap declared in robots.txt",
         res("pass", "Sitemap: line present.") if tem_sitemap else res("fail", "No Sitemap: line in robots.txt."))

    tem_cs = bool(re.search(r"content-signal\s*:", robots or "", re.I))
    item("content_signals", "Content Signals in robots.txt",
         res("pass", "Content-Signal directive present.") if tem_cs else res("partial", "No Content-Signal directive."))

    nos = nos_jsonld(html)
    tem_sameas = any(n.get("sameAs") for n in nos)
    item("sameas", "sameAs in JSON-LD",
         res("pass", "At least one node with sameAs.") if tem_sameas else res("partial", "No node with sameAs."))
    extras = sorted({t for n in nos for t in tipos_do_no(n) if t in TIPOS_EXTRA})
    item("schema_extra", "Schema beyond the entity",
         res("pass", "Types found: " + ", ".join(extras) + ".") if extras
         else res("partial", "None of the types " + ", ".join(TIPOS_EXTRA) + "."))

    tem_full = bool(re.search(r"llms-full\.txt", llms or "", re.I))
    item("llms_full", "llms-full.txt referenced in llms.txt",
         res("pass", "llms.txt points to llms-full.txt.") if tem_full
         else res("partial", "llms.txt does not mention llms-full.txt."))

    r = cli.get(origem + "/.well-known/mcp/server-card.json", accept="application/json",
                max_bytes=8192, max_redirects=2)
    ok = r["ok"] and 200 <= r["code"] < 300 and "json" in r["ctype"]
    item("mcp_card", "MCP Server Card (/.well-known/mcp/server-card.json)",
         res("pass", f"HTTP {r['code']}, {r['ctype'] or 'no content-type'}.") if ok
         else res("partial", f"Not found as JSON (HTTP {r['code'] or 'no response'})."))

    r = cli.get(origem + "/.well-known/ai-catalog.json", accept="application/json",
                max_bytes=16384, max_redirects=2)
    ok = r["ok"] and 200 <= r["code"] < 300 and "json" in r["ctype"]
    skills = ok and bool(re.search(r"agent[- ]?skill|skills", r["body"], re.I))
    item("ard", "Agent catalog (/.well-known/ai-catalog.json)",
         res("pass", f"HTTP {r['code']}, JSON" + (", with declared skills." if skills else ".")) if ok
         else res("partial", f"Not found as JSON (HTTP {r['code'] or 'no response'})."))

    r = cli.get(origem + "/", accept="text/markdown", max_bytes=4096, max_redirects=2)
    ok = r["ok"] and "markdown" in r["ctype"]
    item("markdown", "Markdown by negotiation (Accept: text/markdown)",
         res("pass", f"Content-Type returned: {r['ctype']}.") if ok
         else res("partial", f"Content-Type returned: {r['ctype'] or 'none'} (expected text/markdown)."))

    r = cli.get(origem + "/md/", max_bytes=4096, max_redirects=2)
    ok = r["ok"] and 200 <= r["code"] < 300 and ("markdown" in r["ctype"] or "text/plain" in r["ctype"])
    item("md_path", "/md/ route in text",
         res("pass", f"HTTP {r['code']}, {r['ctype']}.") if ok
         else res("partial", f"HTTP {r['code'] or 'no response'}, {r['ctype'] or 'no content-type'} "
                             "(expected 2xx in text/markdown or text/plain)."))

    for i, rotulo, ua in ROBOS_BORDA:
        if not sondas:
            item(i, rotulo, res("skip", "Edge probe turned off (--no-probes)."))
            continue
        r = cli.get(origem + "/", ua=ua, max_bytes=2048, max_redirects=2)
        if not r["ok"] or r["code"] == 0:
            item(i, rotulo, res("partial", "No response in this run (timeout or connection error)."))
        elif r["code"] in (403, 429) or r["code"] >= 500:
            item(i, rotulo, res("fail", f"HTTP {r['code']} for this User-Agent (possible block at the edge)."))
        else:
            item(i, rotulo, res("pass", f"HTTP {r['code']} for this User-Agent."))
    return av


# ----------------------------------------------------------------- run
def avalia(url: str, cli: Cliente, bots: dict[str, str], sondas: bool) -> dict:
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        url = "https://" + url
    net.split_url(url)
    p = urlsplit(url)
    origem = f"{p.scheme.lower()}://{p.netloc}"

    llms = cli.get(origem + "/llms.txt", max_bytes=65536)
    robots = cli.get(origem + "/robots.txt", max_bytes=65536)
    home = cli.get(origem + "/", max_bytes=1048576)
    if not home["ok"] or home["code"] == 0:
        return {"url": url, "origin": origem, "error": "The home page did not respond: " + (cli.notes[-1] if cli.notes else "no answer")}
    html = home["body"]

    checks = [
        {"id": "llms", "weight": 25, "label": "llms.txt (graded by quality)", **checa_llms(llms, html)},
        {"id": "robots", "weight": 30, "label": "robots.txt and AI bots", **checa_robots(robots, bots)},
        {"id": "entity", "weight": 25, "label": "Entity schema on the home page", **checa_entidade(html)},
        {"id": "description", "weight": 5, "label": "Meta description of the home page", **checa_descricao(html)},
        {"id": "declaration", "weight": 15, "label": "Declared signal for AI agents", **checa_declaracao(html)},
    ]
    faq = checa_faq(html)
    if faq:
        checks.append({"id": "faq_parity", "weight": 3, "label": "Visible FAQ x FAQPage parity", **faq})
    else:
        checks.append({"id": "faq_parity", "weight": 0, "label": "Visible FAQ x FAQPage parity",
                       **res("skip", "No FAQPage in the JSON-LD of the home page; not scored.")})

    total = sum(c["weight"] for c in checks if c["status"] != "skip")
    pontos = sum(c["weight"] if c["status"] == "pass" else c["weight"] / 2 if c["status"] == "partial" else 0
                 for c in checks if c["status"] != "skip")
    nota = int(round(pontos / total * 100)) if total else 0
    nivel = "high" if nota >= 75 else "medium" if nota >= 45 else "low"

    return {
        "url": url,
        "origin": origem,
        "http_home": home["code"],
        "score": nota,
        "level": nivel,
        "checks": checks,
        "advanced": avancado(origem, robots["body"] if robots["ok"] else "",
                             llms["body"] if llms["ok"] and 200 <= llms["code"] < 300 else "",
                             html, cli, sondas),
    }


def check(ctx, url: str, probes: bool = True, delay: float = 1.0) -> dict:
    cli = Cliente(ctx.session(), delay)
    r = avalia(url, cli, carrega_bots(), probes)
    if "error" in r:
        raise net.RequestException(r["error"])
    return {"check": "readiness", "source": r["origin"],
            "ok": not any(c["status"] == "fail" for c in r["checks"]), **r,
            "http_429": cli.log_429, "notes": cli.notes}


def render(r: dict) -> str:
    out = [f"\n=== ai-readiness-check: {r['origin']} ===",
           f"Readiness score: {r['score']}/100 ({r['level']} band) | HTTP of the home page: {r['http_home']}\n",
           "Scored checks [weight]:"]
    for c in r["checks"]:
        peso = f"[{c['weight']:>2}]" if c["status"] != "skip" else "[ -]"
        out.append(f"  {ROTULO[c['status']]:<8}{peso} {c['label']}: {c['detail']}")
    out.append("\nAdvanced block (informative, not scored):")
    out += [f"  {ROTULO[c['status']]:<8}{c['label']}: {c['detail']}" for c in r["advanced"]]
    if r["http_429"]:
        out.append("\nHTTP 429 even after the retry on: " + ", ".join(r["http_429"]))
    out.append("\n(A technical readiness index of its own. It does not predict citation by any AI.)")
    return "\n".join(out)
