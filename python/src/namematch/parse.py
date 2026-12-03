"""Turn a raw owner-name string into structured persons and organisations.

Handles the shapes seen across Draft Khata, Aadhaar, registered deeds and property tax:
several owners in one string, numbering, honorifics, relation clauses (S/o, W/o, bin, ಕೋಂ),
GPA / "rep by" clauses, aliases, companies, placeholders, joined initials and Kannada script.
"""

import re
from dataclasses import dataclass, field

from .phonetic import canonical
from .rules import RULES
from .switches import ON
from .translit import KN_CLOSE, KN_OPEN, has_kannada, to_latin

_L = RULES["lists"]
_HONORIFICS = set(RULES["honorifics"])
_FEMALE_HON = set(RULES["female_honorifics"])
_MALE_HON = set(RULES["male_honorifics"])
# Title words that are also given names, kept when nothing else is left ("Miss Kumari").
_TITLE_OR_NAME = {"kumari", "baby", "master", "major", "selvi", "chiranjeevi"}
# Of those, the ones that are given names too: Master and Major are only titles.
_NAME_WORDS = {"kumari", "kumaari", "baby", "bebi", "selvi", "chiranjeevi"}     # bebi, kumaari: ಬೇಬಿ, ಕುಮಾರಿ
_HONORIFICS_ANYWHERE = {"late", "smt", "mrs", "mr", "dr", "shrimati", "srimati", "smti"}
_ORG_WORDS = set(_L["org_words"]) - {"m/s"}
_PLACEHOLDERS = set(RULES["lists"]["placeholders"]) if "placeholders" in RULES["lists"] else set()
_VARIANT_WORDS = {m for g in RULES["variants"]["groups"] for m in g}
_VOWELS = set("aeiouy")
# Initials spelled out in English letters by the digitisers ("EM ANITA" = M Anita).
_SPELLED_INITIALS = {"em": "m", "en": "n", "es": "s", "el": "l", "aar": "r", "ech": "h", "hech": "h", "jee": "g",
                     "dablyu": "w", "dabalyu": "w", "dablu": "w"}
_FILLER = {"his", "her", "their", "its", "the", "holder", "gpa", "by", "of", "power", "attorney", "agreement", "sale"}
# Titles that, in the middle of a name, start the next owner: "Mr VIKRAM S Mrs MEGHANA P D". Not sri / shri,
# which are also parts of names (Naga Sri Devi), nor ms, which is often the initials M S.
_OWNER_TITLES = {"mr", "mrs", "smt", "smti", "shrimati", "srimati", "shreemati", "sreemathi", "shreemathi",
                 "shrimathi", "sreemati", "miss"}

_SCRIPT_EDGE = re.compile(r"(?<=[A-Za-z])(?=[\u0c80-\u0cff])|(?<=[\u0c80-\u0cff])(?=[A-Za-z])")

# Marker tokens inserted into the text before tokenising.
SEP, REL, REP, ALIAS = "\x01sep", "\x01rel", "\x01rep", "\x01alias"
AND = "\x01and"                # "and" between names: a new owner, except inside a representative clause


@dataclass
class Token:
    text: str
    initial: bool
    kn: bool = False            # came from Kannada script (cross_script)

    def __repr__(self) -> str:
        return self.text.upper() + "." if self.initial else self.text


@dataclass
class Person:
    tokens: list[Token]
    aliases: list[list[Token]] = field(default_factory=list)
    relative: list[Token] = field(default_factory=list)
    gender: str = ""            # "m", "f" or "" from honorific / relation evidence
    relation: str = ""          # kind of the relation clause: "s/o", "w/o", "bin", "kom", ...
    role: str = "owner"         # "owner" or "representative"
    firm: bool = False          # written as "M/s <person name>": a proprietorship
    sri: bool = False           # a leading Sri / Shri / Sree was dropped as a title (it may be part of the name)
    kumari: bool = False        # a leading Kumari (Miss) was dropped as a title: the record calls her a girl

    @property
    def full(self) -> list[str]:
        return [t.text for t in self.tokens if not t.initial]

    @property
    def initials(self) -> list[str]:
        return [t.text for t in self.tokens if t.initial]

    def __repr__(self) -> str:
        s = " ".join(map(repr, self.tokens))
        if self.relative:
            s += " (rel " + " ".join(map(repr, self.relative)) + ")"
        if self.gender:
            s += f" [{self.gender}]"
        if self.role != "owner":
            s += f" <{self.role}>"
        return s


