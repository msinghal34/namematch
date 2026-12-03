"""Score how strongly two names denote the same person, the way a revenue officer reads them.

The score is evidence-weighted coverage: distinctive words that agree push it up, common
words (Kumar, Reddy) count for less, an initial that explains a spelled-out word counts as
weak agreement, and two different words in the same name, contradicting initials, or
opposite genders pull it down hard.
"""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .parse import Organisation, ParsedName, Person, Token, parse
from .phonetic import _ratio, canonical, levenshtein, raw_key, cross_gender_conflict, cross_similarity, gender_conflict, gender_key, gender_of, initial_of, key, similarity
from .rules import NAME_GENDER, NAME_WORDS, RULES, TOKEN_FREQ, TOKEN_PERSONS
from .switches import ON
from .translit import _kannada_run, to_latin

MATCH_FLOOR = 0.70          # token similarity below this is "not the same word"
NEAR_CAP = 0.64             # ... and the most such a pair can score: "needs a check", never accepted
INITIAL_CONFLICT = 0.6      # per pair of initials that disagree: the same given name with another father
TYPO_SIM = 0.8              # a word off by a letter or two when every other word is the same
CARRIED_CAP = 0.6           # her name in front of his (Rekha Mahesh Kulkarni / Mahesh Kulkarni): a relative
FIRM_CAP = 0.6              # a firm or company against a person of the same name: never accepted
# A part counts as common from 25 sightings per 153,218 persons: the sample the weights were tuned on.
_COMMON_RATE = 25 / 153_218


_COMMON = _COMMON_RATE * TOKEN_PERSONS if TOKEN_PERSONS else 25
_TOP = max(TOKEN_FREQ.values(), default=1)


def _table():
    """(counts, 'common' threshold, largest count) of the frequency table."""
    return TOKEN_FREQ, _COMMON, _TOP


# Confidence that the two strings name the same person. Measured on labelled records (README, "Bands"): high is
# about 99.6% the same person and safe to accept automatically; medium and low are for an officer; very low is
# mostly different people, for a senior officer on appeal. The library decides nothing below high.
BANDS = [(0.80, "high"), (0.65, "medium"), (0.35, "low"), (0.0, "very_low")]


def weight(token: str) -> float:
    """1.0 for a distinctive word, down to 0.35 for the commonest (kumar)."""
    freq, common, top = _table()
    n = freq.get(key(token), 0)
    if n <= common:
        return 1.0
    # Rounded to 9 decimals so that a last-bit difference between platforms' log (macOS, glibc, Java) can never
    # change a weight; every weight in the table is far from a 9-decimal rounding boundary (tests check it).
    return round(1.0 - 0.65 * math.log(n / common) / math.log(top / common), 9)


def _total(values) -> float:
    """Plain left-to-right sum. Python 3.12's sum() compensates rounding, so it differs in the last
    bits from Python 3.11 and from Java; this keeps scores identical everywhere."""
    t = 0.0
    for v in values:
        t += v
    return t


def band(score: float) -> str:
    return next(name for floor, name in BANDS if score >= floor)


@dataclass
class MatchResult:
    score: float
    band: str
    reasons: list[str] = field(default_factory=list)
    left: str = ""
    right: str = ""
    owners: str = "any"                                   # how several owners were combined (OWNER_MODES)
    partial: bool = False                                 # with several owners, some owner has no counterpart >= 0.80
    owners_a: list[dict] = field(default_factory=list)    # per owner in A: its best counterpart in B and the score
    owners_b: list[dict] = field(default_factory=list)    # per owner in B: its best counterpart in A and the score
    level: str = "standard"                               # the accept level asked for (ACCEPT_LEVELS)
    accepted: bool = False                                # score at or above that level's line

    def __repr__(self) -> str:
        return f"MatchResult({self.score:.2f} {self.band}: {self.left} ~ {self.right}; {'; '.join(self.reasons)})"


@dataclass
class _Unit:
    idx: frozenset
    text: str
    w: float
    kn: bool = False        # some word of it came from Kannada script


def _similar(x: str, x_kn: bool, y: str, y_kn: bool, recorded: str = "") -> float:
    """Word similarity; a Kannada-written word against an English-written one uses cross_similarity,
    unless `recorded`, the gender the Kannada side's record states (Smt, W/o, D/o, kom), contradicts
    the English name: then Kannada's readings may not override that evidence (ಶ್ರೀಮತಿ ಪ್ರವೀಣ is not Praveen)."""
    if ON["cross_script"] and x_kn != y_kn:
        k, latin = (x, y) if x_kn else (y, x)
        g = gender_of(latin)
        if recorded and g and g != recorded:
            return similarity(k, latin)
        return cross_similarity(k, latin)
    return similarity(x, y)


_FEMALE_WORDS = {"kumari", "devi", "bai", "begum", "rani", "ben", "kaur", "bee", "bibi", "amma"}


def _male_word(word: str) -> bool:
    """A man's name: by the gender table or a male ending, and the -gowda / -gouda compounds (Channegowda)."""
    return gender_of(word) == "m" or (len(word) > 6 and word.endswith(("gowda", "gouda")))


def _final_a(x: str, y: str) -> bool:
    """One English-written word is the other plus a final a (Vineet / Vineeta, Vasanth / Vasantha)."""
    return min(len(x), len(y)) >= 3 and (x == y + "a" or y == x + "a")


_OCR_PAIRS = [("rn", "m"), ("cl", "d"), ("ii", "u")]
_OCR_LETTERS = str.maketrans({"u": "v", "l": "i", "t": "i", "r": "n", "h": "b", "e": "c", "0": "o", "1": "i", "5": "s", "8": "b"})


def _ocr_key(word: str) -> str:
    """The word with letters that handwriting OCR confuses made the same (u v, l i t, r n, rn m, cl d, h b, e c)."""
    for a, b in _OCR_PAIRS:
        word = word.replace(a, b)
    return word.translate(_OCR_LETTERS)


def _gender_clash(x: Token, y: Token) -> bool:
    if ON["cross_script"] and x.kn != y.kn:
        return cross_gender_conflict(x.text, y.text) if x.kn else cross_gender_conflict(y.text, x.text)
    return gender_conflict(x.text, y.text)


REVIEW_WORD = 0.75          # a word taken as the other side's but too far from it to accept on: likely the same, check
_REVIEW_RATIO = 0.15        # costed distance of the sound keys over the longer key: at 0.15 or more, 79% of accepts were right


def _review_word(x: _Unit, y: _Unit, s: float) -> float:
    """The most a pair may score when two words the rules took as one are not close enough to accept a name on (0 for
    no limit). 0.75 when their sound keys differ by a costed 15% of their length or more (English only: a Kannada
    reading varies too much for that), or when both are real names (in 20 or more properties) a hard letter apart
    (Nagaraj / Nataraj, ನಾಗರಾಜ್ / Nataraj) or a final a and i apart (Shanta / Shanti), two names as often as one; on
    labelled accepts such words were 79% and 89% right, against 98% for nearer words. 0.60 for an i added to a man's
    name that ends in a consonant, making another real name (a gender ending, as Jayanth / Jayanthi); with the
    gender unknown such pairs were the same person in all 13 labelled accepts, so they are left alone. Not a
    misread the OCR rule found, and not words longer than the review net compares."""
    if not ON["review_words"] or s >= 0.95 or (s == 0.9 and _ocr_key(x.text) == _ocr_key(y.text)) \
            or max(len(x.text), len(y.text)) > _NET_MAX:
        return 0.0
    a, b = (x.text, y.text) if len(x.text) <= len(y.text) else (y.text, x.text)
    if len(a) >= 3 and b == a + "i" and a[-1] not in "aeiouy" and gender_of(a) == "m" and _real_name(b):
        return GENDER_ENDING            # a man's name and a real name made from it with an i (Jayanth / Jayanthi)
    kx, ky = raw_key(x.text), raw_key(y.text)
    by_key = _slip_cost(kx, ky)
    by_text = _slip_cost(x.text, y.text)
    if not x.kn and not y.kn and min(by_key / max(len(kx), len(ky), 1), by_text / max(len(x.text), len(y.text), 1)) >= _REVIEW_RATIO:
        return REVIEW_WORD
    sx, sy = _sound(x.text), _sound(y.text)         # Shantha and ಶಾಂತ both read santa
    if _real_name(x.text) and _real_name(y.text) and (min(by_key, by_text) >= 1 or (
            sx and sy and len(sx) == len(sy) and sx[:-1] == sy[:-1] and {sx[-1], sy[-1]} == {"a", "i"})):
        return REVIEW_WORD
    return 0.0


def _review_cap(s: float, reasons: list[str], info: dict) -> tuple[float, list[str]]:
    """Cap a score at the lowest limit _review_word set for its words, with the reason."""
    if not info.get("review_words"):
        return s, reasons
    cap, x, y = min(info["review_words"])
    if s <= cap:
        return s, reasons
    why = "may be a gender: needs a check" if cap < REVIEW_WORD else "may be another name: likely the same, check"
    return cap, reasons + [f"{x}~{y} {why}"]


