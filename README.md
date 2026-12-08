# Zum Fall · 第四格小馆

A small browser game for practising the German accusative definite article
(`den` / `die` / `das`) through a bakery counter shift. Built with the
[Game-Anything](https://github.com/HKUDS/Game-Anything) harness and template.

**Play:** https://chornensd.github.io/zum-fall/game/

The GitHub Pages site may need to be enabled once for this repository. Locally,
serve the repository root over HTTP and open `/game/`; ES modules do not load
from `file://`.

```bash
python -m http.server 8000
# open http://127.0.0.1:8000/game/
```

## What it does

- **A1 pack:** 28 everyday food and table nouns.
- **B1 pack:** 28 restaurant and kitchen nouns, selectable in the pause menu.
- **Difficulty:** easy / normal / hard = 12 / 10 / 6 mistakes.
- **Mastery loop:** a wrong answer reveals the correct form, costs one chance
  and sends the word back into the pile; answering it later pays the lost point
  back (+2). The word is never cleared by guessing.
- **Structure breakdown:** after each order, the finished German sentence is
  split into subject, verb and accusative object.
- **Locales:** Simplified Chinese, German and English.

## Dictionary data

The game ships a generated snapshot and does not call a dictionary at runtime.

- German headwords, gender, accusative singular and Wiktionary examples:
  `de.wiktionary.org` (CC BY-SA 4.0), with page revision ids in
  `qa/lexicon.json`.
- Examples where Wiktionary had no suitable sentence: Tatoeba
  (CC BY 2.0 FR).
- Level and gender cross-check: the DWDS Goethe A1/A2/B1 word lists.
- Chinese UI glosses are maintained in `scripts/lexicon.seeds.json`; the
  dictionary translation is recorded as `zhDictionary` in the evidence.

Refresh the snapshot with:

```bash
python scripts/sync_lexicon.py --proxy http://127.0.0.1:1080          # A1 pack
python scripts/sync_lexicon.py --pack b1 --proxy http://127.0.0.1:1080 # B1 pack
```

`--check` reports without writing. `--no-tatoeba` keeps Wiktionary examples
only; `--zh-dictionary` prefers the dictionary Chinese translation.

## Checks

The default A1 pack passes 24 of the 26 machine checks that this harness ran.
`art` (A9/A15) and `env` (the mastery gate cannot produce a random-play
20–80% win window) remain known limits. The B1 pack was smoke-tested in the
browser; it is not part of the verified default contract.

The optional B1 pack is deliberately limited to nouns that fit the frame
`Ich nehme ___ X`; service nouns such as *Kellner* would produce nonsense in
this sentence pattern.

## Licence

Code: MIT (see `LICENSE`). The Game-Anything template is MIT, copyright the
Game-Anything contributors. Dictionary and example content keeps its own
licences; see `CREDITS.md`. This is a personal project, not an official
Game-Anything or GameHub release.