@dataclass
class Organisation:
    tokens: list[str]
    raw: str

    def __repr__(self) -> str:
        return "ORG(" + " ".join(self.tokens) + ")"


@dataclass
class ParsedName:
    raw: str
    persons: list[Person]
    orgs: list[Organisation]
    representatives: list[Person]
    placeholder: bool
    script: str                 # "latin" or "kannada"
    rep_only: bool = False      # the owner was read from a representative clause, nobody else being named

    @property
    def empty(self) -> bool:
        return not self.persons and not self.orgs


def _phrase_regex(phrases, marker):
    alts = sorted((re.escape(p).replace(r"\ ", r"[\s.]*") for p in phrases), key=len, reverse=True)
    return re.compile(r"(?<![a-z\x01:])(?:" + "|".join(alts) + r")(?![a-z])"), marker


# "S/o", "s / o", "S\\o", "s/olate", and the slash lost in digitisation ("W O") between words.
_REL_SLASH = re.compile(r"(?<![a-z/])([sdwhc])\s*[/\\]\s*o(?=late(?![a-z])|[^a-z]|$)\.?"
                        r"|(?<=[a-z])([sdw])/o(?=[^a-z]|$)"
                        r"|(?<![a-z.])([sdw])\s+o(?=\s+[a-z])(?![a-z])"
                        r"|(?<![a-z])([sdw])\.\s*o\.")
# "<agent> GPA holder for <owner>": the owner comes after.
_HOLDER_FOR = re.compile(r"^(.*?)(?<![a-z])(?:(?:is\s+)?(?:the\s+)?(?:(?:gpa|spa|poa|pa|power of attorney)\s*)?holders?"
                         r"|is\s+(?:the\s+)?(?:gpa|spa|poa|pa))\s+(?:for|of)(?![a-z])(.*)$")
_REL_WORDS = [k for k in RULES["relations"] if "/" not in k]
_REL_GENDER = RULES["relations"]
_SUBS = [
    _phrase_regex(_L["trailing"], " "),
    _phrase_regex([p for p in _L["representation"]], f" {REP} "),
    _phrase_regex([a for a in _L["alias"] if a != "@"], f" {ALIAS} "),
    _phrase_regex(_REL_WORDS, None),
]


def _relation_marker(m: re.Match) -> str:
    """'son of' -> ' \\x01rel:son_of '. Outside the f-string: Python 3.11 allows no backslash in one."""
    kind = re.sub(r"[\s.]+", " ", m.group(0)).strip().replace(" ", "_")
    return f" {REL}:{kind} "


_ABBREV_DR = re.compile(r"(?<![a-z])daa?\s*(?:\|\||//|\\\\)\s*")
_ABBREV_MS = re.compile(r"(?<![a-z])(?:mey?\s*(?:\|\||//|\\\\|!!)|meii(?![a-z]))\s*")     # MEII: ME|| with the bars read as II
_SRI_WORDS = {"sri", "shri", "shree", "sree", "srii"}


_KUMARI_WORDS = {"kumari", "kumaari", "kum"}


def _leading_kumari(words: list[str]) -> bool:
    """A Kumari among the titles in front of the name, dropped as Miss ('KUMARI SWAMY' reads kumari, swamy)."""
    for w in words:
        if w not in _HONORIFICS:
            return False
        if w in _KUMARI_WORDS:
            return True
    return False


def _leading_sri(words: list[str]) -> bool:
    """A Sri among the titles in front of the name ('SMT. SRI-VANI' reads smt, sri, vani)."""
    for w in words:
        if w not in _HONORIFICS:
            return False
        if w in _SRI_WORDS:
            return True
    return False