def _real_name(word: str) -> bool:
    """A real name, as written or with a Kannada reading's long vowels made short (naagaraaj is nagaraj)."""
    return word in NAME_WORDS or _DOUBLED.sub(r"\1", word) in NAME_WORDS


def _units(tokens: list[Token]) -> list[_Unit]:
    """Each full word, plus runs of 2-3 adjacent full words joined (for 'Sura Narayana' ~ 'Suranarayana')."""
    out = []
    n = len(tokens)
    for i, t in enumerate(tokens):
        if t.initial:
            continue
        out.append(_Unit(frozenset([i]), t.text, weight(t.text), t.kn))
        for j in (i + 2, i + 3):
            run = tokens[i:j]
            if j <= n and all(not x.initial for x in run):
                out.append(_Unit(frozenset(range(i, j)), "".join(x.text for x in run), max(weight(x.text) for x in run),
                                 any(x.kn for x in run)))
    return out


def _score_tokens(a: list[Token], b: list[Token], rel_a: list[Token] = (), rel_b: list[Token] = (),
                  gender_a: str = "", gender_b: str = "", typos: bool = True) -> tuple[float, list[str], dict]:
    reasons: list[str] = []
    ua, ub = _units(a), _units(b)
    candidates = []
    given_a, given_b = _given_index(a), _given_index(b)
    # The record states the same gender for both (titles or relations, or a female word such as Kumari or Devi
    # on both sides): then a final a is only spelling ('SUDHIR KUMARI' / 'SUDHIRA KUMARI').
    same_gender = bool(ON["final_a_review"] and ((gender_a and gender_a == gender_b)
                       or (any(t.text in _FEMALE_WORDS for t in a) and any(t.text in _FEMALE_WORDS for t in b))))
    for x in ua:
        for y in ub:
            if len(x.idx) > 1 and len(y.idx) > 1:
                continue
            recorded = gender_a if x.kn else gender_b       # the gender the Kannada side's record states
            s = _similar(x.text, x.kn, y.text, y.kn, recorded)
            if ON["titled_final_a"] and s and x.idx == {given_a} and y.idx == {given_b} and not x.kn and not y.kn \
                    and _her_final_a(x.text, gender_a, y.text, gender_b):
                s = 0.0
            if ON["ocr_slip"] and MATCH_FLOOR <= s < 0.9 and len(x.idx) == 1 and len(y.idx) == 1 and not x.kn and not y.kn \
                    and _ocr_key(x.text) == _ocr_key(y.text) and not (x.text in NAME_WORDS and y.text in NAME_WORDS):
                s = 0.9             # a near spelling that is also a handwriting misread ('KVNDAPUR' / 'Kundapur')
            if same_gender and s < 0.95 and len(x.idx) == 1 and len(y.idx) == 1 and _final_a(x.text, y.text):
                s = 0.95
            if s >= MATCH_FLOOR:
                candidates.append((s, len(x.idx) + len(y.idx), x, y))
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)

    used_a, used_b = set(), set()
    matched_mass = matched_w = 0.0
    same_words = 0              # single words matched as the same spelling or a variant of it (0.95 or more)
    review_words = []           # words taken as one but too far apart to accept on (_review_word)
    for s, _, x, y in candidates:
        if x.idx & used_a or y.idx & used_b:
            continue
        used_a |= x.idx
        used_b |= y.idx
        w = (x.w + y.w) / 2
        matched_mass += s * w
        matched_w += w
        same_words += len(x.idx) == 1 and len(y.idx) == 1 and s >= 0.95
        if x.text != y.text:
            reasons.append(f"{x.text}~{y.text} {s:.2f}")
            cap = _review_word(x, y, s)
            if cap:
                review_words.append((cap, x.text, y.text))

    free_a = [i for i, t in enumerate(a) if not t.initial and i not in used_a]
    free_b = [i for i, t in enumerate(b) if not t.initial and i not in used_b]
    init_a = [i for i, t in enumerate(a) if t.initial and i not in used_a]
    init_b = [j for j, t in enumerate(b) if t.initial and j not in used_b]

    # Initials against initials of the same letter.
    agreed = 0
    for i in list(init_a):
        for j in init_b:
            # A Kannada ಎ initial is the English letter A, but is written E by sound ('e. venkata' / 'ಎ. ವೆಂಕಟ').
            if a[i].text == b[j].text or (a[i].kn != b[j].kn and {a[i].text, b[j].text} == {"a", "e"}):
                init_a.remove(i)
                init_b.remove(j)
                agreed += 1
                break

    first_a = next((i for i, t in enumerate(a) if not t.initial), None)
    first_b = next((j for j, t in enumerate(b) if not t.initial), None)

    # Initials that explain a spelled-out word on the other side ('K' ~ 'Krishnamurthy').
    explained_w = 0.0
    for inits, side, other_free in ((init_a, a, free_b), (init_b, b, free_a)):
        other = b if side is a else a
        for i in list(inits):
            for j in other_free:
                if side[i].text in initial_of(other[j].text):
                    inits.remove(i)
                    other_free.remove(j)
                    explained_w += weight(other[j].text)
                    reasons.append(f"{side[i].text.upper()}.={other[j].text}")
                    break

    # A word on one side that is the other side's recorded relative ('PRABHAKARA K NARASIMHA'
    # vs 'PRABHAKARA K S/O K NARASIMHA'): the father's name appended, not a different person.
    # Only when the person who carries the relative was matched by their own given name:
    # 'ANAND RAO' vs 'SAVITA RAO W/O ANAND RAO' is her husband (Savita unmatched), while
    # 'NAVEED AKHTAR RUKSANA BANU' vs 'RUKSANA BANU W/O NAVEED AKHTAR' is her, with him run in.
    if ON["relative_explains"]:
        for side, free, rel, carrier_named in ((a, free_a, rel_b, first_b in used_b), (b, free_b, rel_a, first_a in used_a)):
            if not carrier_named:
                continue
            rel_words = [t.text for t in rel if not t.initial]
            for i in list(free):
                if any(similarity(side[i].text, r) >= MATCH_FLOOR for r in rel_words):
                    free.remove(i)
                    explained_w += weight(side[i].text)
                    reasons.append(f"{side[i].text}=relative")

    init_conflicts = min(len(init_a), len(init_b))
    # An initial left over on one side while the other side still has an unexplained word:
    # 'Kavya Thimmappa K' vs 'K B Thimmappa' - B. should have been Kavya and is not.
    word_conflicts = 0
    if ON["word_conflict"] and not init_conflicts:
        word_conflicts = min(len(init_a), len(free_b)) + min(len(init_b), len(free_a))
    missing_inits = max(len(init_a), len(init_b)) - init_conflicts - word_conflicts
    if missing_inits:
        reasons.append("initials on one side only: " + " ".join([a[i].text.upper() for i in init_a]
                                                                  + [b[j].text.upper() for j in init_b]))


    if ON["typo_word"] and typos and len(free_a) == 1 and len(free_b) == 1 and same_words >= 1:
        # One word left on each side after the given name, everything else the same: a typing slip when the
        # two spellings are not both real names (name_words.tsv: in 20 or more eAasthi properties), they
        # start and end with the same letter, and they differ only in vowels or by a letter or two:
        # Kulkarmi / Kulkarni, Bhanderkar / Bhandarkar. Two real names are two names (Sudesh / Suresh, Karan /
        # Kiran, Hassan / Hussain, Mehra / Mehta); spellings of one name are listed as variants in rules.toml
        # (Verma / Varma). Never the given name, nor a relative's name (_relatives).
        x, y = a[free_a[0]], b[free_b[0]]
        both_real = x.text in NAME_WORDS and y.text in NAME_WORDS
        # 'Nithin Kumar' vs 'Smt Nithin Kuvar': a man's word against a record that says woman is no slip.
        against_record = any(g and gender_of(w.text) and gender_of(w.text) != g
                             for w, g in ((x, gender_b), (y, gender_a)))
        given = free_a[0] == _given_index(a) or free_b[0] == _given_index(b)
        if not given and not both_real and not against_record and not x.kn and not y.kn and min(len(x.text), len(y.text)) >= 4 \
                and x.text[0] == y.text[0] and x.text[-1] == y.text[-1] and not _gender_clash(x, y) \
                and _ratio(x.text, y.text) >= 0.8:
            w = (weight(x.text) + weight(y.text)) / 2
            matched_mass += TYPO_SIM * w
            matched_w += w
            free_a, free_b = [], []
            reasons.append(f"{x.text}~{y.text} a typing slip")
    if ON["ocr_slip"] and typos and len(free_a) == 1 and len(free_b) == 1 and (same_words >= 1 or agreed >= 1):
        # A letter misread from handwriting, in any word, the given name too ('SHANLARAM' / 'Shantaram', 'GIRISB' / 'Girish',
        # 'KVNDAPUR' / 'Kundapur'): the words differ only by letters an OCR engine confuses (u v,
        # l i t, r n, rn m, cl d, h b, e c) and the misread one is no real name. Two real names stay apart
        # (Anita / Anila, Prema / Prerna).
        x, y = a[free_a[0]], b[free_b[0]]
        if not x.kn and not y.kn and x.text != y.text and min(len(x.text), len(y.text)) >= 4 \
                and _ocr_key(x.text) == _ocr_key(y.text) and not (x.text in NAME_WORDS and y.text in NAME_WORDS) \
                and not _gender_clash(x, y):
            w = (weight(x.text) + weight(y.text)) / 2
            matched_mass += TYPO_SIM * w
            matched_w += w
            free_a, free_b = [], []
            reasons.append(f"{x.text}~{y.text} misread letters")
    gender_clash = any(_gender_clash(a[i], b[j]) for i in free_a for j in free_b
                       if not (same_gender and _final_a(a[i].text, b[j].text)))
    mass_a = _total(weight(a[i].text) for i in free_a)
    mass_b = _total(weight(b[j].text) for j in free_b)
    conflict = min(mass_a, mass_b) if free_a and free_b else 0.0
    extra = max(mass_a, mass_b) - conflict

    info = dict(word_conflicts=word_conflicts, conflict=conflict, extra=extra, gender_clash=gender_clash,
                init_conflicts=init_conflicts, missing_inits=missing_inits, agreed=agreed, explained=explained_w,
                review_words=review_words)
    if matched_w == 0:
        if gender_clash:
            reasons.append("gender conflict")
        return 0.0, reasons, info

    # An extra word on one side (surname, father's name) costs less than a word that disagrees.
    denominator = matched_w + conflict + extra * 0.4 + explained_w * 0.08 + missing_inits * 0.08
    score = matched_mass / denominator
    if conflict:
        score *= 0.55
        names = [a[i].text for i in free_a] + ["/"] + [b[j].text for j in free_b]
        reasons.append("differs: " + " ".join(names))
    elif extra:
        reasons.append("extra: " + " ".join([a[i].text for i in free_a] + [b[j].text for j in free_b]))
    if init_conflicts:
        score *= INITIAL_CONFLICT ** init_conflicts
        reasons.append(f"initials differ ({init_conflicts})")
    if word_conflicts:
        # Milder when the given names (leading words) agree: 'Raghunandan B K' vs 'Raghunandan Venugopal Sharma'.
        given_agree = first_a in used_a and first_b in used_b
        score *= (0.85 if given_agree else 0.5) ** word_conflicts
        reasons.append(f"initial does not fit a word ({word_conflicts})")
    if gender_clash:
        score = min(score, 0.2)
        reasons.append("gender conflict")
    if ON["carried_name"] and score > CARRIED_CAP:
        # 'REKHA MAHESH KULKARNI' vs 'Mahesh Kulkarni', 'PRIYA ARVIND' vs 'ARVIND P': a woman's own name,
        # unmatched or only an initial's, in front of a man's name that matches the other side's given
        # name. She carries her husband's or father's name; she is not him. Not when her name and the next
        # word are together a man's name the records list: 'LAKSHMI NARAYANA' vs 'L NARAYANA' is one man
        # (the records only, not an ending: Vandana + Nandkumar ends in -kumar but is no name).
        for side, used, first, o_used, o_first in ((a, used_a, first_a, used_b, first_b), (b, used_b, first_b, used_a, first_a)):
            if first is None or first in used or o_first is None or o_first not in o_used:
                continue
            nxt = next((i for i in range(first + 1, len(side)) if not side[i].initial), None)
            if nxt is not None and NAME_GENDER.get(gender_key(side[first].text + side[nxt].text)) == "m":
                continue
            if gender_of(side[first].text) == "f" and gender_of((b if side is a else a)[o_first].text) != "f" \
                    and any(_male_word(side[i].text) for i in used if not side[i].initial):
                score = CARRIED_CAP
                reasons.append(f"{side[first].text} carries a man's name: a relative")
                break
    return score, reasons, info


