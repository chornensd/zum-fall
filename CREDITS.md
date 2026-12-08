# Sources and licences

Code and game template: MIT. The template and harness come from
Game-Anything (https://github.com/HKUDS/Game-Anything), copyright the
Game-Anything contributors, MIT licensed. The game-specific code is MIT,
copyright 2026 chornensd.

The game ships a generated lexicon snapshot; it does not call an API at runtime.

- German headwords, genus, accusative singular and Wiktionary examples:
  de.wiktionary.org, CC BY-SA 4.0. Each entry in `qa/lexicon.json` records the
  page revision id and URL.
- German example sentences where Wiktionary had no suitable A1 sentence:
  Tatoeba, CC BY 2.0 FR, https://tatoeba.org. Each entry records its sentence
  URL and licence.
- Chinese UI glosses: maintained in `scripts/lexicon.seeds.json`; the dictionary
  translation is kept alongside as `zhDictionary` in `qa/lexicon.json`.

Refresh the snapshot with:

```bash
python scripts/sync_lexicon.py --proxy http://127.0.0.1:1080
```

`--check` reports without writing. `--add Wort` appends a noun to the seed file.

Options: `--no-tatoeba` keeps Wiktionary examples only (gaps stay empty);
`--zh-dictionary` prefers the dictionary Chinese translation; `--add Wort`
adds a noun to the seed list before syncing.

## DWDS

The optional B1 pack and the cross-check use the Goethe A1/A2/B1 word lists
published by DWDS (Digitales Wörterbuch der deutschen Sprache):

- https://www.dwds.de/api/lemma/goethe/A1.json
- https://www.dwds.de/api/lemma/goethe/A2.json
- https://www.dwds.de/api/lemma/goethe/B1.json

DWDS supplies level, genus and nominative article; the game derives the
accusative form and still records the de.wiktionary page for each noun. The
DWDS endpoints are public but their use is governed by the DWDS terms of use;
do not redistribute DWDS content beyond what those terms allow.

Generate the B1 pack with:

```bash
python scripts/sync_lexicon.py --pack b1 --proxy http://127.0.0.1:1080
```

The pack is loaded by `game/data/pack-b1.js` and selected with `?pack=b1`.