_ROLE_WORDS = {"occupier", "occupiers", "anubhavadararu", "anubhavadara", "anubhavadar", "anubhavadaru", "minor", "being"}


def _mark(text: str) -> str:
    text = re.sub(r"[=*_~`^]", "", text)
    if ON["kannada_abbrev"]:
        # Kannada abbreviations written with a double danda: ಡಾ|| (Dr) as "DA//", "DA||", ಮೆ|| (M/s) as "ME||".
        text = _ABBREV_MS.sub(" m/s ", _ABBREV_DR.sub(" dr ", text))
    if ON["holder_for"]:
        text = "|".join(_HOLDER_FOR.sub(r"\2 rep by \1", part) for part in text.split("|"))
    text = text.replace("@", f" {ALIAS} ")
    text = _REL_SLASH.sub(lambda m: f" {REL}:{next(g for g in m.groups() if g)}/o ", text)
    for regex, marker in _SUBS:
        if marker is None:
            text = regex.sub(_relation_marker, text)
        else:
            text = regex.sub(marker, text)
    # Owner separators. "an" is a common typo for "and" between names.
    text = re.sub(r"[|;&+()\[\]{}\n\t]", f" {SEP} ", text)
    # "mattu" is Kannada for "and", left untranslated by the digitisers.
    # "nad" and "amd" are typing slips of "and" (SUMA NAD KAVERI).
    text = re.sub(r"(?<![a-z\x01:])(and|an|nad|amd|with|mattu|maththu|haagu)(?![a-z])", f" {AND} ", text)
    if ON["comma_initials"] and "," in text:
        # 'MEERA,K,BHAT', 'T,R,DINESH', 'V.K,DINESH': a comma beside a chunk of initials only
        # separates the parts of one name, not two owners.
        chunks = text.split(",")
        inits = [bool(re.fullmatch(r"[\s.]*(?:[a-z][\s.]+){0,3}[a-z][\s.]*", c)) for c in chunks]
        text = chunks[0]
        for k in range(1, len(chunks)):
            # Never across a relation clause: in 'LAKSHMI W/O RAMESH,K,SURESH' K belongs to the next owner.
            join = (inits[k - 1] or inits[k]) and REL not in chunks[k - 1] and REL not in chunks[k]
            text += (" " if join else f" {SEP} ") + chunks[k]
    text = re.sub(r",", f" {SEP} ", text)
    # Numbering ("1.", "2)", "(3)") and stray digits separate owners; digits inside words are OCR slips.
    text = re.sub(r"(?<![a-z0-9])\d+(?![a-z0-9])", f" {SEP} ", text)
    text = re.sub(r"[a-z]*\d[a-z0-9]*", _ocr_digits, text)
    return text


_OCR = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "6": "g", "8": "b", "9": "g", "2": "z", "7": "t"})


def _ocr_digits(m: re.Match) -> str:
    word = m.group(0)
    return word.translate(_OCR) if re.search(r"[a-z]", word) else f" {SEP} "


def _join_letters(words: list[str]) -> list[str]:
    out, run = [], ""
    for w in words:
        if len(w) == 1:
            run += w
            continue
        if run:
            out.append(run)
            run = ""
        out.append(w)
    if run:
        out.append(run)
    return [w for w in out if w not in ("p",)]


def _split_word(word: str, kn: bool = False) -> list[Token]:
    """Short vowel-less clusters are joined initials: 'ns' -> N S, 'kb' -> K B."""
    if ON["spelled_initials"] and word in _SPELLED_INITIALS:
        return [Token(_SPELLED_INITIALS[word], True, kn)]
    if len(word) == 1:
        return [Token(word, True, kn)]
    if len(word) <= 3 and not (set(word) & _VOWELS) and word not in _VARIANT_WORDS:
        return [Token(c, True, kn) for c in word]
    return [Token(word, False, kn)]