_PARENT = {"s/o", "d/o", "bin", "binti", "bint", "son of", "daughter of"}
_SPOUSE = {"w/o", "h/o", "kom", "kon", "wife of", "husband of"}


def _kind(relation: str) -> str:
    return "parent" if relation in _PARENT else "spouse" if relation in _SPOUSE else ""


# Words before the given name in Muslim names: in 'MOHAMMED NAWAZ' the given name is the second word.
_NAME_PREFIXES = {"mohammed", "syed", "sheikh", "abdul"}


def _given_index(tokens: list[Token]):
    """Index of the given name: the first full word, past Mohammed / Md / Syed / Shaik / Abdul."""
    full = [i for i, t in enumerate(tokens) if not t.initial]
    rest = [i for i in full if canonical(tokens[i].text) not in _NAME_PREFIXES]
    return (rest or full or [None])[0]


def _her_final_a(x: str, gx: str, y: str, gy: str) -> bool:
    """'Mrs T R SAMEERA' vs 'T R SAMEER': her given name is his plus a final a, his ends in a consonant (Sameer,
    Sameer; not Sathy, Sudhamayi, where the a is only a spelling), and the record says the side with the a
    is a woman (Smt, Mrs, W/o, D/o) while the other side is not. Called for the given names only: a final a
    on her husband's name (SMT LEELA RAGHUNATHA) is a spelling."""
    if x == y + "a":
        return gx == "f" and gy != "f" and y[-1] not in "aeiouy"
    if y == x + "a":
        return gy == "f" and gx != "f" and x[-1] not in "aeiouy"
    return False


def _relatives(p: Person, q: Person, score: float, reasons: list[str]) -> tuple[float, list[str]]:
    """Use the recorded relatives as evidence against, not only for, a match."""
    if not ON["relative_conflict"] or score == 0:
        return score, reasons
    kp, kq = _kind(p.relation), _kind(q.relation)
    if p.relative and q.relative and kp and kq:
        r, _, _ = _score_tokens(p.relative, q.relative, typos=False)   # a relative's name must agree
        same_initials = not any(not t.initial for t in p.relative + q.relative) \
            and [t.text for t in p.relative] == [t.text for t in q.relative]
        if kp == kq and r < 0.35 and not same_initials:
            # 'Ramesh S/o Krishna' vs 'Ramesh S/o Gopal': namesakes with different fathers.
            return score * 0.5, reasons + ["relatives differ"]
        if kp != kq and r >= 0.8:
            # 'Lakshmi W/o Ramesh' vs 'Lakshmi D/o Ramesh': his wife and his daughter.
            return score * 0.5, reasons + ["same relative, different relation"]
    # An initial usually stands for the father: 'RAMESH B' vs 'RAMESH S/O KRISHNA'.
    for x, y in ((p, q), (q, p)):
        if _kind(y.relation) != "parent" or not y.relative or x.relative:
            continue
        father = [t.text for t in y.relative if not t.initial]
        own = set(x.initials) - set(y.initials)
        if ON["father_initial_fit"] and father and own and not any(i in initial_of(father[0]) for i in own):
            # 'S Ganapati' vs 'GANAPATI SHENOY S/O RAMAPPA SHENOY': S. is Shenoy, a word y has, not the father.
            # Not by the given name itself: in 'R RAMESH' vs 'RAMESH S/O GOPAL' the R is not Ramesh.
            words = [t.text for t in y.tokens if not t.initial][1:]
            own = {i for i in own if not any(i in initial_of(w) for w in words)}
        if father and own and not any(i in initial_of(father[0]) for i in own):
            return score * 0.75, reasons + [f"initials {' '.join(sorted(own)).upper()} do not fit father {father[0]}"]
    return score, reasons


def _variants(p: Person) -> list[list[Token]]:
    return [p.tokens] + p.aliases


def person_score(p: Person, q: Person) -> tuple[float, list[str]]:
    score, reasons = _person_score(p, q)
    score, reasons = _name_floors(p, q, score, reasons)
    return _record_checks(p, q, score, reasons)


def _record_checks(p: Person, q: Person, score: float, reasons: list[str]) -> tuple[float, list[str]]:
    """What the record says beyond the name, applied after every rule and floor so that none can override it:
    a different father or husband, a firm against a person, and opposite recorded genders."""
    score, reasons = _relatives(p, q, score, reasons)
    if ON["firm_cap"] and p.firm != q.firm and score > FIRM_CAP:
        score, reasons = FIRM_CAP, reasons + ["M/s firm named after a person"]
    if _opposite(p, q) and score > 0.35:
        score = 0.35
        reasons = reasons + ["opposite honorific/relation gender"]
    if score > GENDER_ENDING and (_kumar_against_kumari(p, q) or _kumar_against_kumari(q, p)):
        score, reasons = GENDER_ENDING, reasons + ["kumar / kumari: a gender, needs a check"]
    return score, reasons


