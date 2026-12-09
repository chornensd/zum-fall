#!/usr/bin/env python3
"""Sync the game lexicon from German Wiktionary.

The game ships a generated snapshot, not a live API call: a browser game should
open offline and a dictionary edit must not silently change a lesson.  This
script makes de.wiktionary.org the source of truth and refreshes that snapshot.

Usage:
  python scripts/sync_lexicon.py --check
  python scripts/sync_lexicon.py --proxy http://127.0.0.1:1080
  python scripts/sync_lexicon.py --add Teller

Facts fetched per noun: genus, accusative singular, Chinese translation, one
short example from the target sense, page revision id.  The seed file
(scripts/lexicon.seeds.json) only chooses which nouns to practise and may
override a missing Chinese gloss; it never supplies a gender, article or
example.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT / "scripts" / "lexicon.seeds.json"
B1_SEEDS = ROOT / "scripts" / "lexicon.b1.seeds.json"
RULES = ROOT / "game" / "rules.js"
RULES_JSON = ROOT / "game" / "data" / "rules.json"
DOMAIN = ROOT / "game" / "data" / "domain.source.txt"
LEXICON = ROOT / "qa" / "lexicon.json"
CHECK = ROOT / "qa" / "dictionary-check.json"
B1_LEXICON = ROOT / "qa" / "lexicon-b1.json"
B1_CHECK = ROOT / "qa" / "dictionary-check-b1.json"
PACK_B1 = ROOT / "game" / "data" / "pack-b1.js"
API = "https://de.wiktionary.org/w/api.php"
TATOEBA = "https://tatoeba.org/en/api_v0/search"
DWDS = "https://www.dwds.de/api"
ARTICLES = ["den", "die", "das"]
GENUS_ART = {"m": 0, "f": 1, "n": 2}
GENUS_TEXT = {"m": "m", "f": "f", "n": "n"}
DWDS_GENUS = {"mask.": "m", "fem.": "f", "neutr.": "n"}
PREFER_DICTIONARY_ZH = False

# The official Goethe Wortliste is the article authority for the main pool.
# Wiktionary keeps supplying the accusative form and example, but for these
# homographs its first noun section belongs to another sense.  Keep the table
# here so a later sync cannot silently undo the reviewed articles.
OFFICIAL_ARTICLE_OVERRIDES = {
    "Band": {"art": 1, "genus": "f", "clear_zh": True, "clear_example": True,
             "official": "Goethe A2:546 die Band, -s"},
    "Bar": {"art": 1, "genus": "f", "clear_zh": True, "clear_example": True,
            "official": "Goethe B1:291 die Bar, -s"},
    "Blog": {"art": 0, "genus": "m", "clear_zh": False, "clear_example": False,
             "official": "Goethe B1:293 der Blog, -s"},
    "Gehalt": {"art": 2, "genus": "n", "clear_zh": False, "clear_example": True,
               "official": "Goethe A2:1029 das Gehalt, ¨-er"},
    "Laster": {"art": 0, "genus": "m", "clear_zh": False, "clear_example": True,
               "official": "Goethe B1:4727 der Laster, -"},
    "Plastik": {"art": 2, "genus": "n", "clear_zh": False, "clear_example": True,
                "official": "Goethe B1:5720 das Plastik"},
    "Schild": {"art": 2, "genus": "n", "clear_zh": False, "clear_example": True,
               "official": "Goethe A1:1094 das Schild, -er"},
    "Schnupfen": {"art": 0, "genus": "m", "clear_zh": False, "clear_example": True,
                  "official": "Goethe B1:6375 der Schnupfen"},
    "Virus": {"art": 0, "genus": "m", "clear_zh": False, "clear_example": False,
              "official": "Goethe B1:7831 der Virus, Viren"},
}

OFFICIAL_EXCLUSIONS = {
    "Deutsche": "official list gives der/die (dual article)",
    "Geschwister": "official list gives plural only (die Geschwister)",
}

# Kept deliberately: list notation is not a reason to drop a noun when the
# standard singular has the same article, or when the PDF pair-line is an
# artifact (Kursleiterin printed on the Kursleiter line).
OFFICIAL_EXCEPTIONS = {
    "Jeans": "official (Pl.), standard singular die Jeans",
    "Tropfen": "official (Pl.), standard singular der Tropfen",
    "Kursleiter": "PDF pair-line artifact; official masculine entry der Kursleiter",
}

# One Wiktionary example is grammatical but too long for the opening copy gate.
# Keep the noun; the optional example stays empty under --no-tatoeba.
OFFICIAL_EXAMPLE_CLEARS = {
    "Halle": "opening dictionary line exceeds the plain-language limit",
}

NOUN_HEADING = re.compile(r"^===\s*\{\{Wortart\|Substantiv\|Deutsch\}\}[^\n]*===\s*$", re.M)
ANY_HEADING = re.compile(r"^===[^\n]*===\s*$", re.M)
BED_HEADING = re.compile(r"^\{\{Bedeutungen\}\}\s*$", re.M)
EXAMPLE_HEADING = re.compile(r"^\{\{Beispiele\}\}\s*$", re.M)
SENSE_LINE = re.compile(r"^:\[(\d+)\]\s*(.+)$")
GENUS_LINE = re.compile(r"\|Genus(?:\s*\d+)?\s*=\s*([mfn])")
AKK_LINE = re.compile(r"\|Akkusativ Singular(?:\s*\d+)?\s*=\s*([^\n|]+)")
ZH_TEMPLATE = re.compile(r"\{\{\s*Üt?\s*\|\s*(zh(?:-cn|-tw)?)\s*\|([^|}]+)")


def opener_for(proxy: str | None):
    if proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    return urllib.request.build_opener()


def fetch_pages(titles: list[str], opener, delay: float = 1.2) -> dict[str, dict]:
    pages: dict[str, dict] = {}
    backoff = (5, 10, 20, 40)
    for start in range(0, len(titles), 20):
        if start:
            time.sleep(delay)
        batch = titles[start:start + 20]
        params = {
            "action": "query",
            "titles": "|".join(batch),
            "prop": "revisions",
            "rvprop": "content|ids|timestamp",
            "rvslots": "main",
            "format": "json",
            "formatversion": "2",
            "origin": "*",
        }
        url = API + "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={
            "User-Agent": "ZumFall-lexicon-sync/1.0 (German learning game; local build)",
        })
        for attempt in range(5):
            try:
                with opener.open(request, timeout=90) as response:
                    data = json.load(response)
                break
            except urllib.error.HTTPError as error:
                if error.code not in (429, 503) or attempt == 4:
                    raise
                wait = backoff[attempt]
                print(f"HTTP {error.code} in batch {start // 20 + 1}; retrying in {wait}s", flush=True)
                time.sleep(wait)
        for page in data.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            pages[page["title"]] = page
    return pages


def fetch_dwds_index(opener) -> dict[str, dict]:
    """Load the Goethe A1/A2/B1 word lists published by DWDS, keyed by lemma."""
    index: dict[str, dict] = {}
    for level in ("A1", "A2", "B1"):
        url = f"{DWDS}/lemma/goethe/{level}.json"
        request = urllib.request.Request(url, headers={
            "User-Agent": "ZumFall-lexicon-sync/1.0 (German learning game; local build)",
        })
        try:
            with opener.open(request, timeout=90) as response:
                rows = json.load(response)
        except Exception as error:
            print(f"DWDS {level}: skipped ({error})")
            continue
        for row in rows:
            if row.get("pos") != "Substantiv":
                continue
            forms = row.get("sch") or []
            lemma = (forms[0].get("lemma") or "").strip() if forms else ""
            if not lemma:
                continue
            genera = row.get("genera") or []
            genus = DWDS_GENUS.get(genera[0], "") if genera else ""
            articles = row.get("articles") or []
            article = articles[0] if articles else {"m": "der", "f": "die", "n": "das"}.get(genus, "")
            index[lemma.casefold()] = {
                "level": level,
                "article": article,
                "genus": genus,
                "genera": genera,
                "url": row.get("url", ""),
            }
    return index


def dwds_accusative(article: str, genus: str) -> str:
    if genus == "m":
        return "den"
    if genus == "f":
        return "die"
    if genus == "n":
        return "das"
    return {"der": "den", "die": "die", "das": "das"}.get(article, "")


def attach_dwds(entries: list[dict], index: dict[str, dict]) -> dict:
    checked = matched = 0
    missing, mismatches = [], []
    for entry in entries:
        hit = index.get(entry["noun"].casefold())
        if not hit:
            entry["dwds"] = {"level": None, "article": "", "accusative": "", "genus": "",
                             "genera": [], "url": "", "match": None}
            missing.append(entry["noun"])
            continue
        accusative = dwds_accusative(hit["article"], hit["genus"])
        match = accusative == entry["article"]
        entry["dwds"] = {**hit, "accusative": accusative, "match": match}
        checked += 1
        if match:
            matched += 1
        else:
            mismatches.append(f"{entry['noun']}: Wiktionary {entry['article']} vs DWDS {accusative}")
    return {
        "source": "DWDS Goethe A1/A2/B1 word lists (https://www.dwds.de/api)",
        "checked": checked,
        "matched": matched,
        "missing": missing,
        "mismatches": mismatches,
    }


def noun_sections(text: str) -> list[tuple[int, str]]:
    sections = []
    for heading in NOUN_HEADING.finditer(text):
        start = heading.end()
        following = ANY_HEADING.search(text, start)
        end = following.start() if following else len(text)
        sections.append((start, text[start:end]))
    return sections


def block_lines(block: str, start: int) -> str:
    """Read one template section and stop at the next heading or template block."""
    out = []
    for line in block[start:].splitlines():
        if line.startswith("{{") or line.startswith("==="):
            break
        out.append(line)
    return "\n".join(out)


def parse_senses(block: str) -> dict[str, str]:
    match = BED_HEADING.search(block)
    if not match:
        return {}
    senses = {}
    for line in block_lines(block, match.end()).splitlines():
        found = SENSE_LINE.match(line)
        if found:
            senses[found.group(1)] = clean_wiki(found.group(2))
    return senses


def parse_examples(block: str) -> list[tuple[str, str]]:
    out = []
    for match in EXAMPLE_HEADING.finditer(block):
        for line in block_lines(block, match.end()).splitlines():
            found = SENSE_LINE.match(line)
            if found:
                text = clean_wiki(found.group(2))
                if text:
                    out.append((found.group(1), text))
    return out


def clean_wiki(text: str) -> str:
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S | re.I)
    text = re.sub(r"<ref[^>]*/>", "", text, flags=re.I)
    for _ in range(6):
        shorter = re.sub(r"\{\{[^{}]*\}\}", "", text)
        if shorter == text:
            break
        text = shorter
    text = re.sub(r"\[\[([^|\]]*\|)?([^\]]*)\]\]", r"\2", text)
    text = text.replace("''", "").replace("'''", "")
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^\[\d+\]\s*", "", text)
    return text.strip(" :")


def parse_zh(block: str) -> tuple[str, str]:
    found = []
    for line in block.splitlines():
        if not line.lstrip().startswith("*") or "zh" not in line:
            continue
        for match in ZH_TEMPLATE.finditer(line):
            chars = re.findall(r"[\u4e00-\u9fff]+", match.group(2))
            if chars:
                found.append((match.group(1), "".join(chars)))
    if not found:
        return "", ""
    priority = {"zh-cn": 0, "zh": 1, "zh-tw": 2}
    found.sort(key=lambda item: priority.get(item[0], 9))
    return found[0][1], found[0][0]


def pick_section(sections: list[str], hint: str) -> tuple[str, dict[str, str]]:
    best = None
    best_score = -1
    for block in sections:
        senses = parse_senses(block)
        score = 0
        if hint:
            pattern = re.compile(hint, re.I)
            for text in senses.values():
                if pattern.search(text):
                    score = max(score, 2)
        if not senses:
            score = min(score, 1)
        if score > best_score:
            best, best_score = block, score
    return best or "", parse_senses(best or "")


def pick_example(block: str, senses: dict[str, str], hint: str, noun: str, example_hint: str = "") -> tuple[str, str]:
    target = ""
    if hint:
        pattern = re.compile(hint, re.I)
        for number, text in senses.items():
            if pattern.search(text):
                target = number
                break
    examples = parse_examples(block)
    if target:
        candidates = [text for number, text in examples if number == target]
    else:
        candidates = [text for _, text in examples]
    if not candidates:
        candidates = [text for _, text in examples]
    if example_hint:
        pattern = re.compile(example_hint, re.I)
        candidates = [text for text in candidates if pattern.search(text)]
        if not candidates:
            return "", target
    def quality(text: str):
        # Prefer short, unquoted, ordinary sentences that name the noun.
        return (
            0 if names_noun(text, noun) else 1,
            1 if ("„" in text or '"' in text) else 0,
            abs(len(text) - 55),
        )
    candidates = [text for text in candidates if 15 <= len(text) <= 150]
    candidates.sort(key=quality)
    return (candidates[0], target) if candidates else ("", target)


def names_noun(text: str, noun: str) -> bool:
    """True when the noun appears as a word, not inside a compound such as Butterkäse."""
    return re.search(r"(?<![A-Za-zÄÖÜäöüß])" + re.escape(noun), text) is not None


def tatoeba_translation(result: dict) -> tuple[str, str]:
    """Return (Chinese text, license) preferring a simplified-script translation."""
    for group in result.get("translations", []):
        for translation in group:
            if translation.get("lang") != "cmn":
                continue
            text = translation.get("text", "")
            for alt in translation.get("transcriptions", []):
                if alt.get("lang_tag") == "zh-Hans" or alt.get("script") == "Hans":
                    text = alt.get("text") or text
                    break
            return text, result.get("license", "")
    return "", result.get("license", "")


def fetch_tatoeba(noun: str, opener) -> dict | None:
    """Find one short German sentence that names the noun and has a Chinese translation."""
    params = {
        "from": "deu",
        "to": "cmn",
        "query": noun,
        "orphans": "no",
        "unapproved": "no",
        "sort": "relevance",
        "perPage": 20,
    }
    request = urllib.request.Request(TATOEBA + "?" + urllib.parse.urlencode(params), headers={
        "User-Agent": "ZumFall-lexicon-sync/1.0 (German learning game; local build)",
    })
    try:
        with opener.open(request, timeout=60) as response:
            data = json.load(response)
    except Exception:
        return None
    best = None
    for result in data.get("results", []):
        text = clean_wiki(result.get("text", ""))
        if not (8 <= len(text) <= 90) or not names_noun(text, noun):
            continue
        if "„" in text or '"' in text:
            continue
        zh, license_text = tatoeba_translation(result)
        simple = re.match(r"^(Ich|Du|Er|Sie|Es|Wir|Ihr|Bitte|Ein|Eine|Zwei|Zweimal|Was|Wer|Wo|Trink|Trinken|Koch|Kocht|Schneide|Lass|Nimm|Habt|Hast|Möchte|Möchten|Wollen)\b", text)
        score = (0 if simple else 1, 0 if zh else 1, len(text))
        if best is None or score < best[0]:
            best = (score, {
                "example": text,
                "exampleTranslation": zh,
                "exampleSource": "Tatoeba",
                "exampleUrl": f"https://tatoeba.org/en/sentences/show/{result.get('id')}",
                "exampleLicense": license_text or "CC BY 2.0 FR",
            })
    return best[1] if best else None


def parse_page(page: dict, seed: dict) -> dict:
    text = page["revisions"][0]["slots"]["main"]["content"]
    noun = seed["noun"]
    sections = [block for _, block in noun_sections(text)]
    block, senses = pick_section(sections, seed.get("sense", ""))
    genera = []
    accusatives = []
    if block:
        genera = GENUS_LINE.findall(block)
        accusatives = [value.strip() for value in AKK_LINE.findall(block)]
    # Some entries list a second genus first (Teller: Genus 1=m, Genus 2=n).
    genus = genera[0] if genera else ""
    art = GENUS_ART.get(genus)
    zh_dictionary, zh_code = parse_zh(text)
    zh = zh_dictionary
    override = seed.get("zh")
    if zh_dictionary and (PREFER_DICTIONARY_ZH or not override):
        zh = zh_dictionary
        zh_source = "dictionary"
    elif override:
        zh = override
        zh_source = "seed-override"
    else:
        zh_source = "dictionary" if zh else "missing"
    example, example_sense = pick_example(block, senses, seed.get("sense", ""), noun, seed.get("example", ""))
    return {
        "noun": noun,
        "genus": genus,
        "genera": sorted(set(genera)),
        "article": ARTICLES[art] if art is not None else "",
        "art": art,
        "accusative": accusatives[0] if accusatives else "",
        "zh": zh,
        "zhDictionary": zh_dictionary,
        "zhSource": zh_source,
        "zhCode": zh_code,
        "level": seed.get("level", ""),
        "sense": seed.get("sense", ""),
        "senseText": senses.get(example_sense, "") if example_sense else "",
        "example": example,
        "exampleTranslation": "",
        "exampleSource": "de.wiktionary.org" if example else "",
        "exampleUrl": "",
        "exampleLicense": "CC BY-SA 4.0" if example else "",
        "url": "https://de.wiktionary.org/wiki/" + urllib.parse.quote(noun.replace(" ", "_")),
        "revid": page["revisions"][0].get("revid"),
        "timestamp": page["revisions"][0].get("timestamp"),
    }


def clear_example(entry: dict) -> None:
    entry["example"] = ""
    entry["exampleTranslation"] = ""
    entry["exampleSource"] = ""
    entry["exampleUrl"] = ""
    entry["exampleLicense"] = ""
    entry["senseText"] = ""


def apply_official_article(entry: dict) -> None:
    rule = OFFICIAL_ARTICLE_OVERRIDES.get(entry["noun"])
    if rule:
        entry["art"] = rule["art"]
        entry["article"] = ARTICLES[rule["art"]]
        entry["genus"] = rule["genus"]
        entry["genera"] = [rule["genus"]]
        if rule["clear_zh"]:
            entry["zh"] = ""
            entry["zhDictionary"] = ""
            entry["zhCode"] = ""
            entry["zhSource"] = "official-sense-empty"
        if rule["clear_example"]:
            clear_example(entry)
    if entry["noun"] in OFFICIAL_EXAMPLE_CLEARS:
        clear_example(entry)


def js_string(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def generated_block(entries: list[dict]) -> str:
    lines = ["    words: ["]
    for entry in entries:
        if entry["art"] is None or not entry["accusative"]:
            continue
        fields = (f"noun: {js_string(entry['noun'])}, zh: {js_string(entry['zh'])}, art: {entry['art']}, "
                  f"accusative: {js_string(entry['accusative'])}, level: {js_string(entry['level'])}")
        if entry["example"]:
            fields += f", example: {js_string(entry['example'])}, exampleSource: {js_string(entry['exampleSource'])}"
        lines.append(f"      {{ {fields} }},")
    lines.append("    ],")
    return "\n".join(lines)


def update_rules(entries: list[dict]) -> None:
    source = RULES.read_text(encoding="utf-8")
    pattern = re.compile(r"(?s)(// BEGIN LEXICON[^\n]*\n).*?(\n\s*// END LEXICON)")
    if not pattern.search(source):
        raise SystemExit("rules.js is missing the LEXICON markers")
    replaced = pattern.sub(lambda m: m.group(1) + generated_block(entries) + m.group(2), source)
    RULES.write_text(replaced, encoding="utf-8")


def update_rules_json(entries: list[dict]) -> None:
    data = json.loads(RULES_JSON.read_text(encoding="utf-8"))
    data["words"] = [
        {"noun": entry["noun"], "art": entry["art"], "zh": entry["zh"],
         "accusative": entry["accusative"], "level": entry["level"],
         "example": entry["example"], "exampleSource": entry["exampleSource"]}
        for entry in entries
        if entry["art"] is not None and entry["accusative"]
    ]
    RULES_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def update_domain(entries: list[dict], fetched: str) -> None:
    dual = [entry["noun"] for entry in entries if len(entry["genera"]) > 1]
    rows = []
    for entry in entries:
        genera = ", ".join(entry["genera"]) or "?"
        dwds = entry["dwds"]
        dwds_text = (f"DWDS {dwds['level']} {dwds['accusative']} "
                     f"({'match' if dwds.get('match') else 'missing' if dwds.get('match') is None else 'MISMATCH'})"
                     if dwds.get("level") else "DWDS not listed")
        rows.append(
            f"- [{entry['level']}] {entry['article']} {entry['noun']}: genus {genera}; Akkusativ Singular {entry['accusative'] or '?'}; "
            f"{dwds_text}; example: {entry['example'] or '(none selected)'} [{entry['exampleSource'] or 'none'}] — "
            f"{entry['url']} (revid {entry['revid']})"
        )
    text = f"""# Domain source: German accusative definite article, Goethe A1-B1 nouns