def _clean_person(words: list[str], kn: frozenset = frozenset()) -> tuple[list[Token], str]:
    gender = ""
    original = words
    # Leading honorifics, possibly several ("mr dr", "surg lt cdr").
    while words and words[0] in _HONORIFICS:
        if words[0] in _FEMALE_HON:
            gender = "f"
        elif words[0] in _MALE_HON:
            gender = "m"
        words = words[1:]
    words = [w for w in words if w not in _HONORIFICS_ANYWHERE]
    if not words and original and original[-1] in _TITLE_OR_NAME:
        words = original[-1:]           # "Miss Kumari": the title word is the name
    elif ON["keep_name_word"] and any(w in _NAME_WORDS for w in original) \
            and not any(not t.initial for w in words for t in _split_word(w)):
        # "SELVI B", "BABY K": without the title only initials are left, so the title word is the name.
        words = [w for w in original if w in _NAME_WORDS or w in words]
    tokens = [t for w in words for t in _split_word(w, w in kn)]
    return tokens, gender


def _is_org(words: list[str], raw_segment: str) -> bool:
    return "m/s" in raw_segment or "m/ s" in raw_segment or any(w in _ORG_WORDS for w in words)


def parse(raw: str) -> ParsedName:
    raw = raw or ""
    script = "kannada" if has_kannada(raw) else "latin"
    source = raw.replace(KN_OPEN, "").replace(KN_CLOSE, "")       # the markers mean something inside
    if ON["script_split"]:
        # 'Kಲಕ್ಷ್ಮಿ', 'ಗೀತಾM.S': a word that changes script is two words.
        source = _SCRIPT_EDGE.sub(" ", source)
    latin = to_latin(source, mark=ON["cross_script"])
    text = _mark(latin.lower())
    # Tokenise into markers and words; any other punctuation is whitespace.
    text = text.replace("'", " ").replace("-", " ")
    pieces, kn_words = [], set()
    for m in re.finditer(r"\x01\w+(?::[\w/]+)?|m/s|[a-z]+", text):
        pieces.append(m.group(0))
        if m.start() > 0 and text[m.start() - 1] == KN_OPEN:
            kn_words.add(m.group(0))
    kn = frozenset(kn_words)

    segments: list[dict] = []
    current = None

    def new_segment():
        seg = {"name": [], "alias": [], "rel": [], "rel_kind": "", "rep": [], "mode": "name"}
        segments.append(seg)
        return seg

    def nxt_is_word(i):
        return i + 1 < len(pieces) and not pieces[i + 1].startswith("\x01") and len(pieces[i + 1]) > 2

    current = new_segment()
    for piece_i, piece in enumerate(pieces):
        if piece == SEP:
            current = new_segment()
        elif piece == AND:
            # "... rep by his GPA holder and brother Mr X": the and continues the representative clause.
            if current["mode"] not in ("rep", "rep_rel"):
                current = new_segment()
        elif piece.startswith(REL):
            kind = piece.split(":", 1)[1] if ":" in piece else ""
            if not current["name"] and len(segments) > 1 and segments[-2]["name"] and not segments[-2]["rel"]:
                # "G. Prakash, S/o Ranga Rao": the clause belongs to the previous owner.
                segments.pop()
                current = segments[-1]
            if current["mode"] in ("rep", "rep_rel"):
                current["mode"] = "rep_rel"     # a relative of the representative: not evidence
                continue
            current["mode"] = "rel"
            current["rel_kind"] = kind.replace("_", " ")
        elif piece == REP:
            current["mode"] = "rep"
        elif piece == ALIAS:
            current["mode"] = "alias"
            current["alias"].append([])
        else:
            mode = current["mode"]
            if mode == "rep_rel":
                continue
            if mode == "name":
                if ON["title_splits_owners"] and piece in _OWNER_TITLES and nxt_is_word(piece_i) \
                        and any(len(w) > 2 and w not in _HONORIFICS for w in current["name"]):
                    current = new_segment()     # "Mr VIKRAM S Mrs MEGHANA P D": Mrs starts the next owner
                current["name"].append(piece)
            elif mode == "alias":
                current["alias"][-1].append(piece)
            else:
                current[mode].append(piece)

    # "(India) Pvt Ltd" after a company name is part of it, not another owner.
    org_tail = set(RULES["lists"]["org_noise"]) | _ORG_WORDS
    merged = []
    for seg in segments:
        if merged and seg["name"] and all(w in org_tail for w in seg["name"]) and not seg["rel"] and not seg["rep"]:
            merged[-1]["name"].extend(seg["name"])
        else:
            merged.append(seg)
    segments = merged

    persons, orgs, reps = [], [], []
    placeholder = False
    for seg in segments:
        words = seg["name"]
        if not words and not seg["rep"]:
            continue
        if words:
            segment_text = " ".join(words)
            if words[0] == "m/s" and not any(w in _ORG_WORDS for w in words):
                tokens, gender = _clean_person([w for w in words[1:] if w not in _PLACEHOLDERS], kn)
                if any(not t.initial for t in tokens):
                    persons.append(Person(tokens, gender=gender, firm=True))
            elif _is_org(words, segment_text):
                org_words = _join_letters([w for w in words if w not in RULES["lists"]["org_noise"] or len(w) == 1])
                if org_words:
                    orgs.append(Organisation([canonical(w) for w in org_words], segment_text))
            else:
                meaningful = [w for w in words if w not in _PLACEHOLDERS and not (ON["role_words"] and w in _ROLE_WORDS)]
                if not meaningful:
                    placeholder = True
                else:
                    tokens, gender = _clean_person(meaningful, kn)
                    rel_tokens, _ = _clean_person(seg["rel"], kn) if seg["rel"] else ([], "")
                    rel_gender = _REL_GENDER.get(seg["rel_kind"], "")
                    aliases = [a for a in (_clean_person(x, kn)[0] for x in seg["alias"]) if a]
                    p = Person(tokens, aliases, rel_tokens, gender or rel_gender, relation=seg["rel_kind"],
                               sri=_leading_sri(meaningful),
                               kumari=_leading_kumari(meaningful) or any(_leading_kumari(x) for x in seg["alias"]))
                    if any(not t.initial for t in tokens) or p.aliases:
                        persons.append(p)
                    elif tokens and not persons and not seg["rep"]:
                        persons.append(p)
        if seg["rep"]:
            tokens, gender = _clean_person([w for w in seg["rep"] if w not in _PLACEHOLDERS and w not in _FILLER], kn)
            if any(not t.initial for t in tokens):
                reps.append(Person(tokens, gender=gender, role="representative"))
    rep_only = False
    if ON["owner_fallback"] and not persons and not orgs and not placeholder:
        # Nobody is left as owner ("PRESIDENT ... SANGHA", "ALIAS MEENA T JOSEPH", "GPA Holder X s/o Y"):
        # the words read as a representative or an alias are the only name there is, so they are the owner.
        # A representative read this way is compared only with another such string (score.match_parsed):
        # "GPA Holder X" names the holder, not the owner another record names.
        rep_only = not any(seg["name"] or seg["alias"] for seg in segments)
        for seg in segments:
            words = seg["name"] or [w for a in seg["alias"] for w in a] or \
                [w for w in seg["rep"] if w not in _PLACEHOLDERS and w not in _FILLER]
            if not words:
                continue
            if _is_org(words, " ".join(words)):
                org_words = _join_letters([w for w in words if w not in RULES["lists"]["org_noise"] or len(w) == 1])
                if org_words:
                    orgs.append(Organisation([canonical(w) for w in org_words], " ".join(words)))
            else:
                tokens, gender = _clean_person(words, kn)
                rel_tokens = _clean_person(seg["rel"], kn)[0] if seg["rel"] else []
                if any(not t.initial for t in tokens):
                    persons.append(Person(tokens, [], rel_tokens, gender or _REL_GENDER.get(seg["rel_kind"], ""),
                                          relation=seg["rel_kind"]))
    return ParsedName(raw, persons, orgs, reps, placeholder and not persons and not orgs, script, rep_only)