_KUMAR_FORMS = {"kumar", "kumara"}


def _kumar_against_kumari(p: Person, q: Person) -> bool:
    """p's record calls her Kumari (read as a title, Miss), and Kumar is one of q's own words but not hers: a man
    named Kumar against a girl ('Kumar Swamy' / 'Kumari Swamy', ಕುಮಾರ ಸ್ವಾಮಿ / ಕುಮಾರಿ ಸ್ವಾಮಿ). Only the
    person's own name, never a relative's or another owner's Kumar."""
    def kumar(tokens):
        return any(_sound(t.text) in _KUMAR_FORMS for t in tokens if not t.initial)
    # His side through his aliases ('Ravi alias Kumar Swamy'); hers by the name itself, not an alias of hers that
    # happens to hold a Kumar ('Kumari Swamy alias Ravi Kumar').
    return p.kumari and any(kumar(v) for v in _variants(q)) and not kumar(p.tokens)


def _opposite(p: Person, q: Person) -> bool:
    return bool(p.gender and q.gender and p.gender != q.gender)


REVIEW_FLOOR = 0.35         # below this a pair is called different: the floors below lift only such pairs
SPACED = 0.95               # the same letters written with different spaces ('GUR PREETSINGH VIRK' / 'Gurpreet Singh Virk')
NEAR_SLIP = 0.7             # the same name with a cheap slip (cost below 1): likely the same, an officer checks
LOW_SLIP = 0.55             # a slip or two (cost below 1.5), or two real names that look alike: an officer decides
TWO_LETTERS = 0.5           # two letters apart in a name of 7 or more: an officer checks, lower in the queue
FINAL_A_SCORE = 0.7         # two names that differ only by a final a: likely the same, an officer checks
GENDER_ENDING = 0.6         # a final a or i that the name tables say makes a man's name a woman's (Praveen / Praveena,
                            # Kumar / Kumari), the record saying nothing: two in three such pairs are the same person
GENDER_PAIR = 0.5           # other gender pairs (Mallappa / Mallamma, Sahadeva / Sahadevi): an officer checks
SOUND_CLOSE = 0.55          # the whole names, read by sound, differ by under 15% of their length
SOUND_NEAR = 0.45           # ... under 20%, or every word of the shorter name (2 or more) is found on the other side
SOUND_FAR = 0.38            # ... under 25%: about 38% of such pairs are the same person, as many are different


def _letter_forms(p: Person) -> tuple[str, str]:
    """The whole name as one string of letters: words then initials (sorted), and every token in written order.
    Spaces and dots do not count, so 'S PALLAVI', 'SIPALLAVI' and 'Pallavi S' can be compared."""
    words = "".join(canonical(t.text) for t in p.tokens if not t.initial)
    return words + "".join(sorted(p.initials)), "".join(canonical(t.text) for t in p.tokens)


def _spaced_same(p: Person, q: Person) -> bool:
    """The same letters, initials included, written with different spaces ('GUR PREETSINGH VIRK' / 'Gurpreet Singh Virk',
    'D EVARAJ' / 'DEVARAJ'), or with a Sri dropped as a title that is part of the name ('SRIKUMAR S' /
    'Sri Kumar S'). The spacing must really differ: two names split the same way are words to compare, not
    spacing ('Ramesh' / 'Ramesha' is a final a, whatever the variant table says)."""
    if any(t.kn for t in p.tokens) != any(t.kn for t in q.tokens):
        return False                    # one side Kannada, the other English: its letters cannot be compared exactly
    if [t.text for t in p.tokens] == [t.text for t in q.tokens] \
            or max(len(_letter_forms(p)[0]), len(_letter_forms(q)[0])) < 5:
        return False
    (a1, a2), (b1, b2) = _letter_forms(p), _letter_forms(q)
    sri_used = False

    def same(x, y):         # equal, or equal with a Sri dropped as a title put back (in any of its spellings)
        nonlocal sri_used
        if x == y:
            return True
        if any((p.sri and sri + x == y) or (q.sri and x == sri + y) for sri in ("sri", "shri", "shree", "sree")):
            sri_used = True
            return True
        return False

    in_order, as_set = same(a2, b2), same(a1, b1)
    if not (in_order or as_set):
        return False
    if not sri_used and [canonical(t.text) for t in p.tokens] == [canonical(t.text) for t in q.tokens]:
        return False                    # the same words: a spelling to compare, not a spacing difference
    if _initial_joins_a_name(p, q) or _initial_joins_a_name(q, p):
        return False                    # 'K Amala' / 'Kamala', 'S Uma' / 'Suma': two names, an officer checks
    # Initials absorbed into a word on the other side ('NIKHIL JAI N' / 'Nikhil Jain', 'B T KRISHNA' / 'Krishnabt')
    # are spacing, but a vowel initial absorbed at the end of a name makes a gender ending: 'VINAY A' is not
    # 'Vinaya', 'AKHIL A' not 'Akhila', 'A ARUN' not 'Aruna'. A vowel between two words is spacing ('UMM-E-HANI').
    absorbed = Counter(p.initials)
    absorbed.subtract(q.initials)
    vowels = {i for i, n in absorbed.items() if n and i in "aeiou"}
    if not vowels:
        return True
    def between_words(person):
        t = person.tokens
        return all(0 < k < len(t) - 1 and not t[k - 1].initial and not t[k + 1].initial
                   for k, x in enumerate(t) if x.initial and x.text in vowels)
    return in_order and between_words(p) and between_words(q)


def _initial_joins_a_name(p: Person, q: Person) -> bool:
    """An initial of p written in front of p's next word makes one of q's words, and that word of p is a real
    name of its own, as is the joined word: 'K Amala' / 'Kamala', 'B Indu' / 'Bindu'. Not an initial after a word ('NIKHIL JAI N' /
    'Nikhil Jain'), and not a word that is no name (Sri Kumar / Srikumar is the Sri rule)."""
    words = {t.text for t in q.tokens if not t.initial}
    t = p.tokens
    return any(t[k].initial and not t[k + 1].initial and t[k + 1].text in NAME_WORDS and t[k].text + t[k + 1].text in words
               and t[k].text + t[k + 1].text in NAME_WORDS for k in range(len(t) - 1))


def _ending_kind(x: str, y: str) -> str:
    """How two words that look alike differ in gender: "final" for a final a or i added, dropped or swapped
    where the name tables give the two forms opposite genders or the i form is a woman's (Praveen / Praveena,
    Kumar / Kumari, Sahadeva / Sahadevi); "plain" for a final a the tables do not call a gender (Ramesh /
    Ramesha); "pair" for any other gender pair (Mallappa / Mallamma); "" for none."""
    s, l = sorted((x, y), key=len)
    if len(s) >= 3 and (l == s + "a" or l == s + "i" or (len(s) == len(l) and s[:-1] == l[:-1] and {s[-1], l[-1]} == {"a", "i"})):
        gx, gy = gender_of(x), gender_of(y)
        if (gx and gy and gx != gy) or gender_conflict(x, y):
            return "final"
        return "plain" if l == s + "a" else "final"
    if gender_conflict(x, y):
        return "pair"
    gx, gy = gender_of(x), gender_of(y)
    return "pair" if gx and gy and gx != gy else ""


def _floor_sound(word: str) -> str:
    """A word by sound for the floor: the phonetic key (which knows Kannada's readings), then _sound."""
    return _sound(raw_key(word))


def _consonants(s: str) -> str:
    return _DOUBLED.sub(r"\1", "".join(c for c in s if c not in "aeiou"))


