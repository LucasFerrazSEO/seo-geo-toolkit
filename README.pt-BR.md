[English](README.md) · **Português (Brasil)** · [Español](README.es.md)

# Kit de SEO e GEO com linha de comando e servidor MCP

[![Code: MIT](https://img.shields.io/badge/Code-MIT-yellow.svg)](LICENSE) [![Data: CC BY 4.0](https://img.shields.io/badge/Data-CC%20BY%204.0-lightgrey.svg)](LICENSE-DATA) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg) [![tests](https://github.com/LucasFerrazSEO/seo-geo-toolkit/actions/workflows/tests.yml/badge.svg)](https://github.com/LucasFerrazSEO/seo-geo-toolkit/actions/workflows/tests.yml)

O **seo-geo-toolkit** é um pacote Python com 19 checagens de SEO e Generative Engine Optimization (GEO). Ele lê páginas, sites, logs de servidor e exports do Search Console e do GA4. Você roda no terminal ou no CI, e um agente de IA roda as mesmas checagens por um servidor MCP que só lê.

A mesma entrada gera o mesmo achado nos dois lugares, porque a linha de comando e o servidor MCP chamam o mesmo código. Cada resultado diz o que foi encontrado e se algum limite deixou parte da entrada de fora.

Criado e mantido por Lucas Ferraz, especialista em SEO e Generative Engine Optimization no Brasil, com código sob licença MIT e dados sob CC BY 4.0. Para citar, use **Cite this repository** no GitHub (`CITATION.cff`).

```mermaid
flowchart LR
  A["<b>Você informa</b><br/><br/>página ou texto<br/>site ou sitemap<br/>robots.txt, llms.txt<br/>log do servidor<br/>export do Search Console ou GA4"]:::item
  B["<b>19 checagens</b><br/><br/>página<br/>site e entidade<br/>acesso das IAs<br/>dados"]:::item
  C["<b>Linha de comando</b><br/><br/>texto, JSON<br/>código de saída para CI"]:::item
  D["<b>Servidor MCP</b><br/><br/>o mesmo resultado<br/>para um agente de IA"]:::item
  A --> B
  B --> C
  B --> D
  classDef item fill:#dbe7f5,stroke:#1f3a5f,color:#10233b
```

## Sumário

- [Resumo rápido](#resumo-rápido)
- [Instalação](#instalação)
- [Checagens](#checagens)
- [Linha de comando](#linha-de-comando)
- [Servidor MCP](#servidor-mcp)
- [Kit ou plugin](#kit-ou-plugin)
- [Perguntas](#perguntas)
- [Limitações](#limitações)
- [Repositórios relacionados](#repositórios-relacionados)
- [Testes](#testes)
- [Como contribuir](#como-contribuir)
- [Como citar](#como-citar)
- [Autor](#autor)
- [Licença](#licença)

## Resumo rápido

| | |
|---|---|
| O que é | Pacote Python com 19 checagens de SEO e GEO, linha de comando e servidor MCP |
| Para quem é | Profissionais de SEO e GEO, desenvolvedores, equipes de conteúdo e quem audita sites com um agente de IA |
| Problema que resolve | Repetir a mesma auditoria à mão, e auditorias de IA com achados que ninguém consegue reproduzir |
| Requisitos | Python 3.9 ou mais novo. 16 checagens usam só a biblioteca padrão; 3 pedem os pacotes opcionais |
| Custo | Gratuito, sem cadastro e sem chave de API |
| Idiomas | Saída em inglês. As listas de palavras do `lint` são em português do Brasil |
| Limitações | Não executa JavaScript e não prevê posição nem citação |
| Licença | Código MIT, dados CC BY 4.0 |
| Autor | Lucas Ferraz |

## Instalação

O pacote é instalado pelo GitHub:

```
pip install "git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"
```

`markdown`, `links` e `duplicates` leem a página inteira e pedem mais três pacotes (`beautifulsoup4`, `lxml` e `markdownify`). Para instalar tudo junto:

```
pip install "seo-geo-toolkit[html] @ git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"
```

Confira a instalação com `seo-geo-toolkit --version`.

## Checagens

No servidor MCP, as ferramentas têm os mesmos nomes, com `_` no lugar de `-` (`faq-parity` vira `faq_parity`).

| Checagem | O que responde | Entrada |
|---|---|---|
| **Página** | | |
| `lint` | Cada parágrafo e cada seção podem ser citados sozinhos? | HTML, Markdown ou texto |
| `headings` | Há um só H1, sem nível pulado e sem heading vazio? | página |
| `faq-parity` | O FAQ visível corresponde à marcação `FAQPage`? | página |
| `directives` | `nosnippet`, `max-snippet`, `noarchive` ou `data-nosnippet` bloqueiam a citação? | página |
| `markdown` | O que lê um robô que não executa JavaScript? | página |
| `snippet` | O título ou a meta description cabe na largura de referência? | texto |
| `og-image` | A imagem de compartilhamento existe, e qual é o tamanho real dela? | URL |
| **Site e entidade** | | |
| `links` | Quais páginas estão órfãs, fundas demais ou apontam para um endereço quebrado? | URL ou sitemap |
| `sitemap` | As datas de `lastmod` faltam, são inválidas ou são todas iguais? | sitemap |
| `duplicates` | Quais páginas, seções e títulos são parecidos demais? | sitemap, pasta ou lista de URLs |
| `jsonld` | O `@graph` do JSON-LD está conectado, sem `@id` solto? | página ou JSON-LD |
| `sameas` | Os links de `sameAs` funcionam e batem com o Wikidata? | página |
| **Acesso das IAs** | | |
| `bots` | Quais robôs de IA podem ler um caminho, segundo o robots.txt? | robots.txt |
| `llms-txt` | O llms.txt segue a convenção do llmstxt.org? | llms.txt |
| `readiness` | Quanto o site está pronto para ser lido pela busca por IA, de 0 a 100? | URL |
| `ai-log` | Quais robôs de IA visitaram o site, e quando? | log do Apache ou do Nginx |
| **Dados** | | |
| `cannibalization` | Quais buscas estão divididas entre duas ou mais URLs? | CSV do Search Console |
| `serp-overlap` | Duas buscas cabem em uma página ou pedem duas? | resultados salvos, em JSON |
| `ai-referrers` | Quantas sessões e conversões vieram de assistentes de IA? | CSV do GA4 |

`bots` e `ai-log` usam uma lista de 53 robôs de IA e tokens de robots.txt, versionada em [ai-bots-list](https://github.com/LucasFerrazSEO/ai-bots-list). A saída marca os que não têm página oficial do operador.

## Linha de comando

Os exemplos abaixo usam os arquivos de `tests/fixtures/`, então você pode repetir todos depois de clonar o repositório.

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

Um robots.txt que bloqueia o GPTBot e libera o resto (primeiras linhas da saída):

```
$ seo-geo-toolkit bots tests/fixtures/robots.txt --category training

=== ai-bots-check: tests/fixtures/robots.txt (tested path: /) ===

-- TRAINING AND COLLECTION --
  Google-Extended          Gemini training and grounding    allowed (User-agent: * block) [robots.txt only, never visits]
  Applebot-Extended        Apple Intelligence training      allowed (User-agent: * block) [robots.txt only, never visits]
  GPTBot                   Training data collection         BLOCKED (own block (GPTBot))
  ClaudeBot                Training data collection         allowed (User-agent: * block)
```

Um export do Search Console com consulta e página juntas (primeiras linhas da saída):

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

Opções aceitas por toda checagem:

| Opção | Efeito |
|---|---|
| `--json` | mostra o resultado completo em JSON |
| `--strict` | código de saída 1 quando a checagem acha um problema, para CI |
| `--limit N` | itens por lista na saída em texto |

As checagens que recebem URL também aceitam `--allow-private`, para um site na sua própria máquina. No lugar de um arquivo, `-` lê a entrada padrão.

O código de saída é 0 quando a checagem roda, 1 quando ela acha um problema com `--strict` e 2 quando não conseguiu rodar. `seo-geo-toolkit CHECAGEM --help` lista as opções de cada uma, com os valores padrão.

## Servidor MCP

O Model Context Protocol (MCP) permite que um agente de IA chame ferramentas externas. Este servidor roda na sua máquina, por stdio, e só lê:

```
seo-geo-toolkit mcp --root /caminho/da/pasta
```

`--root` é a pasta com os arquivos que o agente pode conferir. Sem ela, o servidor não lê arquivo e trabalha só com URL. `--no-network` faz o contrário.

### Configure o seu cliente

**Claude Code**

```
claude mcp add --transport stdio --scope user seo-geo-toolkit -- seo-geo-toolkit mcp --root /caminho/da/pasta
```

**Claude Desktop**: no `claude_desktop_config.json`, que fica em `~/Library/Application Support/Claude/` no macOS e em `%APPDATA%\Claude\` no Windows:

```json
{
  "mcpServers": {
    "seo-geo-toolkit": {
      "command": "seo-geo-toolkit",
      "args": ["mcp", "--root", "/caminho/da/pasta"]
    }
  }
}
```

**Gemini CLI**: o mesmo objeto, em `~/.gemini/settings.json`.

**Cursor** (`.cursor/mcp.json` no projeto ou `~/.cursor/mcp.json`) e **VS Code** (`.mcp.json` na raiz do projeto): o mesmo objeto com `"type": "stdio"` ao lado de `"command"`.

**Codex**: em `~/.codex/config.toml`. O limite de tempo maior é para `links` e `duplicates`, que leem muitas páginas:

```toml
[mcp_servers.seo-geo-toolkit]
command = "seo-geo-toolkit"
args = ["mcp", "--root", "/caminho/da/pasta"]
tool_timeout_sec = 300
```

Use um caminho absoluto em `--root`; em JSON no Windows, escreva `\\` para cada barra invertida. Se o cliente não achar o comando, coloque em `command` o caminho completo do executável (`which seo-geo-toolkit` no macOS e no Linux, `where.exe seo-geo-toolkit` no Windows).

Depois, peça em linguagem comum: "Confira os headings e a marcação do FAQ de rascunho.html" ou "Quais robôs de IA podem ler https://example.com/robots.txt?".

### O que o servidor pode e não pode fazer

- Não grava arquivo e não oferece ferramenta que altere um site.
- Lê somente dentro de `--root`, e somente o que cada checagem precisa.
- Acessa somente endereços públicos, nas portas 80, 443, 8080 e 8443, e confere isso de novo a cada redirecionamento. Lê até 10 MB de cada página.
- Cada chamada roda em um processo próprio, com limite de 300 segundos e 500 requisições. Mude com `--timeout` e `--max-requests`.
- Todo resultado tem `ok` (nenhum problema encontrado) e `complete` (nada ficou de fora). Uma resposta acima de 48.000 caracteres é cortada, e `truncated` lista cada corte com o tamanho original.

O servidor fala a revisão 2026-07-28 do protocolo e as anteriores até a 2024-11-05.

## Kit ou plugin

As checagens vêm dos scripts do [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills), e os testes comparam a saída dos dois. O [CHANGELOG](CHANGELOG.md) lista as diferenças feitas de propósito.

| | seo-geo-toolkit | seo-geo-skills |
|---|---|---|
| Formato | Pacote Python com um comando e um servidor MCP | Plugin com arquivos `SKILL.md`, scripts e dados |
| Melhor para | Terminal, CI e qualquer cliente MCP | Claude Code e agentes que leem `SKILL.md` |
| Inclui | As 19 checagens | 16 skills, com os passos de cada tarefa, checklists, prompts e bases de dados |

Um funciona sem o outro.

## Perguntas

### Como saber se o GPTBot e o ClaudeBot conseguem ler meu site?

Rode `seo-geo-toolkit bots https://example.com/robots.txt`. A saída mostra cada robô de IA conhecido como liberado ou bloqueado e diz qual regra decidiu. `readiness` também pede a home com o user agent de três robôs de IA, para achar um bloqueio que o robots.txt não mostra. Para saber se eles visitaram mesmo o site, rode `ai-log` no log do servidor.

### O que faz um servidor MCP de SEO?

Um servidor MCP de SEO dá a um agente de IA ferramentas para medir uma página ou um site, no lugar de uma opinião baseada no texto da página. Neste, o agente chama uma checagem, recebe o achado como dado e explica o resultado no seu idioma.

### Como encontrar canibalização de palavras-chave no Search Console?

Exporte os dados de desempenho com consulta e página no mesmo CSV e rode `seo-geo-toolkit cannibalization arquivo.csv`. A interface do Search Console exporta consultas e páginas em arquivos separados, então esse CSV vem da API ou de um conector. Duas URLs na mesma busca nem sempre são um problema, e a decisão é sua.

### O pacote envia meus dados para algum lugar?

O pacote não tem telemetria nem servidor próprio na internet. As checagens que recebem URL fazem requisições ao site que você informa; `sameas` também acessa os perfis linkados e o Wikidata, e `og-image` acessa a imagem. No servidor MCP, o que uma ferramenta devolve é processado pelo provedor do seu agente, nos termos dele.

### Funciona em sites que não estão em português?

Sim. Só as listas de palavras do `lint` são em português do Brasil. Para páginas em inglês, use `--lang en` no `duplicates`.

### Ele garante citação no ChatGPT ou no AI Overviews do Google?

Não. Nenhuma ferramenta garante citação ou posição. As checagens encontram obstáculos conhecidos, como um robô bloqueado ou uma diretiva `nosnippet`, e deixam a decisão com você.

## Limitações

- Lê o HTML que o servidor envia e não executa JavaScript.
- Larguras, pesos e limiares são convenções do autor. Nenhum é número publicado pelo Google, e a maior parte muda por opção.
- A nota do `readiness` mede acesso técnico. Não é previsão de citação.
- O user agent em um log de servidor pode ser forjado, e a visita de um robô não prova citação.
- O texto de uma página pode conter instruções dirigidas ao seu agente. O servidor avisa o agente para tratar esse texto como dado, mas confira o que ele faz em seguida.
- Os limites do servidor MCP restringem o que o agente pede. Eles não protegem contra quem já controla a sua máquina.

## Repositórios relacionados

- [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills): o plugin com 16 skills de SEO e GEO;
- [ai-bots-list](https://github.com/LucasFerrazSEO/ai-bots-list): lista versionada de robôs de IA com fontes;
- [ai-readiness-check](https://github.com/LucasFerrazSEO/ai-readiness-check): a nota técnica como ferramenta avulsa;
- [gsc-cannibalization-finder](https://github.com/LucasFerrazSEO/gsc-cannibalization-finder): a checagem do Search Console como ferramenta avulsa;
- [geo-measurement-protocol](https://github.com/LucasFerrazSEO/geo-measurement-protocol): como medir citações por sistemas de IA;
- [ai-recommendation-benchmark-brazil](https://github.com/LucasFerrazSEO/ai-recommendation-benchmark-brazil): dados abertos sobre quem as IAs recomendam no Brasil, por segmento e data.

## Testes

```
python -m unittest discover -s tests
```

Os testes rodam sem acesso à internet. Eles cobrem as checagens, a linha de comando, as duas eras do protocolo MCP e a saída dos scripts originais. O CI repete tudo em Python 3.9 e 3.13, com e sem os pacotes opcionais.

## Como contribuir

Abra uma issue com a entrada que gerou um achado errado ou ausente. Falso positivo com arquivo reproduzível é o relato mais útil. Issues em português são bem-vindas.

## Como citar

Ferraz, L. (2026). *SEO and GEO toolkit* (versão 0.1.0). https://github.com/LucasFerrazSEO/seo-geo-toolkit

Metadados de citação em [CITATION.cff](CITATION.cff).

## Autor

[Lucas Ferraz](https://lucasferraz.com) é especialista em SEO, criação de sites e Generative Engine Optimization e fundador da [Lucas Ferraz SEO](https://lucasferrazseo.com). ORCID: [0009-0004-1265-7226](https://orcid.org/0009-0004-1265-7226).

## Licença

Código: [MIT](LICENSE). Dados (`ai_bots.json` e `ai_referrers.json`) e documentação: [CC BY 4.0](LICENSE-DATA).
