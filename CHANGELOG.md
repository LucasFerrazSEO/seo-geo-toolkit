# Changelog

## 0.1.0

First version. One Python package with 19 checks, a command line and a read-only MCP server.

The checks come from the scripts of the [seo-geo-skills](https://github.com/LucasFerrazSEO/seo-geo-skills) plugin, and the tests compare the output of both. These differences are intentional:

- `lint` joins the paragraph check and the section check.
- `serp-overlap` also shows the dominant page type and never fetches a search result.
- `faq-parity` recognizes FAQ headings in English, Portuguese and Spanish, and reads JSON-LD in a list.
- `directives` reads meta attributes in any order, the `X-Robots-Tag` header of the page and a directive addressed to one bot.
- `jsonld` reports a block with invalid JSON instead of skipping it in silence.
- `markdown` does not remove `html`, `body`, `main` or `article` because of a class name.
- `og-image` accepts a relative image address.
- `duplicates` has no semantic mode.
- `links` stops with an error when the start page does not answer, returns an error status, is blocked by robots.txt or is not HTML. The script reported no problem with zero pages.
- `links` reads only the `<loc>` of each sitemap entry, so an image in the sitemap is no longer an orphan page. It also reads `.xml.gz`.
- `links` lists an address that the network policy refuses as not checked, not as broken, and counts targets blocked by robots.txt apart.
- Every result has `complete`, false when a time, request or size limit left part of the input out.
- The exit code is 0 when the check runs. Use `--strict` to get 1 when it finds a problem.