def _name_floors(p: Person, q: Person, score: float, reasons: list[str]) -> tuple[float, list[str]]:
    """One floor for names that are nearly the same, in any script: the words that differ, read by sound (Kannada in
    Latin, ph as f, sh as s, doubled letters as one), costed by kind of difference (_slip_cost), an initial that
    differs costing 1. A slip costing under 1 is likely the same (0.70); under 1.5, or under 15% of the words'
    length, 0.55; under 20% 0.45 and under 25% 0.38, as measured on labelled records. Two real names that look
    alike a letter apart (Rajesh / Ramesh) get at most 0.55, and further apart (Ganesh / Girish) 0.38; a gender
    ending is a gender, never a slip (0.70 plain final a, 0.60 a final a or i the tables call a gender, 0.50
    another gender pair). The record's evidence comes first: opposite recorded genders mean no floor, and the
    relatives and the firm cap are applied after (_record_checks)."""
    if _opposite(p, q):
        return score, reasons
    ra, rb = [t.text for t in p.tokens if not t.initial], [t.text for t in q.tokens if not t.initial]
    if not ra or not rb or [t.text for t in p.tokens] == [t.text for t in q.tokens] \
            or max(len("".join(ra)), len("".join(rb))) > _NET_MAX:
        return score, reasons
    differing = [(x, y) for x, y in zip(ra, rb) if x != y] if len(ra) == len(rb) else []

    def kind(x, y):
        k = _ending_kind(x, y)          # a final a on the side the record calls a woman is hers (Smt Ramesha)
        return "final" if k == "plain" and (_her_final_a(x, p.gender, y, q.gender) or _her_final_a(y, q.gender, x, p.gender)) else k
    # Gender endings between the words that differ only: a man's given name against a woman's surname is no pair.
    da, db = _differing(ra, rb, lambda w: w)
    kinds = {kind(x, y) for x in da for y in db} - {""}
    if any("gender" in r for r in reasons) and not kinds:
        kinds = {"pair"}
    cross = any(t.kn for t in p.tokens) != any(t.kn for t in q.tokens)
    real = _two_real_names(ra, rb)
    wa_d, wb_d = _differing(ra, rb, _plain)         # the differing words as written, for reasons
    real_far = _two_names_apart(ra, rb, cross)
    floor, why = 0.0, ""
    if not kinds and real_far:
        sa, sb = _differing(ra, rb, _floor_sound)
        if len(sa) == len(sb) == 1 and min(len(sa[0]), len(sb[0])) >= 4 and _slip_cost(sa[0], sb[0]) <= 1.5:
            # Two real names a slip or two apart (Ganesh / Girish): two names as often as one, so the bottom of review.
            floor, why = SOUND_FAR, f"{wa_d[0]}?{wb_d[0]} two real names a slip apart: needs a check"
    elif not kinds:
        sa, sb = _differing(ra, rb, _floor_sound)
        pen = 0 if sorted(p.initials) == sorted(q.initials) or not p.initials or not q.initials else 1.0
        if not sa and not sb:
            c, n = pen, 9
        elif sa and sb:
            fa, fb = "".join(sa), "".join(sb)
            n = min(len(fa), len(fb))
            c = min(_slip_cost(fa, fb), _slip_cost("".join(sorted(sa)), "".join(sorted(sb)))) + pen
            r = c / max(len(fa), len(fb))
        else:
            c, n = 9, 0
        if n >= 4 and c < 1:
            floor, why = (LOW_SLIP, "two real names that look alike: needs a check") if real else \
                (NEAR_SLIP, "the same name with a slip: likely the same, check")
        elif n >= 4 and (c <= 1.5 or (sa and sb and r < 0.15)):
            floor, why = LOW_SLIP, "a slip or two apart: needs a check"
        elif n >= 4 and sa and sb and not real and r < 0.20:
            floor, why = SOUND_NEAR, "the names sound alike in most letters: needs a check"
        elif n >= 4 and sa and sb and not real and r < 0.25:
            floor, why = SOUND_FAR, "the names sound somewhat alike: needs a check"
        # The rest agrees: a word both sides share, not a prefix such as Syed or Mohammed, or the same initials.
        shared = {_plain(w) for w in ra} & {_plain(w) for w in rb}
        rest_agrees = any(w not in _NAME_PREFIXES for w in shared) or (p.initials and sorted(p.initials) == sorted(q.initials))
        named = (wa_d[0], wb_d[0]) if len(wa_d) == len(wb_d) == 1 else (sa[0] if sa else "", sb[0] if sb else "")
        if len(sa) == 1 and len(sb) == 1 and rest_agrees and min(len(sa[0]), len(sb[0])) >= 3 and floor < LOW_SLIP \
                and levenshtein(sa[0], sb[0]) <= 2 and _ratio(sa[0], sb[0]) >= 0.6:
            # One word a letter or two off, the rest agreeing ('TEJAS QADHAV' / 'TEJAS JADHAV'): about half the same.
            floor, why = LOW_SLIP, f"{named[0]}?{named[1]} a letter or two apart: needs a check"
        if sa and sb and len(sa) != len(sb) and floor < LOW_SLIP:
            # A slipped word beside a word only one side has ('SUMIKH G' / 'Sumukh Gowda').
            small, big = (sa, sb) if len(sa) < len(sb) else (sb, sa)
            if len(small) == 1 and len(small[0]) >= 4 and min(_slip_cost(small[0], y) for y in big) < 1:
                floor, why = LOW_SLIP, "a slip, and a word only one side has: needs a check"
        if sa and sb and floor < SOUND_FAR and min(len("".join(sa)), len("".join(sb))) >= 4 \
                and _consonants("".join(sa)) == _consonants("".join(sb)):
            # The same consonants with other vowels (Praveen / Parvin): a slip or another name, about a third the same.
            floor, why = SOUND_FAR, "the same consonants, other vowels: needs a check"
    elif kinds and score < REVIEW_FLOOR:
        one_word = len(differing) == 1 and sorted(p.initials) == sorted(q.initials)
        if ON["final_a_review"] and one_word and kind(*differing[0]) in ("plain", "final"):
            if kind(*differing[0]) == "plain":
                floor, why = FINAL_A_SCORE, "only a final a apart: likely the same, check"
            else:
                floor, why = GENDER_ENDING, "a final a or i that may be a gender: needs a check"
        else:
            la, lb = _plain("".join(ra)), _plain("".join(rb))
            if min(len(la), len(lb)) >= 4 and levenshtein(la, lb) <= 2 and sorted(p.initials) == sorted(q.initials):
                floor, why = GENDER_PAIR, "a gender pair, or a slip: needs a check"
    if real and not kinds and floor > LOW_SLIP:
        floor, why = LOW_SLIP, "two real names that look alike: needs a check"
    if floor > score:
        return floor, reasons + [why]
    return score, reasons


_V = set("aeiou")
_CHEAP = {frozenset(x) for x in (("w", "v"), ("z", "j"), ("c", "k"), ("q", "k"), ("f", "p"), ("y", "i"), ("s", "z"))}
_LOOKALIKE = {frozenset(x) for x in (("u", "v"), ("l", "i"), ("l", "t"), ("i", "t"), ("r", "n"), ("h", "b"), ("e", "c"), ("n", "u"))}
_OCR_RUNS = (("rn", "m"), ("cl", "d"))   # two letters an OCR engine reads as one


