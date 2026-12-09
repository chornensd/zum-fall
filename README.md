# Zum Fall · 第四格小馆

A small browser game for practising the German accusative definite article
(`den` / `die` / `das`) through a bakery counter shift. Built with the
[Game-Anything](https://github.com/HKUDS/Game-Anything) harness and template.

**Play:** https://chornensd.github.io/zum-fall/game/

The game is served from GitHub Pages. Locally, serve the repository root over
HTTP and open `/game/`; ES modules do not load from `file://`.

```bash
python -m http.server 8000
# open http://127.0.0.1:8000/game/
```

## What it does

- **Main pool:** 1,319 Goethe A1–B1 nouns, with 28 dealt per shift; difficulty chooses easy A1 / normal A1–A2 / hard A1–B1.
- **B1 pack:** 28 restaurant and kitchen nouns, selectable in the pause menu and always played as the whole pack.
- **Difficulty:** easy / normal / hard = 12 / 10 / 6 mistakes.
- **Mastery loop:** a wrong answer reveals the correct form, costs one chance
  and sends the word back into the pile; answering it later pays the lost point
  back (+2). The word is never cleared by guessing.
- **Structure breakdown:** after each order, the finished German sentence is
  split into subject, verb and accusative object.
- **Sentence frame:** `Ich brauche ...`; weak nouns use their accusative form
  (for example `den Studenten`). When a Chinese gloss is missing, the ticket
  omits the empty parenthesis instead of showing `（）`.
- **Locales:** Simplified Chinese, German and English.

## Dictionary data

The game ships a generated snapshot and does not call a dictionary at runtime.

- Selection source: the official Goethe-Institut Wortliste A1/A2/B1. The
  original 1,386 nouns become 1,319 usable entries after 19 mechanical
  removals, 46 Wiktionary gaps and 2 sense-level removals (der/die
  Deutsche and plural-only Geschwister); the PDFs are not distributed with
  the repository (see `CREDITS.md`).
- German headwords, gender, accusative singular and Wiktionary examples:
  `de.wiktionary.org` (CC BY-SA 4.0), with page revision ids in
  `qa/lexicon.json`.
- Examples: de.wiktionary.org where a suitable sense exists. The full-pool
  sync uses `--no-tatoeba`, so missing examples stay empty rather than being
  invented.
- Level and gender cross-check: the DWDS Goethe A1/A2/B1 word lists.
- Chinese UI glosses are maintained in `scripts/lexicon.seeds.json`; the
  dictionary translation is recorded as `zhDictionary` in the evidence.

Refresh the snapshot with:

```bash
python scripts/sync_lexicon.py --proxy http://127.0.0.1:8086 --min-words 1200 --no-tatoeba
python scripts/sync_lexicon.py --pack b1 --proxy http://127.0.0.1:8086
```

`--check` reports without writing. `--no-tatoeba` keeps Wiktionary examples
only; `--zh-dictionary` prefers the dictionary Chinese translation.

## Checks

The current package runs 28 suites: 24 pass. `art` (A9/A15) and `env` (the
mastery gate cannot produce a random-play 20–80% win window) remain known
limits, and `firstlook`/`blind` are not run in this build. The `spec` suite
builds 6 requirements and reports 0 broken. The B1 pack was smoke-tested in
the browser; it is not part of the verified default contract.

The optional B1 pack is deliberately limited to nouns that fit the frame
`Ich brauche ___ X`; service nouns such as *Kellner* would produce nonsense in
this sentence pattern.

## Licence

Code: MIT (see `LICENSE`). The Game-Anything template is MIT, copyright the
Game-Anything contributors. Dictionary and example content keeps its own
licences; see `CREDITS.md`. This is a personal project, not an official
Game-Anything or GameHub release.
