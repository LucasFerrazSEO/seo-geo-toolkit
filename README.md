**English** · [Português (Brasil)](README.pt-BR.md) · [Español](README.es.md)

# SEO and GEO toolkit: command line and MCP server

[![Code: MIT](https://img.shields.io/badge/Code-MIT-yellow.svg)](LICENSE) [![Data: CC BY 4.0](https://img.shields.io/badge/Data-CC%20BY%204.0-lightgrey.svg)](LICENSE-DATA) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg) [![tests](https://github.com/LucasFerrazSEO/seo-geo-toolkit/actions/workflows/tests.yml/badge.svg)](https://github.com/LucasFerrazSEO/seo-geo-toolkit/actions/workflows/tests.yml)

**seo-geo-toolkit** is a Python package with 19 checks for SEO and Generative Engine Optimization (GEO). It reads pages, sites, server logs and exports from Search Console and GA4. You run it in the terminal or in CI, and an AI agent runs the same checks through a read-only MCP server.

The same input gives the same finding in both places, because the command line and the MCP server call the same code. Each result tells you what was found and whether a limit left part of the input out.

Created and maintained by Lucas Ferraz, SEO and Generative Engine Optimization specialist in Brazil, with code under the MIT license and data under CC BY 4.0. To cite it, use **Cite this repository** on GitHub (`CITATION.cff`).

```mermaid
flowchart LR
  A["<b>You give</b><br/><br/>page or text<br/>site or sitemap<br/>robots.txt, llms.txt<br/>server log<br/>Search Console or GA4 export"]:::item
  B["<b>19 checks</b><br/><br/>page<br/>site and entity<br/>access for AI<br/>data"]:::item
  C["<b>Command line</b><br/><br/>text, JSON<br/>exit code for CI"]:::item
  D["<b>MCP server</b><br/><br/>the same result<br/>for an AI agent"]:::item
  A --> B
  B --> C
  B --> D
  classDef item fill:#dbe7f5,stroke:#1f3a5f,color:#10233b
```

## Contents

- [At a glance](#at-a-glance)
- [Install](#install)
- [Checks](#checks)
- [Command line](#command-line)
- [MCP server](#mcp-server)
- [Toolkit or plugin](#toolkit-or-plugin)
- [Questions](#questions)
- [Limitations](#limitations)
- [Related repositories](#related-repositories)
- [Tests](#tests)
- [Contributing](#contributing)
- [Cite this repository](#cite-this-repository)
- [Author](#author)
- [License](#license)

## At a glance

| | |
|---|---|
| What it is | Python package with 19 SEO and GEO checks, a command line and an MCP server |
| Who it is for | SEO and GEO practitioners, developers, content teams and anyone who audits sites with an AI agent |
| Problem it solves | Repeating the same audit by hand, and AI audits with findings that nobody can reproduce |
| Requirements | Python 3.9 or later. 16 checks use only the standard library; 3 need the optional packages |
| Cost | Free, with no sign-up and no API key |
| Languages | Output in English. The word lists of `lint` are in Brazilian Portuguese |
| Limitations | It does not run JavaScript and does not predict rankings or citations |
| License | Code MIT, data CC BY 4.0 |
| Author | Lucas Ferraz |

## Install

The package is installed from GitHub:

```
pip install "git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"
```

`markdown`, `links` and `duplicates` parse whole pages and need three more packages (`beautifulsoup4`, `lxml` and `markdownify`). To install them too:

```
pip install "seo-geo-toolkit[html] @ git+https://github.com/LucasFerrazSEO/seo-geo-toolkit"
```

Check the install with `seo-geo-toolkit --version`.

## Checks

In the MCP server the tools have the same names, with `_` in place of `-` (`faq-parity` is `faq_parity`).

| Check | What it answers | Input |
|---|---|---|
| **Page** | | |
| `lint` | Can each paragraph and section be quoted alone? | HTML, Markdown or text |
| `headings` | Is there one H1, with no skipped level and no empty heading? | page |
| `faq-parity` | Does the visible FAQ match the `FAQPage` markup? | page |
| `directives` | Does `nosnippet`, `max-snippet`, `noarchive` or `data-nosnippet` block citation? | page |
| `markdown` | What does a crawler that does not run JavaScript read? | page |
| `snippet` | Does the title or the meta description fit the reference width? | text |
| `og-image` | Does the sharing image exist, and what is its real size? | URL |
| **Site and entity** | | |
| `links` | Which pages are orphans, too deep or linked to a broken address? | URL or sitemap |
| `sitemap` | Are the `lastmod` dates missing, invalid or all the same? | sitemap |
| `duplicates` | Which pages, sections and titles are too much alike? | sitemap, folder or list of URLs |
| `jsonld` | Is the JSON-LD `@graph` connected, with no dangling `@id`? | page or JSON-LD |
| `sameas` | Do the `sameAs` links work and agree with Wikidata? | page |
| **Access for AI** | | |
| `bots` | Which AI bots can read a path, according to robots.txt? | robots.txt |
| `llms-txt` | Does the llms.txt file follow the llmstxt.org convention? | llms.txt |
| `readiness` | How ready is the site to be read by AI search, from 0 to 100? | URL |
| `ai-log` | Which AI bots visited the site, and when? | Apache or Nginx log |
| **Data** | | |
| `cannibalization` | Which queries are split between two or more URLs? | Search Console CSV |
| `serp-overlap` | Do two searches fit one page or ask for two? | saved results, in JSON |
| `ai-referrers` | How many sessions and conversions came from AI assistants? | GA4 CSV |

`bots` and `ai-log` use a list of 53 AI bots and robots.txt tokens, versioned in [ai-bots-list](https://github.com/LucasFerrazSEO/ai-bots-list). Entries with no official page from the operator are marked in the output.

## Command line

The examples below use the files of `tests/fixtures/`, so you can repeat them after cloning the repository.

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

A robots.txt that blocks GPTBot and allows everything else (first lines of the output):

```
$ seo-geo-toolkit bots tests/fixtures/robots.txt --category training

=== ai-bots-check: tests/fixtures/robots.txt (tested path: /) ===

-- TRAINING AND COLLECTION --
  Google-Extended          Gemini training and grounding    allowed (User-agent: * block) [robots.txt only, never visits]
  Applebot-Extended        Apple Intelligence training      allowed (User-agent: * block) [robots.txt only, never visits]
  GPTBot                   Training data collection         BLOCKED (own block (GPTBot))
  ClaudeBot                Training data collection         allowed (User-agent: * block)
```

A Search Console export with query and page together (first lines of the output):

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

Options that every check accepts:

| Option | Effect |
|---|---|
| `--json` | prints the full result as JSON |
| `--strict` | exit code 1 when the check finds a problem, for CI |
| `--limit N` | items per list in the text output |

Checks that take a URL also accept `--allow-private`, for a site on your own machine. In a file argument, `-` reads standard input.

The exit code is 0 when the check runs, 1 when it finds a problem with `--strict` and 2 when it could not run. `seo-geo-toolkit CHECK --help` lists the options of each check, with the defaults.

## MCP server

The Model Context Protocol (MCP) lets an AI agent call external tools. This server runs on your machine over stdio and only reads:

```
seo-geo-toolkit mcp --root /path/to/folder
```

`--root` is the folder whose files the agent may check. Without it, the server reads no file and works only with URLs. `--no-network` does the opposite.

### Set up your client

**Claude Code**

```
claude mcp add --transport stdio --scope user seo-geo-toolkit -- seo-geo-toolkit mcp --root /path/to/folder
```

**Claude Desktop**: in `claude_desktop_config.json`, which is in `~/Library/Application Support/Claude/` on macOS and `%APPDATA%\Claude\` on Windows:

```json
{
  "mcpServers": {
    "seo-geo-toolkit": {
      "command": "seo-geo-toolkit",
      "args": ["mcp", "--root", "/path/to/folder"]
    }
  }
}
```

**Gemini CLI**: the same object, in `~/.gemini/settings.json`.

**Cursor** (`.cursor/mcp.json` in the project or `~/.cursor/mcp.json`) and **VS Code** (`.mcp.json` in the root of the project): the same object with `"type": "stdio"` next to `"command"`.

**Codex**: in `~/.codex/config.toml`. The longer time limit is for `links` and `duplicates`, which read many pages:

```toml
[mcp_servers.seo-geo-toolkit]
command = "seo-geo-toolkit"
args = ["mcp", "--root", "/path/to/folder"]
tool_timeout_sec = 300
```

Use an absolute path in `--root`; in JSON on Windows, write `\\` for each backslash. If the client does not find the command, put the full path of the executable in `command` (`which seo-geo-toolkit` on macOS and Linux, `where.exe seo-geo-toolkit` on Windows).

Then ask in plain language: "Check the headings and the FAQ markup of draft.html" or "Which AI bots can read https://example.com/robots.txt?".

### What the server can and cannot do

- It writes no file and offers no tool that changes a site.
- It reads only inside `--root`, and only what each check needs.
- It requests only public addresses, on ports 80, 443, 8080 and 8443, and checks this again at each redirect. It reads up to 10 MB of each page.
- Each call runs in its own process, with a limit of 300 seconds and 500 requests. Change them with `--timeout` and `--max-requests`.
- Every result has `ok` (no problem found) and `complete` (nothing left out). An answer above 48,000 characters is cut, and `truncated` lists each cut with the original size.

The server speaks revision 2026-07-28 of the protocol and the earlier ones back to 2024-11-05.

## Toolkit or plugin

The checks come from the scripts of [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills), and the tests compare the output of both. The [CHANGELOG](CHANGELOG.md) lists the intentional differences.

| | seo-geo-toolkit | seo-geo-skills |
|---|---|---|
| Format | Python package with a command and an MCP server | Plugin with `SKILL.md` files, scripts and data |
| Best for | Terminal, CI and any MCP client | Claude Code and agents that read `SKILL.md` |
| Includes | The 19 checks | 16 skills, with the steps of each task, checklists, prompts and datasets |

You do not need one to use the other.

## Questions

### How do I check if GPTBot and ClaudeBot can read my website?

Run `seo-geo-toolkit bots https://example.com/robots.txt`. The output lists each known AI bot as allowed or blocked and says which rule decided. `readiness` also requests the home page with the user agent of three AI bots, to find a block that robots.txt does not show. To know if they really visited, run `ai-log` on the server log.

### What does an SEO MCP server do?

An SEO MCP server gives an AI agent tools to measure a page or a site, in place of an opinion based on the text of the page. In this one, the agent calls a check, receives the finding as data and explains it to you in your language.

### How do I find keyword cannibalization in Search Console?

Export the performance data with query and page in the same CSV and run `seo-geo-toolkit cannibalization file.csv`. The interface of Search Console exports queries and pages in separate files, so this CSV comes from the API or from a connector. Two URLs in the same query are not always a problem, and the decision is yours.

### Does it send my data anywhere?

The package has no telemetry and no remote server. Checks that take a URL send requests to the site you name; `sameas` also requests the linked profiles and Wikidata, and `og-image` requests the image. In the MCP server, what a tool returns is processed by the provider of your agent, under its terms.

### Does it work for sites that are not in Portuguese?

Yes. Only the word lists of `lint` are in Brazilian Portuguese. For English pages, use `--lang en` in `duplicates`.

### Can it guarantee citations in ChatGPT or Google AI Overviews?

No. No tool can guarantee a citation or a position. The checks find known obstacles, such as a blocked bot or a `nosnippet` directive, and leave the decision to you.

## Limitations

- It reads the HTML that the server sends and does not run JavaScript.
- Widths, weights and thresholds are conventions of the author. None is a number published by Google, and most can be changed by option.
- The `readiness` score measures technical access. It is not a prediction of citation.
- The user agent in a server log can be forged, and a visit from a bot does not prove a citation.
- The text of a page can contain instructions aimed at your agent. The server tells the agent to treat it as data, but review what the agent does next.
- The limits of the MCP server restrict what the agent asks for. They do not protect against someone who already controls your machine.

## Related repositories

- [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills): the plugin with 16 SEO and GEO skills;
- [ai-bots-list](https://github.com/LucasFerrazSEO/ai-bots-list): versioned list of AI crawlers with sources;
- [ai-readiness-check](https://github.com/LucasFerrazSEO/ai-readiness-check): the readiness score as a standalone tool;
- [gsc-cannibalization-finder](https://github.com/LucasFerrazSEO/gsc-cannibalization-finder): the Search Console check as a standalone tool;
- [geo-measurement-protocol](https://github.com/LucasFerrazSEO/geo-measurement-protocol): how to measure citations by AI systems;
- [ai-recommendation-benchmark-brazil](https://github.com/LucasFerrazSEO/ai-recommendation-benchmark-brazil): open data on who AI assistants recommend in Brazil, by market and date.

## Tests

```
python -m unittest discover -s tests
```

The tests run with no internet access. They cover the checks, the command line, the two eras of the MCP protocol and the output of the original scripts. The CI repeats them on Python 3.9 and 3.13, with and without the optional packages.

## Contributing

Open an issue with the input that produced a wrong or missing finding. A false positive with a reproducible file is the most useful report.

## Cite this repository

Ferraz, L. (2026). *SEO and GEO toolkit* (version 0.1.0). https://github.com/LucasFerrazSEO/seo-geo-toolkit

Citation metadata in [CITATION.cff](CITATION.cff).

## Author

[Lucas Ferraz](https://lucasferraz.com) is an SEO, website development and Generative Engine Optimization specialist and the founder of [Lucas Ferraz SEO](https://lucasferrazseo.com). ORCID: [0009-0004-1265-7226](https://orcid.org/0009-0004-1265-7226).

## License

Code: [MIT](LICENSE). Data (`ai_bots.json` and `ai_referrers.json`) and documentation: [CC BY 4.0](LICENSE-DATA).