def _slip_cost(a: str, b: str) -> float:
    """Edit distance where a difference costs by its kind: a vowel for a vowel 0.25, w/v, z/j, c/k, q/k, f/p, y/i, s/z 0.3, a
    letter OCR confuses (u/v, l/i/t, r/n, n/u, h/b, e/c) 0.5, rn read as m or cl as d 0.5, any other letter 1; an h
    or a doubled letter written or not 0.25, a vowel or a y (Jyothi / Jothi) 0.5, another letter 1; two letters swapped 0.5. Rounded
    to two decimals, so that comparisons with 1, 1.5 and 2 do not depend on how the sum was formed."""
    def ind(s, i):
        ch = s[i]
        return 0.25 if ch == "h" or (i and s[i - 1] == ch) else 0.5 if ch in _V or ch == "y" else 1.0

    def sub(x, y):
        if x == y:
            return 0.0
        if x in _V and y in _V:
            return 0.25
        pair = frozenset((x, y))
        return 0.3 if pair in _CHEAP else 0.5 if pair in _LOOKALIKE else 1.0

    n, m = len(a), len(b)
    d = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        d[i][0] = d[i - 1][0] + ind(a, i - 1)
    for j in range(1, m + 1):
        d[0][j] = d[0][j - 1] + ind(b, j - 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            best = min(d[i - 1][j] + ind(a, i - 1), d[i][j - 1] + ind(b, j - 1), d[i - 1][j - 1] + sub(a[i - 1], b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, d[i - 2][j - 2] + 0.5)
            for two, one in _OCR_RUNS:
                if i > 1 and a[i - 2:i] == two and b[j - 1] == one:
                    best = min(best, d[i - 2][j - 1] + 0.5)
                if j > 1 and b[j - 2:j] == two and a[i - 1] == one:
                    best = min(best, d[i - 1][j - 2] + 0.5)
            d[i][j] = best
    return round(d[n][m], 2)


def _person_score(p: Person, q: Person) -> tuple[float, list[str]]:
    """The names compared word by word, before the record's own checks (_record_checks)."""
    best = None
    for ta in _variants(p):
        for tb in _variants(q):
            s, reasons, info = _score_tokens(ta, tb, p.relative, q.relative, p.gender, q.gender)
            s, reasons = _review_cap(s, reasons, info)
            if best is None or s > best[0]:
                best = (s, reasons)
    score, reasons = best
    if ON["spaced_same"] and score < SPACED and not any("gender" in r for r in reasons) \
            and not _opposite(p, q) and _spaced_same(p, q):
        score, reasons = SPACED, reasons + ["same letters, spaced differently"]
    return score, reasons


def org_score(o: Organisation, r: Organisation) -> tuple[float, list[str]]:
    a = [Token(t, False) for t in o.tokens]
    b = [Token(t, False) for t in r.tokens]
    s, reasons, info = _score_tokens(a, b)
    return _review_cap(s, reasons, info)


def _entities(p: ParsedName):
    return [("person", x) for x in p.persons] + [("org", x) for x in p.orgs]


OWNER_MODES = {
    "any": "best pair: any owner in A matching any owner in B is enough",
    "all_a": "every owner in A must match some owner in B (the weakest one decides)",
    "all": "every owner on both sides must pair one-to-one with an owner on the other side",
}
ACCEPT = BANDS[0][0]


def _pair_score(ka, ea, kb, eb) -> tuple[float, list[str]]:
    if ka != kb:
        if ON["org_person"]:
            # A company name misspelled on one side is read as a person ('THE SUNLINE TREST' vs 'THE SUNLINE
            # TRUST'): the same words, every one accounted for, are the same company.
            org, person = (ea, eb) if ka == "org" else (eb, ea)
            noise = set(RULES["lists"]["org_noise"])
            pw = [Token(t.text, False) for t in person.tokens if t.text not in noise]
            s, reasons, info = _score_tokens([Token(t, False) for t in org.tokens], pw)
            types = set(RULES["lists"]["org_words"])
            misspelt_type = any("~" in r and r.split("~")[0] in types and r.split("~")[1].split()[0] not in NAME_WORDS
                                for r in reasons)
            if s >= ACCEPT and not info["extra"] and not info["conflict"] and misspelt_type:
                return _review_cap(s, reasons + ["company name misspelt on one side"], info)
            if ON["company_name_review"] and s > 0 and not info["conflict"] and pw:
                # 'SUNLINE' / 'M/s SUNLINE AGENCIES Pvt Ltd': the company's own name written without its type
                # words, or a person named like the company: not proof, so an officer checks.
                return FIRM_CAP, reasons + ["company and a name that matches it: needs a check"]
        return 0.0, ["person vs organisation"]
    if ka == "person":
        return person_score(ea, eb)
    return org_score(ea, eb)


def _owner_rows(ents_x, ents_y, scores, transpose=False) -> list[dict]:
    rows = []
    for i, (_, ex) in enumerate(ents_x):
        best_j, best = None, 0.0
        for j in range(len(ents_y)):
            s = scores[j][i] if transpose else scores[i][j]
            if best_j is None or s > best:
                best_j, best = j, s
        rows.append({"owner": repr(ex), "best_match": repr(ents_y[best_j][1]) if best_j is not None else None,
                     "score": round(min(best, 1.0), 3)})
    return rows


def match_parsed(pa: ParsedName, pb: ParsedName, owners: str = "any") -> MatchResult:
    result = _match_owners(pa, pb, owners)
    joined = _joined_owners(pa, pb)
    if joined is not None and joined[0] > result.score:
        s, reasons, left, right = joined
        result = MatchResult(s, band(s), reasons, left, right, owners, False, result.owners_a, result.owners_b)
    return _review_net(pa, pb, result, owners)


def _review_net(pa: ParsedName, pb: ParsedName, result: MatchResult, owners: str) -> MatchResult:
    """A net under every rule: two records whose names look or sound nearly alike are never very low, however
    the parser read them ('AN BHUVANESH' / 'Anbhuvanesh', where AN was read as 'and'; 'A LAWRENCE' / 'ಎ ಲಾರೆನ್ಸ್').
    It compares one owner with one owner, by the owners' own words only (not a father, husband or
    representative), and each test's score is about how often such pairs were the same person on labelled
    records:
      - the letters a slip apart (0.64), or two apart in 7 or more (0.50);
      - the words that differ, read by sound (Kannada in Latin, ph as f, sh as s, doubled letters as one),
        apart by under 15% of their length (0.55), 20% (0.45) or 25% (0.38);
      - the letters apart by under a quarter of their length (0.45);
      - every word of the shorter name, two or more, matched one to one on the other side (0.45).
    The whole strings' letters are also compared, for a parser misreading, when neither side names a relative
    or a representative. Never to accept, a company against a person at most 0.6, and never past the record's
    own evidence: placeholders, no name, initials alone, opposite recorded genders, a firm against a person,
    a different father or husband, and a gender pair the rules found all stay where they are. With owners="all"
    or "all_a" it applies only to one owner against one."""
    if not ON["raw_letters_review"] or result.score >= NEAR_CAP or pa.placeholder or pb.placeholder:
        return result
    if pa.empty or pb.empty or pa.rep_only != pb.rep_only:
        # No name read on a side ('D O GIRISHKUMAR' read as D/o): only the very same letters are reviewed.
        ga, gb = {p.gender for p in pa.persons if p.gender}, {p.gender for p in pb.persons if p.gender}
        if ga == gb and _named(pa.raw) and len(_plain(pa.raw)) >= 6 and _plain(pa.raw) == _plain(pb.raw):
            return _lifted(result, NEAR_CAP, "the same letters as written: needs a check")
        return result
    ents_a, ents_b = _entities(pa), _entities(pb)
    if owners != "any" and len(ents_a) + len(ents_b) > 2:
        return result
    if any("gender" in r or r.startswith(_SAFETY) for r in result.reasons):
        return result
    s, why, all_clear = 0.0, "", True
    for ka, ea in ents_a:
        for kb, eb in ents_b:
            if not _net_pair_allowed(ka, ea, kb, eb):
                all_clear = False
                continue
            s2, why2 = _net_pair(_entity_words(ka, ea), _entity_words(kb, eb), _entity_letters(ka, ea), _entity_letters(kb, eb),
                                 pa.script != pb.script)
            if ka != kb or (ka == "person" and ON["firm_cap"] and ea.firm != eb.firm):
                s2 = min(s2, FIRM_CAP)          # a company or firm against a person: never above the firm cap
            if s2 > s:
                s, why = s2, why2
    if all_clear and s < NEAR_CAP and not any(p.relative for p in pa.persons + pb.persons) \
            and not pa.representatives and not pb.representatives:
        words_a = [w for k, e in ents_a for w in _entity_words(k, e)]
        words_b = [w for k, e in ents_b for w in _entity_words(k, e)]
        d, n = _letters_apart(_raw_letter_forms(pa), _raw_letter_forms(pb)) \
            if _differing(words_a, words_b, _plain) != ([], []) else (3, 0)     # not on initials alone
        real = _two_real_names(words_a, words_b)
        if d <= 1 and real and LOW_SLIP > s:
            s, why = LOW_SLIP, "two real names that look alike: needs a check"
        elif d <= 1 and not real and NEAR_CAP > s:
            s, why = NEAR_CAP, "the letters as written are the same or a letter apart: needs a check"
        elif d == 2 and n >= 7 and not _two_names_apart(words_a, words_b, pa.script != pb.script) and TWO_LETTERS > s:
            s, why = TWO_LETTERS, "the letters as written are two apart: needs a check"
    return _lifted(result, s, why) if s > result.score else result


def _lifted(result: MatchResult, s: float, why: str) -> MatchResult:
    return MatchResult(s, band(s), result.reasons + [why], result.left, result.right, result.owners, result.partial,
                       result.owners_a, result.owners_b)


def _net_pair_allowed(ka, ea, kb, eb) -> bool:
    """An owner pair the net may lift: not decided by the record (opposite genders, a firm against a person,
    a different father or husband) nor by a gender pair, and a full word on each side."""
    if ka == "person" and kb == "person":
        if _opposite(ea, eb) or _relatives(ea, eb, 1.0, [])[0] < 1.0:
            return False
        if any("gender" in r or r.startswith(_SAFETY) for r in person_score(ea, eb)[1]):
            return False
    return bool(_entity_words(ka, ea)) and bool(_entity_words(kb, eb))


_NET_MAX = 120                      # letters: longer strings are lists of owners, too long to compare whole


def _net_pair(wa: list[str], wb: list[str], la: str, lb: str, cross: bool = False) -> tuple[float, str]:
    s, why = 0.0, ""
    if max(len(la), len(lb)) > _NET_MAX:
        return s, why
    real = _two_real_names(wa, wb)
    if _differing(wa, wb, _plain) == ([], []):
        return s, why                   # the same words, other initials: a different initial is another person
    d, n = _letters_apart([la], [lb])
    if d <= 1:
        return (LOW_SLIP, "two real names that look alike: needs a check") if real else \
            (NEAR_CAP, "the letters are the same or a letter apart: needs a check")
    if d == 2 and n >= 7 and not _two_names_apart(wa, wb, cross):
        s, why = TWO_LETTERS, "the letters are two apart: needs a check"         # not two names: a slip of two
    if not ON["sound_review"] or _two_names_apart(wa, wb, cross):
        return s, why                   # two real names are not lifted by sound (Ganesh / Girish)
    # The words that differ, by sound: words both sides share say nothing about the rest (Ramesh / Suresh
    # Kumar Reddy are Ramesh / Suresh).
    rest_a, rest_b = _differing(wa, wb, _sound)
    fa, fb = "".join(rest_a), "".join(rest_b)
    if min(len(fa), len(fb)) >= 4:
        r = min(_slip_cost(fa, fb), _slip_cost("".join(sorted(rest_a)), "".join(sorted(rest_b)))) / max(len(fa), len(fb))
        if r < 0.15 and SOUND_CLOSE > s:
            return SOUND_CLOSE, "the names sound nearly alike: needs a check"
        if r < 0.20 and SOUND_NEAR > s:
            s, why = SOUND_NEAR, "the names sound alike in most letters: needs a check"
        elif r < 0.25 and SOUND_FAR > s:
            s, why = SOUND_FAR, "the names sound somewhat alike: needs a check"
    pa_, pb_ = _differing(wa, wb, _plain)
    xa, xb = "".join(pa_), "".join(pb_)
    if SOUND_NEAR > s and min(len(xa), len(xb)) >= 4 and levenshtein(xa, xb) / max(len(xa), len(xb)) < 0.25:
        s, why = SOUND_NEAR, "most letters agree: needs a check"
    if SOUND_NEAR > s and min(len(wa), len(wb)) >= 2 and _all_matched(*((wa, wb) if len(wa) <= len(wb) else (wb, wa))):
        s, why = SOUND_NEAR, "every word of the shorter name is on the other side: needs a check"
    return s, why


def _differing(wa: list[str], wb: list[str], form) -> tuple[list[str], list[str]]:
    """Each side's words in the given form, less the ones both sides have (each taken once)."""
    rest_a, rest_b = [form(w) for w in wa], [form(w) for w in wb]
    for w in list(rest_a):
        if w in rest_b:
            rest_a.remove(w)
            rest_b.remove(w)
    return rest_a, rest_b


def _two_real_names(wa: list[str], wb: list[str]) -> bool:
    """The words that differ, one on each side, are both real names (Vinay / Vijay): two names, not a slip."""
    xa, xb = _differing_real(wa, wb)
    return len(xa) == len(xb) >= 1 and all(real for _, real in xa + xb)


_LONG_VOWEL = re.compile(r"([aeiou])\1+")


def _differing_real(wa: list[str], wb: list[str]) -> tuple[list[tuple[str, bool]], list[tuple[str, bool]]]:
    """The words that differ, compared with doubled vowels made single (Kannada's long vowels read short; a doubled
    consonant stays, so Mallesh is not Malesh), each with whether it is a real name (Mallesh, Siddaiah)."""
    def forms(words):
        return [(_LONG_VOWEL.sub(r"\1", _plain(w)), _real_name(_plain(w))) for w in words]
    fa, fb = forms(wa), forms(wb)
    rest_b = [f for f, _ in fb]
    xa = []
    for f, real in fa:
        if f in rest_b:
            rest_b.remove(f)
        else:
            xa.append((f, real))
    used = [f for f, _ in fa]
    xb = []
    for f, real in fb:
        if f in used:
            used.remove(f)
        else:
            xb.append((f, real))
    return xa, xb


def _two_names_apart(wa: list[str], wb: list[str], cross: bool = False) -> bool:
    """Two real names that differ by more than a slip (Ganesh / Girish, Prakash / Prasad, ಗಣೇಶ್ / ಗಿರೀಶ್): not one
    written inside the other (Kamala / Kamalamma), not the same consonants (Praveen / Parvin, a vowel slip), not a
    letter apart once dropped vowels are put back (Rajesh / Ramesh, Jayram / Jayaraj, reviewed at 0.55), and not
    Kannada against English, where applying it cost more same-person pairs than it saved. In Kannada the long
    vowels are read short (ಗಣೇಶ್ is ganesh)."""
    if cross:
        return False                    # a Kannada rendering against English: measured, the rule cost same-person pairs
    xa, xb = _differing_real(wa, wb)
    if not (len(xa) == len(xb) >= 1 and all(real for _, real in xa + xb)):
        return False
    if len(xa) != 1 or len(xb) != 1:
        return True
    x, y = xa[0][0], xb[0][0]
    return not (levenshtein(x, y) <= 1 or x.startswith(y) or y.startswith(x)
                or _consonants(_floor_sound(x)) == _consonants(_floor_sound(y)) or _vowels_dropped_apart(x, y) <= 1)


def _vowels_dropped_apart(x: str, y: str) -> int:
    """Letters apart once vowels missing from the shorter word are put back, a consonant changed only for a consonant
    and a vowel for a vowel: Jayram / Jayaraj 1, Ganesh / Girish 3, Anil / Sunil not one."""
    s, l = sorted((x, y), key=len)
    if len(s) == len(l):
        return levenshtein(s, l)
    inf = len(l) + 1
    prev = [0] + [inf] * len(l)          # prev[j]: cost of s[:i] against l[:j], dropping only vowels of l
    for j in range(1, len(l) + 1):
        prev[j] = prev[j - 1] if l[j - 1] in "aeiou" else inf
    for i in range(1, len(s) + 1):
        cur = [inf] * (len(l) + 1)
        for j in range(1, len(l) + 1):
            x, y = s[i - 1], l[j - 1]
            best = prev[j - 1] + (0 if x == y else 1 if (x in "aeiou") == (y in "aeiou") else inf)
            if l[j - 1] in "aeiou":
                best = min(best, cur[j - 1])
            cur[j] = best
        prev = cur
    return prev[len(l)]


def _letters_apart(forms_a: list[str], forms_b: list[str]) -> tuple[int, int]:
    """The fewest edits between any two forms of at least 4 letters and lengths within 2, and the shorter length."""
    d, n = 3, 0
    for la in forms_a:
        for lb in forms_b:
            m = min(len(la), len(lb))
            if m >= 4 and abs(len(la) - len(lb)) <= 2 and max(len(la), len(lb)) <= _NET_MAX:
                e = levenshtein(la, lb)
                if e < d:
                    d, n = e, m
    return d, n


def _all_matched(small: list[str], big: list[str]) -> bool:
    """Every word of `small` paired with its own word of `big` (each used once), by _word_found."""
    match: dict[int, int] = {}

    def place(i, seen):
        for j, y in enumerate(big):
            if j not in seen and _word_found(small[i], y):
                seen.add(j)
                if j not in match or place(match[j], seen):
                    match[j] = i
                    return True
        return False
    return all(place(i, set()) for i in range(len(small)))


# Reasons from checks that decided a pair on evidence beyond spelling; the net never overrides them.
_SAFETY = ("relatives differ", "same relative, different relation", "M/s firm", "opposite honorific")
_KN_RUN = re.compile(r"[ಀ-೿‌‍]+")
_SRI_PREFIX = re.compile(r"^(?:sri|shri|shree|sree)")
_SOUND = [("ph", "f"), ("ck", "k"), ("q", "k"), ("x", "ks"), ("w", "v"), ("z", "j"), ("ce", "se"), ("ci", "si"), ("c", "k"),
          ("sh", "s"), ("th", "t"), ("dh", "d"), ("kh", "k"), ("gh", "g"), ("bh", "b"), ("jh", "j"), ("h", ""),
          ("ee", "i"), ("oo", "u"), ("y", "i"), ("ou", "u"), ("ow", "au")]
_DOUBLED = re.compile(r"(.)\1+")


def _plain(text: str) -> str:
    """Letters only, Kannada read plainly in Latin (ಜೈ as 'jai', not the initial J)."""
    text = _KN_RUN.sub(lambda m: _kannada_run(m.group(0)), unicodedata.normalize("NFC", text or ""))
    return re.sub(r"[^a-z]", "", to_latin(text).lower())


def _named(raw: str) -> bool:
    """Some word of 3 letters or more that is not a company or placeholder word ('Pvt Ltd' names nobody)."""
    lists = RULES["lists"]
    skip = set(lists["org_noise"]) | set(lists["org_words"]) | set(lists["placeholders"])
    return any(len(w) >= 3 and w not in skip for w in (_plain(x) for x in re.split(r"[\s.,/]+", raw or "")))


def _sound(word: str) -> str:
    """A word as it sounds, roughly: ph as f, sh as s, th as t, an h dropped, ee as i, doubled letters as one."""
    w = _plain(word)
    for a, b in _SOUND:
        w = w.replace(a, b)
    return _DOUBLED.sub(r"\1", w)


def _entity_words(kind: str, e) -> list[str]:
    """An owner's own full words: a person's (not the relative's), a company's without Pvt, Ltd, M/s; the
    company's type words (Traders, Constructions) stay, since they tell two firms apart."""
    if kind == "person":
        out = [t.text for t in e.tokens if not t.initial]
    else:
        noise = set(RULES["lists"]["org_noise"])
        out = [t for t in e.tokens if t not in noise]
    return [w for w in out if len(_plain(w)) >= 3]


def _entity_letters(kind: str, e) -> str:
    """An owner's own letters in written order, initials included."""
    if kind == "person":
        return "".join(_plain(t.text) for t in e.tokens)
    noise = set(RULES["lists"]["org_noise"])
    return "".join(_plain(t) for t in e.tokens if t not in noise)


def _word_found(x: str, y: str) -> bool:
    """One word found as another: the same by the word rules, or a slip by sound."""
    if similarity(x, y) >= 0.75:
        return True
    a, b = _sound(x), _sound(y)
    return min(len(a), len(b)) >= 4 and (_slip_cost(a, b) <= 1 or (min(len(a), len(b)) >= 7 and _slip_cost(a, b) <= 2))


def _raw_letter_forms(pn: ParsedName) -> list[str]:
    """The string's letters, and also with a Sri fused in front of a name taken off ('SRIRAMESH'), when what is
    left is a real name or 8 letters or more, and the fused word is not a real name (Srinivas stays Srinivas)."""
    letters = _plain(pn.raw)
    forms = [letters]               # a list, in a fixed order: ties go to the full letters
    first = next((w for w in (_plain(w) for w in (pn.raw or "").split()) if w), "")
    m = _SRI_PREFIX.match(first)
    rest = first[m.end():] if m else ""
    if m and first not in NAME_WORDS and (rest in NAME_WORDS or len(rest) >= 8):
        forms.append(letters.replace(first, first[m.end():], 1))
    return forms


def _joined_owners(pa: ParsedName, pb: ParsedName):
    """The same owners written together on one side and apart on the other ('NIKHIL RANE POOJA RANE' vs
    'Nikhil Rane & Pooja Rane'): all the words of each side compared at once. Used only when that is an accept with
    every word and every initial of both sides accounted for, and only when each owner written apart has a
    name and one more word or initial ('SUMA & PRAVIN K' may be one woman and her husband). The same in
    every owner mode, so a mode never scores above a looser one."""
    if not (ON["joined_owners"] and pa.persons and pb.persons and not pa.orgs and not pb.orgs
            and min(len(pa.persons), len(pb.persons)) == 1 and max(len(pa.persons), len(pb.persons)) > 1
            and all(len(p.tokens) >= 2 and p.full for p in max(pa.persons, pb.persons, key=len))):
        return None
    def joined(ps):
        genders, kinds = {p.gender for p in ps}, {p.relation for p in ps if p.relation}
        return Person([t for p in ps for t in p.tokens], relative=[t for p in ps for t in p.relative],
                      gender=genders.pop() if len(genders) == 1 else "", relation=kinds.pop() if len(kinds) == 1 else "",
                      firm=any(p.firm for p in ps))
    ja, jb = joined(pa.persons), joined(pb.persons)
    # Word by word in the same order, initials included ('RAMESH B & SURESH K' is not 'RAMESH K SURESH B').
    if len(ja.tokens) != len(jb.tokens) or any(
            x.initial != y.initial or (x.text != y.text if x.initial else similarity(x.text, y.text) < MATCH_FLOOR)
            for x, y in zip(ja.tokens, jb.tokens)):
        return None
    s, reasons = person_score(ja, jb)
    leftovers = ("extra:", "differs:", "initials on one side only", "initials differ", "initial does not fit")
    if s < ACCEPT or any(r.startswith(leftovers) for r in reasons):
        return None
    return round(s, 3), reasons + ["same owners, written together on one side"], repr(ja), repr(jb)


def _unread_script(raw: str) -> bool:
    """Letters in a script the matcher does not read (not Latin, not Kannada): Telugu, Devanagari, Tamil ..."""
    return any(c.isalpha() and not ("a" <= c.lower() <= "z" or "\u0c80" <= c <= "\u0cff") for c in raw)


def _letters(raw: str) -> str:
    """The text without spaces and punctuation, vowel signs kept (सीता is not सोती)."""
    return " ".join(re.sub(r"[\s!-/:-@\[-`{-~\u0964\u0965]+", " ", raw.lower()).split())


def _match_owners(pa: ParsedName, pb: ParsedName, owners: str) -> MatchResult:
    if owners not in OWNER_MODES:
        raise ValueError(f"owners must be one of {sorted(OWNER_MODES)}")
    if pa.placeholder or pb.placeholder:
        return MatchResult(0.0, "very_low", ["placeholder name"], pa.raw, pb.raw, owners)
    if ON["same_unread_text"] and pa.empty and pb.empty and _unread_script(pa.raw) and _letters(pa.raw) == _letters(pb.raw):
        # Both in a script the matcher does not read (Telugu, Devanagari, Tamil), and the same text.
        return MatchResult(1.0, "high", ["same text, in a script not read"], pa.raw, pb.raw, owners)
    if pa.empty or pb.empty or pa.rep_only != pb.rep_only:
        return MatchResult(0.0, "very_low", ["no name to compare"], pa.raw, pb.raw, owners)
    ents_a, ents_b = _entities(pa), _entities(pb)
    detail = [[_pair_score(ka, ea, kb, eb) for kb, eb in ents_b] for ka, ea in ents_a]
    scores = [[min(d[0], 1.0) for d in row] for row in detail]
    rows_a = _owner_rows(ents_a, ents_b, scores)
    rows_b = _owner_rows(ents_b, ents_a, scores, transpose=True)
    # Only meaningful with several owners on a side: one owner against one is just the score itself.
    partial = len(rows_a) + len(rows_b) > 2 and any(r["score"] < ACCEPT for r in rows_a + rows_b)

    def result(i, j, score, extra=()):
        reasons = (list(detail[i][j][1]) or (["no part agrees"] if score == 0 else [])) if i is not None else []
        reasons += list(extra)
        left = repr(ents_a[i][1]) if i is not None else pa.raw
        right = repr(ents_b[j][1]) if j is not None else pb.raw
        score = round(score, 3)
        return MatchResult(score, band(score), reasons, left, right, owners, partial, rows_a, rows_b)

    if owners == "any":
        i, j = max(((i, j) for i in range(len(ents_a)) for j in range(len(ents_b))), key=lambda ij: scores[ij[0]][ij[1]])
        return result(i, j, scores[i][j])     # a zero keeps the pair's own reason (gender, company)

    if owners == "all_a":
        # The weakest owner of A, each taking its best counterpart in B.
        i = min(range(len(ents_a)), key=lambda i: max(scores[i]))
        j = max(range(len(ents_b)), key=lambda j: scores[i][j])
        return result(i, j, scores[i][j], [f"weakest of {len(ents_a)} owner(s) in A"] if len(ents_a) > 1 else [])

    # "all": pair owners one-to-one, strongest pairs first; an owner left over on either side scores 0.
    pairs = sorted(((scores[i][j], i, j) for i in range(len(ents_a)) for j in range(len(ents_b))), reverse=True)
    used_a, used_b, chosen = set(), set(), []
    for s, i, j in pairs:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            chosen.append((s, i, j))
    left_a = [repr(e) for k, (_, e) in enumerate(ents_a) if k not in used_a]
    left_b = [repr(e) for k, (_, e) in enumerate(ents_b) if k not in used_b]
    if left_a or left_b:
        missing = [f"no counterpart in B for {x}" for x in left_a] + [f"no counterpart in A for {x}" for x in left_b]
        return result(None, None, 0.0, missing)
    s, i, j = min(chosen)
    return result(i, j, s, [f"weakest of {len(chosen)} owner pair(s)"] if len(chosen) > 1 else [])


# Accept levels: the score at which a pair is accepted without an officer. Measured on 54,197 labelled pairs (the
# eAasthi and SDC samples, English and Kannada, as they come): relaxed finds 97% of true matches with about 1 accept
# in 100 wrong, standard 94% with about 1 in 250, strict 84% with about 1 in 1,000.
ACCEPT_LEVELS = {"relaxed": 0.65, "standard": ACCEPT, "strict": 0.95}


def match(a: str, b: str, owners: str = "any", level: str = "standard") -> MatchResult:
    """How strongly `a` and `b` name the same person(s), in [0, 1].

    owners="any" (default): the best pair - any owner in a matching any owner in b is enough.
    owners="all_a": every owner in a must be found in b.
    owners="all": every owner on both sides must pair one-to-one with an owner on the other side.
    Whatever the mode, `partial` and the per-owner rows show which owners found no counterpart.
    level="standard" (default), "relaxed" or "strict" sets `accepted`: whether the score reaches that level's line
    (0.80, 0.65, 0.95); the score and band do not change with it.
    """
    if level not in ACCEPT_LEVELS:
        raise ValueError(f"level must be one of {sorted(ACCEPT_LEVELS)}")
    r = match_parsed(parse(a), parse(b), owners)
    r.level, r.accepted = level, r.score >= ACCEPT_LEVELS[level]
    return r


def covers(a: str, b: str, level: str = "standard") -> MatchResult:
    """Every owner named in `a` is found in `b` (same as match(a, b, owners="all_a", level=level))."""
    return match(a, b, owners="all_a", level=level)