## Rule (K1)
Akkusativ Singular, bestimmter Artikel: Maskulinum der -> den; Femininum die -> die;
Neutrum das -> das. Beispiel: Ich brauche den Kaffee / die Suppe / das Brot.

## Word list, fetched from de.wiktionary.org (Genus + Akkusativ Singular + example)

<!-- BEGIN LEXICON -->
{chr(10).join(rows)}
<!-- END LEXICON -->

## Boundary
Dual-gender nouns in this list: {', '.join(dual) or '(none)'}. For those the game uses the first listed standard article and the other variant is not asked, so a correct answer never depends on a regional reading.
Weak nouns use the accusative form in the sentence (for example Student -> Studenten).

## Provenance
Paradigm as taught at CEFR A1 and as described in Duden's guidance on article declension.
Genus and Akkusativ form: de.wiktionary.org, fetched {fetched}; raw evidence in qa/lexicon.json.
Cross-check: DWDS Goethe A1/A2/B1 word lists (https://www.dwds.de/api), fetched in the same run; mismatches are reported in qa/lexicon.json.
Chinese UI glosses are seed overrides in scripts/lexicon.seeds.json (the dictionary translation is recorded as zhDictionary).
Examples: de.wiktionary.org where a suitable sense was found, otherwise Tatoeba (CC BY 2.0 FR); each row records its source.
"""
    DOMAIN.write_text(text, encoding="utf-8")


def write_pack_b1(entries: list[dict], fetched: str) -> None:
    payload = {
        "id": "b1",
        "label": "B1",
        "title": "Zum Fall · B1",
        "generated": fetched,
        "source": "de.wiktionary.org + DWDS Goethe A1/A2/B1 word lists",
        "words": [
            {
                "noun": entry["noun"],
                "zh": entry["zh"],
                "art": entry["art"],
                "accusative": entry["accusative"],
                "example": entry["example"],
                "exampleSource": entry["exampleSource"],
                "level": entry["dwds"].get("level") or "",
            }
            for entry in entries
        ],
    }
    PACK_B1.parent.mkdir(parents=True, exist_ok=True)
    PACK_B1.write_text("window.GA_PACK_B1 = " + json.dumps(payload, ensure_ascii=False, indent=2) + ";\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fetch and report, write nothing")
    parser.add_argument("--proxy", help="HTTP(S) proxy, for example http://127.0.0.1:1080")
    parser.add_argument("--pack", choices=("main", "b1"), default="main", help="main Goethe A1-B1 pool or the B1 restaurant pack")
    parser.add_argument("--add", metavar="NOUN", help="append a noun to the seed file before syncing")
    parser.add_argument("--no-tatoeba", action="store_true", help="keep Wiktionary examples only; leave gaps empty")
    parser.add_argument("--zh-dictionary", action="store_true", help="prefer de.wiktionary Chinese translations over the UI glosses")
    parser.add_argument("--delay", type=float, default=1.2, help="seconds between Wiktionary batches (default: 1.2)")
    parser.add_argument("--min-words", type=int, default=0, help="minimum number of valid nouns required (default: 0)")
    args = parser.parse_args()
    global PREFER_DICTIONARY_ZH
    PREFER_DICTIONARY_ZH = args.zh_dictionary
    seeds_path = B1_SEEDS if args.pack == "b1" else SEEDS

    seeds_data = json.loads(seeds_path.read_text(encoding="utf-8"))
    if args.add:
        if not any(row["noun"].casefold() == args.add.casefold() for row in seeds_data["words"]):
            seeds_data["words"].append({"noun": args.add, "sense": ""})
            seeds_path.write_text(json.dumps(seeds_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"added {args.add} to {seeds_path.relative_to(ROOT)}")
    words = seeds_data["words"]
    proxy = args.proxy or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    opener = opener_for(proxy)
    pages = fetch_pages([row["noun"] for row in words], opener, args.delay)
    dwds_index = fetch_dwds_index(opener)

    entries = []
    dropped = []
    for seed in words:
        if args.pack == "main" and seed["noun"] in OFFICIAL_EXCLUSIONS:
            dropped.append(f"{seed['noun']}: {OFFICIAL_EXCLUSIONS[seed['noun']]}")
            continue
        page = pages.get(seed["noun"])
        if not page:
            dropped.append(f"{seed['noun']}: page missing")
            continue
        entry = parse_page(page, seed)
        if entry["art"] is None:
            dropped.append(f"{seed['noun']}: no genus")
            continue
        if not entry["accusative"]:
            dropped.append(f"{seed['noun']}: no accusative singular")
            continue
        entries.append(entry)

    # Wiktionary examples are first choice; Tatoeba is optional and disabled for the full pool.
    for entry in entries:
        if not entry["example"] and not args.no_tatoeba:
            hit = fetch_tatoeba(entry["noun"], opener)
            if hit:
                entry.update(hit)

    if args.pack == "main":
        for entry in entries:
            apply_official_article(entry)

    dwds_summary = attach_dwds(entries, dwds_index)
    fetched = dt.date.today().isoformat()
    print(f"{len(entries) + len(dropped)}/{len(words)} nouns requested from de.wiktionary.org [{args.pack} pack]")
    print(f"valid={len(entries)} dropped={len(dropped)}")
    if args.pack == "main":
        print("official article overrides: " + ", ".join(sorted(OFFICIAL_ARTICLE_OVERRIDES)))
        print("official exclusions: " + ", ".join(sorted(OFFICIAL_EXCLUSIONS)))
        print("official exceptions kept: " + ", ".join(sorted(OFFICIAL_EXCEPTIONS)))
        print("official example clears: " + ", ".join(sorted(OFFICIAL_EXAMPLE_CLEARS)))
    for entry in entries:
        dwds = entry["dwds"]
        dwds_text = f"DWDS {dwds['level']} {dwds['accusative']}" if dwds.get("level") else "DWDS —"
        print(
            f"  {entry['noun']:14} [{entry['level']}] {entry['article']:4} genus={','.join(entry['genera']) or '?':3} "
            f"{dwds_text:12} zh={entry['zh'] or '—':6} example={entry['example'][:42]!r} [{entry['exampleSource'] or 'none'}]"
        )
    if dropped:
        print("\ndropped:")
        for row in dropped:
            print("  - " + row)
    print(f"DWDS cross-check: {dwds_summary['matched']}/{dwds_summary['checked']} matched, "
          f"{len(dwds_summary['missing'])} not in Goethe lists, "
          f"{len(dwds_summary['mismatches'])} mismatches")
    for row in dwds_summary["mismatches"]:
        print("  - " + row)
    missing_zh = sum(1 for entry in entries if not entry["zh"])
    missing_example = sum(1 for entry in entries if not entry["example"])
    print(f"optional gaps: zh={missing_zh}, example={missing_example}")

    if args.check:
        return 0 if len(entries) >= args.min_words else 1

    if len(entries) < args.min_words:
        raise SystemExit(f"refusing to write: valid={len(entries)} < min-words={args.min_words}")
    if not entries:
        raise SystemExit("nothing to write")

    lexicon_payload = {
        "source": "de.wiktionary.org MediaWiki API + DWDS Goethe A1/A2/B1 word lists",
        "fetched": fetched,
        "pack": args.pack,
        "articles": ARTICLES,
        "dwds": dwds_summary,
        "words": entries,
    }
    check_rows = [
        {
            "noun": entry["noun"],
            "game_article": entry["article"],
            "accepted_genera": entry["genera"],
            "akkusativ_singular": entry["accusative"],
            "match": entry["art"] is not None and bool(entry["accusative"]),
            "url": entry["url"],
            "revid": entry["revid"],
            "zh": entry["zh"],
            "zhSource": entry["zhSource"],
            "example": entry["example"],
            "exampleSource": entry["exampleSource"],
            "exampleUrl": entry["exampleUrl"],
            "exampleLicense": entry["exampleLicense"],
            "dwdsLevel": entry["dwds"].get("level"),
            "dwdsArticle": entry["dwds"].get("accusative"),
            "dwdsMatch": entry["dwds"].get("match"),
        }
        for entry in entries
    ]
    if args.pack == "main":
        LEXICON.write_text(json.dumps(lexicon_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        CHECK.write_text(json.dumps({
            "source": "de.wiktionary.org MediaWiki API + DWDS Goethe lists",
            "checked": len(entries),
            "fetched": fetched,
            "mismatches": [entry["noun"] for entry in entries
                           if entry["art"] is None or not entry["accusative"]],
            "dwds": dwds_summary,
            "rows": check_rows,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        update_rules(entries)
        update_rules_json(entries)
        update_domain(entries, fetched)
        print(f"\nwrote {LEXICON.relative_to(ROOT)}, {CHECK.relative_to(ROOT)}, rules.js, rules.json, domain.source.txt")
        print(f"rules.js size: {RULES.stat().st_size} bytes")
    else:
        B1_LEXICON.write_text(json.dumps(lexicon_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        B1_CHECK.write_text(json.dumps({
            "source": "de.wiktionary.org MediaWiki API + DWDS Goethe lists",
            "checked": len(entries),
            "fetched": fetched,
            "mismatches": [entry["noun"] for entry in entries
                           if entry["art"] is None or not entry["accusative"]],
            "dwds": dwds_summary,
            "rows": check_rows,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        write_pack_b1(entries, fetched)
        print(f"\nwrote {B1_LEXICON.relative_to(ROOT)}, {B1_CHECK.relative_to(ROOT)}, pack-b1.js")
    return 0

if __name__ == "__main__":
    sys.exit(main())
