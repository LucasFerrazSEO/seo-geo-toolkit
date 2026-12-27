[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **Español**

# Kit de SEO y GEO con línea de comandos y servidor MCP

[![Code: MIT](https://img.shields.io/badge/Code-MIT-yellow.svg)](LICENSE) [![Data: CC BY 4.0](https://img.shields.io/badge/Data-CC%20BY%204.0-lightgrey.svg)](LICENSE-DATA) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg) [![tests](https://github.com/LucasFerrazSEO/seo-geo-toolkit/actions/workflows/tests.yml/badge.svg)](https://github.com/LucasFerrazSEO/seo-geo-toolkit/actions/workflows/tests.yml)

**seo-geo-toolkit** es un paquete de Python con 19 comprobaciones de SEO y Generative Engine Optimization (GEO). Lee páginas, sitios, logs de servidor y exportaciones de Search Console y GA4. Lo ejecutas en la terminal o en CI, y un agente de IA ejecuta las mismas comprobaciones a través de un servidor MCP de solo lectura.

La misma entrada da el mismo hallazgo en los dos lugares, porque la línea de comandos y el servidor MCP llaman al mismo código. Cada resultado dice qué se encontró y si algún límite dejó fuera parte de la entrada.

Creado y mantenido por Lucas Ferraz, especialista en SEO y Generative Engine Optimization en Brasil, con código bajo licencia MIT y datos bajo CC BY 4.0. Para citarlo, usa **Cite this repository** en GitHub (`CITATION.cff`).

```mermaid
flowchart LR
  A["<b>Tú indicas</b><br/><br/>página o texto<br/>sitio o sitemap<br/>robots.txt, llms.txt<br/>log del servidor<br/>exportación de Search Console o GA4"]:::item
  B["<b>19 comprobaciones</b><br/><br/>página<br/>sitio y entidad<br/>acceso de las IA<br/>datos"]:::item
  C["<b>Línea de comandos</b><br/><br/>texto, JSON<br/>código de salida para CI"]:::item
  D["<b>Servidor MCP</b><br/><br/>el mismo resultado<br/>para un agente de IA"]:::item
  A --> B
  B --> C
  B --> D
  classDef item fill:#dbe7f5,stroke:#1f3a5f,color:#10233b
```

## Contenido

- [Resumen rápido](#resumen-rápido)
- [Instalación](#instalación)
- [Comprobaciones](#comprobaciones)
- [Línea de comandos](#línea-de-comandos)
- [Servidor MCP](#servidor-mcp)
- [Kit o plugin](#kit-o-plugin)
- [Preguntas](#preguntas)
- [Limitaciones](#limitaciones)
- [Repositorios relacionados](#repositorios-relacionados)
- [Pruebas](#pruebas)
- [Cómo contribuir](#cómo-contribuir)
- [Cómo citar](#cómo-citar)
- [Autor](#autor)
- [Licencia](#licencia)

## Resumen rápido

| | |
|---|---|
| Qué es | Paquete de Python con 19 comprobaciones de SEO y GEO, línea de comandos y servidor MCP |
| Para quién es | Profesionales de SEO y GEO, desarrolladores, equipos de contenido y quien audita sitios con un agente de IA |
| Problema que resuelve | Repetir la misma auditoría a mano, y auditorías de IA con hallazgos que nadie puede reproducir |
| Requisitos | Python 3.9 o posterior. 16 comprobaciones usan solo la biblioteca estándar; 3 necesitan los paquetes opcionales |
| Costo | Gratuito, sin registro y sin clave de API |
| Idiomas | Salida en inglés. Las listas de palabras de `lint` están en portugués de Brasil |
| Limitaciones | No ejecuta JavaScript y no predice posiciones ni citas |
| Licencia | Código MIT, datos CC BY 4.0 |
| Autor | Lucas Ferraz |

## Instalación

El paquete se instala desde GitHub:

```
pip install "git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"
```

`markdown`, `links` y `duplicates` leen la página entera y necesitan tres paquetes más (`beautifulsoup4`, `lxml` y `markdownify`). Para instalarlo todo junto:

```
pip install "seo-geo-toolkit[html] @ git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"
```

Comprueba la instalación con `seo-geo-toolkit --version`.

## Comprobaciones

En el servidor MCP las herramientas tienen los mismos nombres, con `_` en lugar de `-` (`faq-parity` es `faq_parity`).

| Comprobación | Qué responde | Entrada |
|---|---|---|
| **Página** | | |
| `lint` | ¿Cada párrafo y cada sección se pueden citar por sí solos? | HTML, Markdown o texto |
| `headings` | ¿Hay un solo H1, sin niveles saltados ni encabezados vacíos? | página |
| `faq-parity` | ¿El FAQ visible coincide con el marcado `FAQPage`? | página |
| `directives` | ¿`nosnippet`, `max-snippet`, `noarchive` o `data-nosnippet` bloquean la cita? | página |
| `markdown` | ¿Qué lee un bot que no ejecuta JavaScript? | página |
| `snippet` | ¿El título o la meta description cabe en el ancho de referencia? | texto |
| `og-image` | ¿La imagen para compartir existe, y cuál es su tamaño real? | URL |
| **Sitio y entidad** | | |
| `links` | ¿Qué páginas están huérfanas, demasiado profundas o enlazan a una dirección rota? | URL o sitemap |
| `sitemap` | ¿Las fechas de `lastmod` faltan, no son válidas o son todas iguales? | sitemap |
| `duplicates` | ¿Qué páginas, secciones y títulos se parecen demasiado? | sitemap, carpeta o lista de URL |
| `jsonld` | ¿El `@graph` del JSON-LD está conectado, sin ningún `@id` suelto? | página o JSON-LD |
| `sameas` | ¿Los enlaces de `sameAs` funcionan y coinciden con Wikidata? | página |
| **Acceso de las IA** | | |
| `bots` | ¿Qué bots de IA pueden leer una ruta, según robots.txt? | robots.txt |
| `llms-txt` | ¿El llms.txt sigue la convención de llmstxt.org? | llms.txt |
| `readiness` | ¿Qué tan listo está el sitio para que lo lea la búsqueda con IA, de 0 a 100? | URL |
| `ai-log` | ¿Qué bots de IA visitaron el sitio, y cuándo? | log de Apache o Nginx |
| **Datos** | | |
| `cannibalization` | ¿Qué consultas están divididas entre dos o más URL? | CSV de Search Console |
| `serp-overlap` | ¿Dos búsquedas caben en una página o piden dos? | resultados guardados, en JSON |
| `ai-referrers` | ¿Cuántas sesiones y conversiones llegaron de asistentes de IA? | CSV de GA4 |

`bots` y `ai-log` usan una lista de 53 bots de IA y tokens de robots.txt, versionada en [ai-bots-list](https://github.com/LucasFerrazSEO/ai-bots-list). La salida marca los que no tienen página oficial del operador.

## Línea de comandos

Los ejemplos usan los archivos de `tests/fixtures/`, así que puedes repetirlos después de clonar el repositorio.

```
$ seo-geo-toolkit headings tests/fixtures/bad-page.html

=== heading-structure-lint: tests/fixtures/bad-page.html ===
7 heading(s) | WARNING 3

  H1  Página de teste
  H1  Segundo título
  H2  Como funciona o serviço
  H4  Nível pulado
  H3  
  H2  Perguntas frequentes
  H3  Pergunta só na página?

  WARNING  2 H1 found (exactly 1 expected)
  WARNING  skipped level: H2 -> H4 ("Nível pulado") with no heading in between
  WARNING  heading H3 empty (no text)
```

Un robots.txt que bloquea GPTBot y permite el resto (primeras líneas de la salida):

```
$ seo-geo-toolkit bots tests/fixtures/robots.txt --category training

=== ai-bots-check: tests/fixtures/robots.txt (tested path: /) ===

-- TRAINING AND COLLECTION --
  Google-Extended          Gemini training and grounding    allowed (User-agent: * block) [robots.txt only, never visits]
  Applebot-Extended        Apple Intelligence training      allowed (User-agent: * block) [robots.txt only, never visits]
  GPTBot                   Training data collection         BLOCKED (own block (GPTBot))
  ClaudeBot                Training data collection         allowed (User-agent: * block)
```

Una exportación de Search Console con consulta y página juntas (primeras líneas de la salida):

```
$ seo-geo-toolkit cannibalization tests/fixtures/gsc.csv --limit 2

=== gsc-cannibalization-finder: tests/fixtures/gsc.csv ===
13 row(s) read, 6 distinct query(ies)
Criterion: 2+ URLs with >= 10 impressions each | HIGH = 2nd URL >= 20% of impressions and position gap < 10
5 split query(ies) | HIGH 3 | MEDIUM 1 | LOW 1 | 6 pair(s) of URLs

  HIGH    "criação de sites"  3 URLs, 2,618 impr., 2nd URL with 42.8%, position gap 2.2
            56.5% impr.  27.9% clicks  pos.   9.4  https://example.com/
            42.8% impr.  72.1% clicks  pos.   7.2  https://example.com/servicos/criacao-de-sites/
             0.7% impr.   0.0% clicks  pos.  38.5  https://example.com/blog/quanto-custa-um-site/
```

Opciones que acepta toda comprobación:

| Opción | Efecto |
|---|---|
| `--json` | muestra el resultado completo en JSON |
| `--strict` | código de salida 1 cuando la comprobación encuentra un problema, para CI |
| `--limit N` | elementos por lista en la salida de texto |

Las comprobaciones que reciben una URL también aceptan `--allow-private`, para un sitio en tu propia máquina. En lugar de un archivo, `-` lee la entrada estándar.

El código de salida es 0 cuando la comprobación se ejecuta, 1 cuando encuentra un problema con `--strict` y 2 cuando no pudo ejecutarse. `seo-geo-toolkit COMPROBACIÓN --help` muestra las opciones de cada una, con los valores por defecto.

## Servidor MCP

El Model Context Protocol (MCP) permite que un agente de IA llame a herramientas externas. Este servidor se ejecuta en tu máquina, por stdio, y solo lee:

```
seo-geo-toolkit mcp --root /ruta/de/la/carpeta
```

`--root` es la carpeta con los archivos que el agente puede revisar. Sin ella, el servidor no lee archivos y trabaja solo con URL. `--no-network` hace lo contrario.

### Configura tu cliente

**Claude Code**

```
claude mcp add --transport stdio --scope user seo-geo-toolkit -- seo-geo-toolkit mcp --root /ruta/de/la/carpeta
```

**Claude Desktop**: en `claude_desktop_config.json`, que está en `~/Library/Application Support/Claude/` en macOS y en `%APPDATA%\Claude\` en Windows:

```json
{
  "mcpServers": {
    "seo-geo-toolkit": {
      "command": "seo-geo-toolkit",
      "args": ["mcp", "--root", "/ruta/de/la/carpeta"]
    }
  }
}
```

**Gemini CLI**: el mismo objeto, en `~/.gemini/settings.json`.

**Cursor** (`.cursor/mcp.json` en el proyecto o `~/.cursor/mcp.json`) y **VS Code** (`.mcp.json` en la raíz del proyecto): el mismo objeto con `"type": "stdio"` junto a `"command"`.

**Codex**: en `~/.codex/config.toml`. El límite de tiempo mayor es para `links` y `duplicates`, que leen muchas páginas:

```toml
[mcp_servers.seo-geo-toolkit]
command = "seo-geo-toolkit"
args = ["mcp", "--root", "/ruta/de/la/carpeta"]
tool_timeout_sec = 300
```

Usa una ruta absoluta en `--root`; en JSON en Windows, escribe `\\` por cada barra invertida. Si el cliente no encuentra el comando, pon en `command` la ruta completa del ejecutable (`which seo-geo-toolkit` en macOS y Linux, `where.exe seo-geo-toolkit` en Windows).

Después, pide en lenguaje común: "Revisa los encabezados y el marcado del FAQ de borrador.html" o "¿Qué bots de IA pueden leer https://example.com/robots.txt?".

### Qué puede y qué no puede hacer el servidor

- No escribe archivos y no ofrece ninguna herramienta que modifique un sitio.
- Lee solo dentro de `--root`, y solo lo que cada comprobación necesita.
- Accede solo a direcciones públicas, en los puertos 80, 443, 8080 y 8443, y lo comprueba de nuevo en cada redirección. Lee hasta 10 MB de cada página.
- Cada llamada se ejecuta en un proceso propio, con un límite de 300 segundos y 500 solicitudes. Cámbialos con `--timeout` y `--max-requests`.
- Todo resultado tiene `ok` (ningún problema encontrado) y `complete` (nada quedó fuera). Una respuesta de más de 48.000 caracteres se corta, y `truncated` indica cada corte con el tamaño original.

El servidor habla la revisión 2026-07-28 del protocolo y las anteriores hasta la 2024-11-05.

## Kit o plugin

Las comprobaciones vienen de los scripts de [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills), y las pruebas comparan la salida de los dos. El [CHANGELOG](CHANGELOG.md) indica las diferencias intencionales.

| | seo-geo-toolkit | seo-geo-skills |
|---|---|---|
| Formato | Paquete de Python con un comando y un servidor MCP | Plugin con archivos `SKILL.md`, scripts y datos |
| Mejor para | Terminal, CI y cualquier cliente MCP | Claude Code y agentes que leen `SKILL.md` |
| Incluye | Las 19 comprobaciones | 16 skills, con los pasos de cada tarea, listas de control, prompts y bases de datos |

Cada uno funciona sin el otro.

## Preguntas

### ¿Cómo saber si GPTBot y ClaudeBot pueden leer mi sitio?

Ejecuta `seo-geo-toolkit bots https://example.com/robots.txt`. La salida muestra cada bot de IA conocido como permitido o bloqueado e indica qué regla decidió. `readiness` también pide la página de inicio con el user agent de tres bots de IA, para encontrar un bloqueo que robots.txt no muestra. Para saber si de verdad visitaron el sitio, ejecuta `ai-log` sobre el log del servidor.

### ¿Qué hace un servidor MCP de SEO?

Un servidor MCP de SEO da a un agente de IA herramientas para medir una página o un sitio, en lugar de una opinión basada en el texto de la página. En este, el agente llama a una comprobación, recibe el hallazgo como dato y te lo explica en tu idioma.

### ¿Cómo encontrar canibalización de palabras clave en Search Console?

Exporta los datos de rendimiento con consulta y página en el mismo CSV y ejecuta `seo-geo-toolkit cannibalization archivo.csv`. La interfaz de Search Console exporta consultas y páginas en archivos separados, así que ese CSV viene de la API o de un conector. Dos URL en la misma consulta no siempre son un problema, y la decisión es tuya.

### ¿Envía mis datos a algún lugar?

El paquete no tiene telemetría ni servidor propio en internet. Las comprobaciones que reciben una URL envían solicitudes al sitio que indicas; `sameas` también accede a los perfiles enlazados y a Wikidata, y `og-image` accede a la imagen. En el servidor MCP, lo que devuelve una herramienta lo procesa el proveedor de tu agente, según sus términos.

### ¿Funciona en sitios que no están en portugués?

Sí. Solo las listas de palabras de `lint` están en portugués de Brasil. En `duplicates` puedes elegir portugués o inglés con `--lang`.

### ¿Garantiza citas en ChatGPT o en AI Overviews de Google?

No. Ninguna herramienta garantiza una cita ni una posición. Las comprobaciones encuentran obstáculos conocidos, como un bot bloqueado o una directiva `nosnippet`, y te dejan la decisión.

## Limitaciones

- Lee el HTML que envía el servidor y no ejecuta JavaScript.
- Los anchos, pesos y umbrales son convenciones del autor. Ninguno es un número publicado por Google, y la mayoría se cambia por opción.
- La nota de `readiness` mide el acceso técnico. No es una predicción de cita.
- El user agent de un log de servidor se puede falsificar, y la visita de un bot no prueba una cita.
- El texto de una página puede contener instrucciones dirigidas a tu agente. El servidor le indica al agente que lo trate como dato, pero revisa lo que hace después.
- Los límites del servidor MCP restringen lo que pide el agente. No protegen contra quien ya controla tu máquina.

## Repositorios relacionados

- [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills): el plugin con 16 skills de SEO y GEO;
- [ai-bots-list](https://github.com/LucasFerrazSEO/ai-bots-list): lista versionada de bots de IA con fuentes;
- [ai-readiness-check](https://github.com/LucasFerrazSEO/ai-readiness-check): la nota técnica como herramienta independiente;
- [gsc-cannibalization-finder](https://github.com/LucasFerrazSEO/gsc-cannibalization-finder): la comprobación de Search Console como herramienta independiente;
- [geo-measurement-protocol](https://github.com/LucasFerrazSEO/geo-measurement-protocol): cómo medir citas por sistemas de IA;
- [ai-recommendation-benchmark-brazil](https://github.com/LucasFerrazSEO/ai-recommendation-benchmark-brazil): datos abiertos sobre a quién recomiendan las IA en Brasil, por segmento y fecha.

## Pruebas

```
python -m unittest discover -s tests
```

Las pruebas se ejecutan sin acceso a internet. Cubren las comprobaciones, la línea de comandos, las dos eras del protocolo MCP y la salida de los scripts originales. El CI las repite en Python 3.9 y 3.13, con y sin los paquetes opcionales.

## Cómo contribuir

Abre un issue con la entrada que produjo un hallazgo erróneo o ausente. Un falso positivo con un archivo reproducible es el informe más útil. Los issues en español son bienvenidos.

## Cómo citar

Ferraz, L. (2026). *SEO and GEO toolkit* (versión 0.1.0). https://github.com/LucasFerrazSEO/seo-geo-toolkit

Metadatos de cita en [CITATION.cff](CITATION.cff).

## Autor

[Lucas Ferraz](https://lucasferraz.com) es especialista en SEO, creación de sitios web y Generative Engine Optimization y fundador de [Lucas Ferraz SEO](https://lucasferrazseo.com). ORCID: [0009-0004-1265-7226](https://orcid.org/0009-0004-1265-7226).

## Licencia

Código: [MIT](LICENSE). Datos (`ai_bots.json` y `ai_referrers.json`) y documentación: [CC BY 4.0](LICENSE-DATA).
