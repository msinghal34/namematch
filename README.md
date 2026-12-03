# namematch

Rule-based matching of person names in Indian, and especially Karnataka, property and identity records.
It answers one question: do these two name strings name the same person?

It reads names the way a revenue officer does.
Titles (Sri, Smt) and relation clauses (S/o, W/o, bin) are set aside, an initial may stand for a word, common spelling variants are understood, Kannada script is read, and one string may list several owners.
Every result comes with a score, a confidence band and the reasons behind it.
The library decides nothing below the top band: a score of 0.80 or more is safe to accept automatically, and everything else is for a person to check, with the score saying how likely the names are the same.
These records are typed or OCR'd by operators, so names a slip of a letter or two apart, spaced differently, or with a Sri that is part of the name are not put in the lowest band; a last net also reviews names that sound nearly alike, or whose shorter name's words all appear on the other side, unless the record itself says otherwise (a different father or husband, opposite genders, a firm against a person).

Kannada and English spellings of the same name are matched the way they are written in Karnataka's records: ಪ್ರವೀಣ ಕುಮಾರ್ against PRAVEEN KUMAR, ವೈ ಕೆ ಹರಿಹರ ರಾವ್ against Y K HARIHARA RAO, a word that switches script midway, and the usual Kannada renderings of English, Muslim and South Indian names.
Where the two scripts cannot tell names apart (the same consonants with different vowels, as in Kritika and Kartik), the pair is sent for a check instead of being accepted.
Gender endings keep two names from being accepted as one (Muniyamma and Muniyappa, Mallappa and Mallamma), and so does a gender the record states (Mrs T R Sameera is not T R Sameer); such a pair goes to a person, lower in the queue, as a slip is still possible: 0.60 for a final a or i (Praveen / Praveena), 0.50 for other pairs, and no lift at all when the record states opposite genders.
Kannada's silent final vowel cannot show gender, though: a name and its form with a final a may still meet (Ankita and Ankit), as may a name whose gender is not known (Basava and Basavva).

The same rules ship as a **Java library** (Java 11 or newer, no dependencies) and a **Python library** (Python 3.11 or newer, no dependencies), and the two give identical results.

## Java

Maven:

```xml
<dependency>
  <groupId>io.github.msinghal34</groupId>
  <artifactId>namematch</artifactId>
  <version>1.0.0</version>
</dependency>
```

Gradle:

```groovy
implementation 'io.github.msinghal34:namematch:1.0.0'
```

Use:

```java
import io.github.msinghal34.namematch.MatchResult;
import io.github.msinghal34.namematch.NameMatch;

MatchResult r = NameMatch.match("Suresh Kumr Gowda", "SURESH KUMAR");
r.score();       // 0.764
r.band();        // Band.MEDIUM
r.isAccepted();  // false: only Band.HIGH (0.80 and above) is safe to accept automatically
r.reasons();     // [kumr~kumar 0.86, extra: gowda]
```

All methods are thread-safe, and results are immutable.

## Python

```sh
pip install "git+https://github.com/msinghal34/namematch#subdirectory=python"
```

```python
from namematch import match

r = match("Suresh Kumr Gowda", "SURESH KUMAR")
r.score    # 0.764
r.band     # "medium"
r.reasons  # ["kumr~kumar 0.86", "extra: gowda"]
```

## What a result holds

| Java | Python | Meaning |
| --- | --- | --- |
| `score()` | `score` | 0 to 1, rounded to 3 decimals |
| `band()` | `band` | confidence: `HIGH` (0.80 and above), `MEDIUM` (0.65), `LOW` (0.35) or `VERY_LOW` (Python: `"high"`, `"medium"`, `"low"`, `"very_low"`); see "Bands" |
| `reasons()` | `reasons` | short phrases explaining the score; empty when the names match exactly |
| `left()`, `right()` | `left`, `right` | the pair of owners that decided the score, as the matcher read them |
| `isPartial()` | `partial` | a side names several owners and one of them has no counterpart on the other side |
| `ownersA()`, `ownersB()` | `owners_a`, `owners_b` | every owner on each side with its best counterpart and score |

Reasons read like this:

| Reason | Meaning |
| --- | --- |
| `kumr~kumar 0.86` | two words taken as the same, with their similarity |
| `K.=krishnappa` | an initial standing for a word on the other side |
| `extra: gowda` | a word only one side has (a surname or father's name), which costs a little |
| `differs: ramesh / suresh` | words that disagree, which cost a lot |
| `nagaraj~nataraj may be another name: likely the same, check` | a word taken as the other side's but too far from it to accept on: two real names a hard letter apart (Nagaraj / Nataraj), or a word a costed 15% or more apart; capped at 0.75 |
| `kulkarmi~kulkarni a typing slip`, `kvndapur~kundapur misread letters` | a word typed or OCR'd a letter or two off, where the slipped spelling is no real name: accepted |
| `same letters, spaced differently` | the same name with different spaces, or with a Sri that is part of it (Sri Kumar / Srikumar) |
| `the same name with a slip: likely the same, check`, `a slip or two apart: needs a check`, `qadhav?jadhav a letter or two apart: needs a check`, `the same consonants, other vowels: needs a check`, `only a final a apart: likely the same, check` | names this close are lifted out of the lowest band by one costed comparison of the words that differ, read by sound: from 0.38 to 0.70, the nearer the higher; two real names that look alike (Rajesh / Ramesh) at most 0.55 |
| `a final a or i that may be a gender: needs a check`, `a gender pair, or a slip: needs a check` | a gender ending that may still be a slip: 0.60 and 0.50 |
| `the names sound nearly alike: needs a check`, `every word of the shorter name is on the other side: needs a check` | the last net, for names the rules scored very low: 0.45 to 0.64, never past what the record says |
| `relatives differ` | the same name with different fathers (or husbands) |
| `gender conflict` | look-alike names of opposite genders (Mallappa / Mallamma) |
| `rekha carries a man's name: a relative` | a woman's name in front of a man's name that matches the other side (Rekha Mahesh Kulkarni / Mahesh Kulkarni): his wife or daughter, capped at 0.60 |

An owner as read is written like `savitha rao (rel anand rao) [f]`: titles removed, initials as capitals with a dot, the relation clause in brackets, and the gender when the record shows it.

## Bands

The band is a confidence that the two strings name the same person.
How often each band held the same person, measured on real Karnataka records labelled pair by pair:

| Band | Score | Application sample (49,197 pairs) | Property records, Kannada (3,000) | Property records, random (2,000) | Human reviewers (2,746, mostly hard cases) | Suggested use |
| --- | --- | --- | --- | --- | --- | --- |
| `HIGH` | 0.80 and above | 99.6% | 99.6% | 99.7% | 91.8% | accept automatically |
| `MEDIUM` | 0.65 to 0.80 | 82.0% | 90.3% | 94.6% | 48.9% | a quick look |
| `LOW` | 0.35 to 0.65 | 45.3% | 64.4% | 63.6% | 43.4% | a person decides |
| `VERY_LOW` | below 0.35 | 1.3% | 7.7% | 4.2% | 7.4% | mostly different people, a company against a person, or no name; checked on appeal |

The first three columns are pair-by-pair labels; the human reviewers' pairs were drawn heavily from hard cases (several owners, near names), where they often disagree with each other.
In Kannada records `VERY_LOW` still holds more of the same person, mostly English names written by sound in Kannada (Lawrence as ಲಾರೆನ್ಸ್).
What to do with each band is the caller's choice.

## Accept levels

Whether a pair is accepted without a person looking depends on how many wrong accepts the caller can live with.
The level sets the score a pair must reach to be `accepted`; the score and band stay the same.
Measured on 54,197 labelled pairs (the application sample and both property-record samples, English and Kannada, as they come):

| Level | Accepted at | Wrong accepts | True matches found |
| --- | --- | --- | --- |
| `relaxed` | 0.65 and above | about 1 in 100 | 97% |
| `standard` (default) | 0.80 and above | about 1 in 250 | 94% |
| `strict` | 0.95 and above | about 1 in 1,000 | 84% |

```python
match("Nagaraj", "Nataraj", level="relaxed").accepted     # True: 0.75 reaches 0.65
match("Nagaraj", "Nataraj").accepted                      # False at the standard level
```

```java
NameMatch.match("Nagaraj", "Nataraj", OwnerMode.ANY, AcceptLevel.RELAXED).isAccepted();   // true
```

## Several owners

`1.ANAND RAO 2.SAVITHA RAO W/o Anand Rao` names two people.
The owner mode decides how they combine:

| Mode | Java | Python | Rule |
| --- | --- | --- | --- |
| any (default) | `OwnerMode.ANY` | `"any"` | any owner on one side matching any owner on the other is enough |
| all_a | `OwnerMode.ALL_A`, or `NameMatch.covers(a, b)` | `"all_a"`, or `covers(a, b)` | every owner in A must be found in B |
| all | `OwnerMode.ALL` | `"all"` | every owner on both sides must pair one-to-one |

```java
MatchResult r = NameMatch.match("1.ANAND RAO 2.SAVITHA RAO W/o Anand Rao", "Sri Anand Rao");
r.score();                       // 1.0: Anand Rao is on both sides
r.isPartial();                   // true: Savitha Rao has no counterpart
r.ownersA().get(1).owner();      // "savitha rao (rel anand rao) [f]"
r.ownersA().get(1).score();      // 0.244
```

## Command line

```sh
java -jar namematch-1.0.0.jar "Ramesh S/o Krishna" "Ramesh S/o Gopal"
python -m namematch "Ramesh S/o Krishna" "Ramesh S/o Gopal"
python -m namematch --level strict "Ramesh S/o Krishna" "Ramesh S/o Gopal"
```

```
score  0.500  (low)
not accepted at the standard level (0.80)
pair   ramesh (rel krishna) [m]  ~  ramesh (rel gopal) [m]
  - relatives differ
```

## How the two libraries stay identical

The rules live once, in `python/src/namematch/rules.toml` and its three data tables (how common each name part is, which names are male or female, and which words are real names rather than typing slips), and the Java build packages those same files.
The tables are built from property records that are not public, so they are rebuilt only by the maintainer, and again whenever a change to name splitting changes what counts as a word.
The scoring code exists in both languages, and the Python code is the reference.

- `conformance/cases.jsonl` holds about 4,100 invented name pairs, each in all three owner modes (12,339 results), with every field of the Python result; about 650 of them mix Kannada and English.
  The Java tests must reproduce all of them exactly, and the Python tests fail if the file is out of date with the rules.
- `tools/compare_private.py pairs.tsv` runs both libraries over your own name pairs, on your machine, and compares every field.
  The two matched on all 463,353 results from about 155,000 real record pairs, 60,000 of them from Kannada property records.

To change a rule: change the Python code or `rules.toml`, bump the version, run `python conformance/make_cases.py`, make the same change in Java until `mvn verify` passes, and run `tools/compare_private.py` on real pairs.

## Licence

MIT, copyright (c) 2026 Mayank Singhal and Chief Minister's Office, Government of Karnataka.
