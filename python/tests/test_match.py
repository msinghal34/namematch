"""Behaviour of the matcher on the name shapes seen in Karnataka property records.

Names here are invented; each case mirrors a pattern found in the real sample.
"""

import pytest

from namematch import covers, match, parse

SAME = 0.80          # "high" band floor: safe to accept automatically
REVIEW = 0.35


@pytest.mark.parametrize("a, b", [
    ("R.SUNDARAM", "Sundaram R"),                                   # order, punctuation
    ("Sri. Ramesh Kumar", "RAMESH KUMAR"),                          # honorific
    ("RAMAKRISHNAPPA", "Rama Krishnappa"),                          # joined words
    ("Madhu Kiran Kumar", "Madhu Kirankumar"),
    ("D. BHAGYAGOWRI", "D Bhagya Gowri"),
    ("K.SURESH", "Suresh Krishnappa"),                              # initial spelled out
    ("N H PADMAVATHI", "Nanjunda Hanumantha Padmavathi"),
    ("POORNIMA N S", "N S Purnima"),                                # transliteration variants
    ("SHIVANANTHAIAH G", "G Shivanantayya"),
    ("LAXMI DEVI", "Lakshmi Devi"),
    ("SRINIVASAN M", "M Srinivas"),
    ("GOPALA S/O LATE MUNIYAPPA", "Gopala"),                         # relation clause
    ("Shivanna bin Kariyappa", "SHIVANNA"),
    ("1.ANAND RAO 2.SAVITHA RAO", "Savitha Rao W/o Anand Rao | Anand Rao S/o Venkat Rao"),  # several owners
    ("SURESH KUMR SINGH", "Suresh Kumar Singh"),                    # dropped vowel
    ("ಶ್ರೀ. ರಮೇಶ್ ಗೌಡ. ಬಿ.", "RAMESH GOWDA B"),                      # Kannada script + letter-name initial
    ("ಎಂ. ಗಿರೀಶ್", "M GIREESH"),
    ("Mohd Rafiq", "Mohammed Rafiq"),                               # variant table
    ("M/s Sunrise Developers Pvt Ltd", "SUNRISE DEVELOPERS (INDIA) PRIVATE LIMITED"),
    ("HOLDER (BORAMMA)", "Smt. Boramma"),
    ("Ravi Shankar @ Ravi", "RAVI SHANKAR"),
    ("STEFAN MERI", "Stephan Mery"),                                # variant on one side only
    ("HAREESH MANE", "Harish Manae"),                               # vowel inserted in a short name
])
def test_same_person(a, b):
    r = match(a, b)
    assert r.score >= SAME, r
    assert match(b, a).score == pytest.approx(r.score, abs=0.05)   # roughly symmetric


@pytest.mark.parametrize("a, b", [
    ("PRABHA GOEL", "Rakesh Goel"),                                 # shared surname only
    ("RAVI KUMAR", "Suresh Kumar"),                                 # shared common word only
    ("KHALI", "Suresh Kumar"),                                      # placeholder
    ("M/s Sunrise Developers Pvt Ltd", "Suresh Kumar"),             # organisation vs person
    ("Smt. Kavitha GPA holder for Sri Mohan Das", "Kavitha"),       # GPA holder is not the owner
])
def test_different_person(a, b):
    assert match(a, b).score < REVIEW, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("Kalyan", "Kalyan Gopinathan"),                                # thin evidence
    ("J S Lingaraja", "Lingaraja T S"),                               # initials disagree
    ("Srivatsa B K", "Srivatsa Seshadri Sharma"),
])
def test_needs_review(a, b):
    r = match(a, b)
    assert REVIEW <= r.score < SAME, r


@pytest.mark.parametrize("a, b", [
    # Independent review C1: masculine / feminine forms of one name are different people.
    ("Salma Khan", "Salman Khan"),
    ("Lakshman Rao", "Lakshmi Rao"),
    ("Madhav", "Madhavi Rao"),
    ("Jayanth K", "Jayanthi K"),
    ("Shankar Gowda", "Shankaramma Gowda"),
    ("Shyam Sundar", "Shyama Sundari"),
    # Review C2: relatives recorded on both sides must agree.
    ("Ramesh S/o Krishna", "Ramesh S/o Gopal"),
    ("Lakshmi W/o Ramesh", "Lakshmi W/o Suresh"),
    ("Lakshmi W/o Ramesh", "Lakshmi D/o Ramesh"),
    ("RAMESH B", "RAMESH S/O KRISHNA"),
    ("KAMALA", "Komal"),        # a changed vowel in a short name: never auto-accepted (short_floor retired)
    ("Ramesh", "Rajesh"),       # one consonant: short_strict retired, so only kept out of auto-accept
    ("Amarnath K Mehta", "Kavitha Mehta"),
    ("Pallavi Ramappa K", "K B Ramappa"),   # daughter vs father: review at most
])
def test_never_auto_accepted(a, b):
    assert match(a, b).score < SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("B A MRUTHYUNJAYASWAMY", "B A Mruthyunjaya Swamy S/o Late Siddalingappa"),   # joined word with a dropped vowel
    ("SENDHIL VELAN N", "Sri. Senthil Velan.N."),                         # nd / nt
    ("K M IBRAHEEM MATTU M K RAJIYA", "K M IBRAHIM AND M K RAZIYA"),    # Kannada 'mattu' = and
    ("PRABHAKARA.K NARASIMHA", "PRABHAKARA.K. S.O. K. NARASIMHA"),        # father's name appended
    ("GIRIJA SIDDAPPA", "Sri SIDDAPPA G is POA of Smt GIRIJA SIDDAPPA"),   # "is POA of"
])
def test_v02_patterns(a, b):
    assert match(a, b).score >= SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("RAMESHA", "Ramesh"),                  # Kannada adds -a to male names: not a gender change
    ("PRADEEPA R", "Pradeep R"),
    ("SRINIVASAN M", "M Srinivas"),
    ("MUNIYAPPAN", "Muniyappa"),
    ("RAMESH K", "RAMESH S/O KRISHNA"),     # initial fits the father
    ("ಶ್ರೀಮತಿ ಲಕ್ಷ್ಮಿ", "Lakshmi"),            # Kannada title
])
def test_review_fixes_keep_true_matches(a, b):
    assert match(a, b).score >= SAME, match(a, b)


def test_reasons_explain_the_decision():
    r = match("K.SURESH", "Suresh Krishnappa")
    assert any("K.=krishnappa" in x for x in r.reasons)
    assert any("gender" in x for x in match("MALLAPPA", "Mallamma").reasons) or match("MALLAPPA", "Mallamma").score == 0


def test_covers_requires_every_owner():
    deed = "Savitha Rao W/o Anand Rao | Anand Rao S/o Venkat Rao"
    assert covers("ANAND RAO & SAVITHA RAO", deed).score >= SAME
    assert covers("ANAND RAO & PRIYA NAIR", deed).score < REVIEW


def test_parse_structure():
    p = parse("1.G.PRAVEEN KUMAR,2.M.SUDHA Rep by GPA Holder Sri. N.S. Ramani S/o Late Ramaiah")
    assert [x.full for x in p.persons] == [["praveen", "kumar"], ["sudha"]]
    assert [x.full for x in p.representatives] == [["ramani"]]
    p = parse("Smt.ವತ್ಸಲಾ.ಆರ್ ಕೋಂ ರಾಮಣ್ಣ")
    assert p.persons[0].full == ["vathsalaa"] and p.persons[0].initials == ["r"]
    assert p.persons[0].gender == "f" and p.persons[0].relative
    assert parse("KHALI").placeholder


DEED = "Savitha Rao W/o Anand Rao | Anand Rao S/o Venkat Rao"


@pytest.mark.parametrize("b, any_, all_a, all_", [
    ("Anand Rao", "high", "very_low", "very_low"),            # one of two owners present
    (DEED, "high", "high", "high"),                              # both owners present
    ("Anand Rao | Priya Nair", "high", "very_low", "very_low"),  # one right, one wrong
    ("Anand Rao | Savitha Rao | Priya Nair", "high", "high", "very_low"),  # an extra owner in B
])
def test_owner_modes(b, any_, all_a, all_):
    a = "1.ANAND RAO 2.SAVITHA RAO"
    assert match(a, b).band == any_
    assert match(a, b, owners="all_a").band == all_a
    assert match(a, b, owners="all").band == all_


def test_partial_flag_and_owner_rows():
    r = match("1.ANAND RAO 2.SAVITHA RAO", "Anand Rao")
    assert r.score >= SAME and r.partial
    assert [row["score"] >= SAME for row in r.owners_a] == [True, False]
    assert not match("1.ANAND RAO 2.SAVITHA RAO", DEED).partial
    assert not match("Praveen Kumar", "Parvin Kumar").partial      # one owner each: nothing is partial
    with pytest.raises(ValueError):
        match("a", "b", owners="some")


def test_relative_does_not_turn_husband_into_wife():
    # Review follow-up: the relative may explain an extra word only when its carrier was matched by name.
    assert match("ANAND RAO", "Smt. Savita Rao W/o Anand Rao").score < REVIEW
    assert match("ASIF KHAN NAZIA BEGUM", "Nazia Begum W/o Asif Khan").score >= SAME


def test_vowels_differ_goes_to_review_never_accepted():
    # Names whose vowels differ go to an officer (the review floor), never accepted.
    for a, b in [("Praveen", "Parvin"), ("Manish", "Munish"), ("MANISH KUMAR", "Munish Kumar"), ("Ramesh", "Rumesh")]:
        r = match(a, b)
        assert r.band in ("low", "medium") and r.score <= 0.7, (a, b, r)     # for an officer, never accepted
        assert any(x.endswith("check") for x in r.reasons), r
    # Opposite genders stay different, and a real match is untouched.
    assert match("Mallappa", "Mallamma").score == 0.5        # two letters apart: an officer decides, lower in the queue
    assert match("Salman", "Salma").band == "low"        # a letter apart: an officer decides
    assert match("Praveen", "Pravin").band == "high"


# v0.5.0: Kannada / English (names invented; each case mirrors a pattern in the eAasthi export).
@pytest.mark.parametrize("a, b", [
    ("PRAVEEN KUMAR", "ಪ್ರವೀಣ ಕುಮಾರ್"),            # Kannada's final short a is not a feminine ending
    ("VINAY S", "ವಿನಯ ಎಸ್"),
    ("Kಲಕ್ಷ್ಮಿ", "Smt K.Lakshmi"),                   # a word that changes script is two words
    ("SOWMYA R", "ಸೌಮ್ಯ ಆರ್"),                      # ow ~ au
    ("SHYLAJA M", "ಶೈಲಜಾ ಎಂ"),                      # y between consonants ~ ai
    ("GNANA PRAKASH", "ಜ್ಞಾನ ಪ್ರಕಾಶ್"),             # ಜ್ಞ ~ gn
    ("Y K HARIHARA RAO", "ವೈ ಕೆ ಹರಿಹರ ರಾವ್"),      # rao ~ raav
    ("NIRMAL DAS", "ನಿರ್ಮಲ್ ದ್ಯಾಸ್"),               # v0.5.0 (second decision): the English a written as ಯಾ
    ("HAMSA VENI", "ಹಂಸ ವೇಣಿ"),                     # v0.5.0 (second decision): the nasal sign written m in English
])
def test_kannada_english_spellings_accepted(a, b):
    assert match(a, b).score >= SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("MALLAPPA", "ಮಲ್ಲಮ್ಮ"),                         # opposite genders stay apart across scripts
    ("Praveen", "Praveena"),                         # in one script the final a still marks a woman
    ("KAMAL", "ಕೋಮಲ್"),                              # a short name's vowels still matter
])
def test_cross_script_keeps_its_guards(a, b):
    assert match(a, b).score < SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("KARTIK", "ಕೃತಿಕಾ"),                             # the same consonants, a different name (Kritika)
    ("PRITAM", "ಪ್ರತಿಮಾ"),                            # Pratima
    ("PRAMILA", "ಪರಿಮಳ"),                             # Parimala
])
def test_vowels_only_across_scripts_goes_to_review_never_accepted(a, b):
    r = match(a, b)
    assert REVIEW <= r.score < SAME, r


@pytest.mark.parametrize("a, b", [
    ("JNANESH", "ಜ್ಞಾನೇಶ್"),                           # jn ~ gn, both ways
    ("GNANESH", "ಜ್ಞಾನೇಶ್"),
    ("ಜ್ಙಾನೇಶ್", "ಜ್ಞಾನೇಶ್"),                          # ಜ್ಙ: a common misspelling of ಜ್ಞ
    ("PRAJNA", "ಪ್ರಜ್ಞಾ"),                            # ಜ್ಞ inside a word: gn or jn in English
    ("PRAGNA", "ಪ್ರಜ್ಞಾ"),
    ("JNANA MURTHY", "GNANA MURTHY"),
])
def test_jn_and_gn_are_one_sound(a, b):
    assert match(a, b).score >= SAME, match(a, b)


def test_marker_characters_in_input_mean_nothing():
    assert match("\x02RAMESH KUMAR", "Ramesh Kumar").score == match("RAMESH KUMAR", "Ramesh Kumar").score


@pytest.mark.parametrize("a, b", [
    ("RAJNI", "RAJINI"), ("RAJNI", "RAJANI"), ("SAJNI", "SAJANI"), ("RAJNI", "ರಜನಿ"),   # jn inside a word is j + n
])
def test_jn_inside_a_word_is_j_and_n(a, b):
    assert match(a, b).score >= 0.80, match(a, b)


def test_jn_rule_does_not_join_different_names():
    assert match("RAJNI", "RAGINI").score < 0.80


@pytest.mark.parametrize("a, b", [
    ("ಲಕ್ಷ್ಮಯ್ಯ", "LAKSHMI"), ("ನರಸಮ್ಮ", "NARASIMHA"), ("ಮುನಿಯಮ್ಮ", "MUNIYAPPA"),       # gender endings across scripts
    ("ಆದಿತ್ಯ", "ADITI"), ("ಸಲ್ಮ", "SALIM"), ("ಪ್ರಭ", "PRABHU"), ("ರತ್ನ", "RATAN"), ("ಹನುಮಕ್ಕ", "HANUMAN"),
    ("ಶಿವಲಿಂಗಮ್", "SHIVALINGAMMA"),                                                     # through another reading
])
def test_kannada_gender_endings_keep_their_gender(a, b):
    # Kannada's silent final a never joins names of opposite genders: never accepted (since v0.6.1 a pair a
    # letter or two apart goes to an officer instead of being called different).
    assert match(a, b).score < 0.80, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("ADITYA", "ಆದಿತ್ಯ"), ("SOWMYA", "ಸೌಮ್ಯ"), ("KAVYA", "ಕಾವ್ಯ"), ("CHAITANYA", "ಚೈತನ್ಯ"),
])
def test_names_ending_in_ya_still_match_across_scripts(a, b):
    assert match(a, b).score >= SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("ಶ್ರೀಮತಿ ಪ್ರವೀಣ", "PRAVEEN"),                     # the record says she is a woman: not Praveen
    ("ಪ್ರವೀಣ W/o ರಮೇಶ್", "PRAVEEN"),
    ("MUNIYAKKA", "MUNIYAPPA"), ("HANUMAVVA", "HANUMAPPA"), ("ಮುನಿಯಕ್ಕ", "MUNIYAPPA"),   # -akka / -avva are female
])
def test_recorded_and_ending_genders_keep_names_apart(a, b):
    assert match(a, b).score < SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("ಶ್ರೀಮತಿ ಪ್ರವೀಣ", "PRAVEENA"), ("ಪ್ರವೀಣ S/o ರಮೇಶ್", "PRAVEEN"), ("BASAVVA", "ಬಸವ್ವ"), ("HANUMAKKA", "ಹನುಮಕ್ಕ"),
])
def test_matching_genders_still_match(a, b):
    assert match(a, b).score >= SAME, match(a, b)


# v0.6.0 (names invented).
def test_comma_between_initials_is_one_name():
    assert match("MEERA,K,BHAT", "Meera K Bhat").score >= SAME
    assert match("T,R,DINESH", "T R Dinesh").score >= SAME
    # A comma between full names still separates owners.
    assert match("RAMESH, SURESH", "Ramesh").partial


def test_initial_explained_by_own_word_is_not_the_father():
    assert match("GANAPATI SHENOY S/O RAMAPPA SHENOY", "S.Ganapati").score >= SAME


def test_her_name_before_his_is_a_relative():
    for a, b in [("REKHA MAHESH KULKARNI", "Mahesh Kulkarni"), ("PRIYA ARVIND", "ARVIND P"),
                 ("Kavya Joseph Mathew", "JOSEPH MATHEW")]:
        r = match(a, b)
        assert REVIEW <= r.score < SAME, (a, b, r)
    # His own extra name is not affected.
    assert match("KISHORE RAO", "Kishore").score >= REVIEW


def test_a_word_a_letter_or_two_off_goes_to_review_not_different():
    for a, b in [("TEJAS QADHAV", "TEJAS JADHAV"), ("KIRAN SINGH RAWAK", "Kiran Singh Rawat")]:
        assert 0.55 <= match(a, b).score < 0.8, match(a, b)
    assert match("Ramesh Kumar", "Suresh Kumar").score < 0.35     # three letters apart: another name


def test_differing_initials_sit_mid_review():
    r = match("Girish S", "Girish T")
    assert REVIEW <= r.score <= 0.6, r


def test_review_fixes_for_v060():
    # The given name itself does not explain an initial that the father should: R is not Ramesh.
    assert match("R RAMESH", "RAMESH S/O GOPAL").score < SAME
    # An initial standing where her name would stand is his own first name: one man, not a relative.
    assert match("LAKSHMI NARAYANA", "L NARAYANA").score >= SAME
    assert match("UMA SHANKAR", "U Shankar").score >= SAME
    # A comma never joins initials across a relation clause.
    assert match("LAKSHMI W/O RAMESH,K,SURESH", "Suresh").score >= SAME


# v0.6.1: obvious matches the old scorer accepted (names invented).
@pytest.mark.parametrize("a, b", [
    ("SELVI B", "Selvi B"),                                   # a title-or-name word with only initials left
    ("BABY K", "Baby K"),
    ("PRESIDENT KODAGU HITHARAKSHANA SANGHA", "PRESIDENT KODAGU HITHARAKSHANA SANGHA"),  # nobody but a representative
    ("ALIAS MEENA T JOSEPH", "ALIAS MEENA T JOSEPH"),         # nobody but an alias
    ("NIKHIL RANE  POOJA RANE", "Nikhil Rane & Pooja Rane"),  # the same owners, run together on one side
    ("Mr VIKRAM S  Mrs MEGHANA P D", "Mr.Vikram.S. | Mrs.Meghana.P.D."),  # Mrs inside a name starts the next owner
    ("GOVIND MR", "Govind M R"),                              # MR after a name is the initials M R
    ("SMT. LEELA DINKAR BHOSKAR MOTWANE", "Mrs. LEELA DINKAR BHASKAR MOTWANE"),  # one word off by a letter, the rest the same
    ("NIKHIL KULKARMI", "Nikhil Kulkarni"),                   # a slip into a spelling that is no real name
    ("SEEMA BHOSKAR", "SEEMA BHASKAR"),
    ("GIRISH S/O K", "GIRISH S/O K"),                         # a father written only as an initial
    ("ಕುಮಾರಿ K", "ಕುಮಾರಿ K"),                                 # Kumari in Kannada, with only an initial                       # a two-word name: only when the spellings are not both common
    ("NIKHIL VERMA", "NIKHIL VARMA"),
])
def test_obvious_matches_are_accepted(a, b):
    assert match(a, b).score >= SAME, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("Kiran Kumar Shetty", "Karan Kumar Shetty"),             # a different given name: siblings
    ("SUMA PRAVIN K", "SUMA & PRAVIN K"),                 # may be one woman and her husband
    ("GPA Holder T.R Nikhil s/o T.N Ashwath", "Nikhil Ashwath"),  # the holder, not the owner
    ("Ajay Rane", "Ajay Rane | Pooja Rane"),
    ("M/s Tanvir Kadam", "Tanvir Kadam"),                     # a firm against the person
    ("Ramesh Patel", "Ramesh Patil"),                         # usually different families: review
    ("RAVI SONAAL", "RAVI SUNIL"),                            # vowels alone are no typing slip
    ("MOHAMMED NAWAZ", "MOHAMMED NIYAZ"),                    # the given name comes after Mohammed
    ("RAMESH SANGH", "RAMESH SINGH"),                         # Singh is a name, not a misspelt Sangh
    ("T R SAMEER", "Mrs. T. R. Sameera"),                       # Mrs: Sameera is her own name
    ("PRIYA RAMESH RAO", "PRIYA RAJESH RAO"),                 # two different names in the middle: different fathers
    ("SMT RANJITHA KUMAR", "RANJITH KUMAR"),                  # Smt: the a is her gender
    ("S/O RAMESH", "S/O RAMESH"),                             # no name, only a relation
    ("RAMESH KUMAR PRIVATE LIMITED", "RAMESH KUMAR"),         # a company against a person
    ("SURESH BABU K", "SURESH K & BABU K"),                   # one man against two
    ("MASTER K", "MASTER K"),                                 # a title and an initial: no name
    ("K.R. SUNITA W/O T.V.HARIPRASAD", "Smt. K. R. Sunita W/o T. V. Deviprasad"),  # a different husband
])
def test_look_alikes_that_are_not_obvious_stay_out(a, b):
    assert match(a, b, owners="all").score < SAME, match(a, b, owners="all")


# Names plainly the same or nearly so are never called different (v0.6.1, names invented).
@pytest.mark.parametrize("a, b, band", [
    ("GUR PREETSINGH VIRK", "Gurpreet Singh Virk", "high"),      # the same letters, spaced differently
    ("SRIHARSHA.K", "Sri Harsha K", "high"),                       # a Sri that is part of the name
    ("SUDHIR KUMARI R", "Sudhira Kumari R", "high"),                 # Kumari on both sides: one gender
    ("VINEETA K", "Vineet K", "low"),                      # a final a making a woman's name: 0.60
    ("MOHAN KUMAR", "Mohan Kumari", "low"),                     # a letter apart
    ("NIKHIL PRANSIS D", "Nikhil Francis D", "low"),            # one word that sounds the same
    ("SUNLINE", "M/s SUNLINE AGENCIES PVT LTD", "low"),       # a company's own name written alone
])
def test_near_identical_names_are_never_called_different(a, b, band):
    assert match(a, b).band == band, match(a, b)


def test_two_letters_apart_go_to_review_lower():
    assert match("Basappa", "Basamma").score == 0.5
    assert match("Naresh", "Ganesh").score == 0.38          # two real names two letters apart: the bottom of review
    assert match("Basappa", "Basamma").score == 0.5
    assert match("Naresh", "Ganesh").score == 0.38          # two real names two letters apart: the bottom of review


def test_weights_are_far_from_a_rounding_boundary():
    # weight() rounds to 9 decimals so platforms' log functions agree; a new frequency table must keep every
    # weight well away from a 9-decimal boundary, or Python on another platform and Java could round apart.
    from decimal import Decimal, getcontext
    from namematch.score import _table
    getcontext().prec = 60
    freq, common, top = _table()
    c, t = Decimal(common), Decimal(top)
    for n in set(freq.values()):
        if n > common:
            w = (1 - Decimal("0.65") * (Decimal(n) / c).ln() / (t / c).ln()) * Decimal(10) ** 9
            assert abs(w % 1 - Decimal("0.5")) > Decimal("1e-4"), n
            w = (1 - Decimal("0.65") * (Decimal(n) / c).ln() / (t / c).ln()) * Decimal(10) ** 9
            assert abs(w % 1 - Decimal("0.5")) > Decimal("1e-4"), n


@pytest.mark.parametrize("a, b, score", [
    ("AN BHUVANESH", "Anbhuvanesh", 0.64),           # "AN" read as "and": the letters as written still agree
    ("D O GIRISHKUMAR", "D O GIRISHKUMAR", 0.64),    # "D O" read as D/O, so no name is left
    ("SREEMALLIKAVALLI K", "Mallikavalli K", 0.64),  # a Sri fused into the word
    ("ಜಯಪ್ರಕಾಶ್ ಮಲ್ಯ", "ಜೈ ಪ್ರಕಾಶ್ ಮಲ್ಯ", 0.5),       # ಜೈ is Jai, not the initial J
])
def test_raw_letters_safety_net(a, b, score):
    assert match(a, b).score >= score, match(a, b)       # never very low; other rules may score higher


def test_raw_letters_safety_net_leaves_different_names_and_placeholders():
    assert match("Nivas", "Srinivas").band == "very_low"
    assert match("HOLDER", "HOLDER").band == "very_low"
    assert match("Ramesh Kumar", "Suresh Kumar").band == "very_low"


@pytest.mark.parametrize("a, b, score", [
    ("A LAWRENCE", "ಎ ಲಾರೆನ್ಸ್", 0.45),               # a loan name in Kannada letters: the same by sound
    ("Kamala", "Kamalamma", 0.45),                    # -amma added: most letters agree
    ("SRIRAMESH", "Ramesh", 0.64),                    # a Sri fused in front of a real name
    ("Kumar", "Kurnar", 0.7),                         # rn read as m
])
def test_review_net_lifts_names_that_look_or_sound_alike(a, b, score):
    assert match(a, b).score >= score, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("Mr Sameer", "Mrs Sameera"), ("Mr Rajesh", "Mrs Ramesh"), ("Mr ರಾಜು", "Mrs ರಾಮು"),   # opposite recorded genders
    ("Rajesh S/o Ramu", "ರಮೇಶ S/o ಕೃಷ್ಣಪ್ಪ"), ("Kumar S/o Ramu", "Kumari S/o Raju"),     # different fathers
    ("Ravi Kumar S/o Ramu", "Ravi Kumari W/o Ramu"), ("D/o Ramesh", "S/o Ramesh"),
    ("Late", "Lata"), ("Legal Heirs", "Legal Heir"), ("S/o Ramesh", "S/o Rajesh"),       # no name
    ("A B C D", "A B C E"), ("K R S M", "K R S N"),                                      # initials alone
])
def test_no_floor_overrides_the_record(a, b):
    assert match(a, b).band == "very_low", match(a, b)


def test_record_checks_keep_a_near_name_below_the_same_name():
    assert match("Mr Rajesh", "Mrs Ramesh").score <= match("Mr Rajesh", "Mrs Rajesh").score
    assert match("Ramesh S/o Kenchappa", "Rumesh S/o Hombaiah").score <= match("Ramesh S/o Kenchappa", "Ramesh S/o Hombaiah").score
    assert match("Ravi & Ramu", "Ravi Raju", owners="all").score == 0.0      # Ramu has no counterpart


@pytest.mark.parametrize("a, b, score", [
    ("Praveen", "Praveena", 0.6), ("Kumar", "Kumari", 0.6), ("Mahadev", "Mahadevi", 0.6),    # a final a or i: a gender?
    ("Sahadeva", "Sahadevi", 0.6), ("Ramesh", "Smt Ramesha", 0.6),
    ("Mallappa", "Mallamma", 0.5),                                                         # another gender pair
    ("Rajesh", "Ramesh", 0.55), ("Rama", "Ramu", 0.55), ("Asha", "Isha", 0.55),            # two real names
])
def test_gender_pairs_and_real_names_score_for_review(a, b, score):
    assert match(a, b).score == score, match(a, b)


def test_final_i_on_womens_names_is_no_gender():
    r = match("NALINA MOGER", "Nalini Moger")       # two real names a final vowel apart: checked, not a gender
    assert r.band == "medium" and not any("gender" in x for x in r.reasons), r
    assert match("SHILPA", "ಶಿಲ್ಪಿ").band == "medium"


@pytest.mark.parametrize("a, b", [
    ("Kumaar", "Kumari"), ("ಕುಮಾರ್", "Kumari"), ("Ravi Kumaar", "Ravi Kumari"), ("Ravi Kumar", "Ravi Kumary"),
    ("Kumar", "Kumaree"), ("Praveen", "Praveena"), ("Mahadev", "Mahadevi"), ("Mallappa", "Mallamma"),
    ("K Amala", "Kamala"), ("B Indu", "Bindu"), ("S Uma Bai", "Suma Bai"),   # an initial joined to a real name
])
def test_never_accepted(a, b):
    assert match(a, b).score < 0.8, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("Mr Dinesh Gowda & Smt Mallamma Gowda", "Mr Mallappa Gowda"),     # owners are compared one with one
    ("Ram S/o Krishnappa", "Raj S/o Krishnappa"),                      # brothers: the father's name is not theirs
    ("Anand S/o Venkataramanappa", "Ashok S/o Venkataramanappa"),
    ("Ramesh Kumar Reddy", "Suresh Kumar Reddy"),                      # shared words say nothing of the rest
    ("Anitha Anitha", "Smt B Khan Anitha"), ("Smt B Khan Anitha", "Anitha Anitha"),   # each word used once
    ("Ramesh Kumar & Suresh Gowda", "Suresh Kumar"),
    ("Lakshmi Enterprises Pvt Ltd", "Lakshmi Constructions Pvt Ltd"),  # the type tells two firms apart
    ("Pvt Ltd", "Pvt Ltd"),
])
def test_review_net_leaves_different_people_alone(a, b):
    assert match(a, b).band == "very_low", match(a, b)


def test_review_net_caps():
    assert match("Ramesh K", "Mahesh K").score == 0.38                  # two real names two letters apart
    assert match("Vinay rep by Ramesh Kumar", "Vijay rep by Ramesh Kumar").score == 0.55
    assert match("M/s Ramesh Traders", "Ramesh").score == 0.6           # a company against a person
    assert match("A" * 3000, "A" * 3000 + "B").band == "very_low"       # long strings are not compared letter by letter


@pytest.mark.parametrize("a, b", [
    ("Nagaraj", "Nataraj"), ("Jayaram", "Jayaraj"), ("Shivaraj K", "Shivaram K"), ("Nagendra", "Narendra"),
])
def test_two_real_names_a_letter_apart_are_checked_not_accepted(a, b):
    r = match(a, b)
    assert r.score == 0.75 and any("may be another name" in x for x in r.reasons), r


@pytest.mark.parametrize("a, b", [
    ("Kulkarmi", "Kulkarni"), ("Srinivas", "Shrinivas"), ("Mohd Ali", "Mohammed Ali"), ("Gowda", "Gouda"),
    ("KVNDAPUR", "Kundapur"), ("Lakshmi", "Laxmi"),
])
def test_spellings_of_one_name_are_still_accepted(a, b):
    assert match(a, b).band == "high", match(a, b)


def test_a_firm_with_a_slip_is_reviewed_under_the_firm_cap():
    for a, b in [("M/s Rajesh", "Ramesh"), ("M/s Praveen", "Praveena"), ("M/s Ramesh K", "Ramessh K"), ("M/s ರಮೇಶ", "ರಾಜೇಶ")]:
        assert match(a, b).score <= 0.6, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("Kumari Lakshmi", "Lakshmi D/o Kumar"), ("Kumari Lakshmi W/o Ravi", "Lakshmi W/o Ravi Kumar"),
    ("Kumari Lakshmi", "Lakshmi, Ravi Kumar"), ("Kumari Lakshmi", "Lakshmi C/o Kumar Granites"),
])
def test_kumari_check_reads_only_the_persons_own_name(a, b):
    assert match(a, b).band == "high", match(a, b)


@pytest.mark.parametrize("a, b, score", [
    ("Kumar Swamy", "Kumari Swamy", 0.6), ("ಕುಮಾರಿ ಸ್ವಾಮಿ", "ಕುಮಾರ ಸ್ವಾಮಿ", 0.6),       # Kumar against Kumari
    ("Shantha", "Shanti", 0.75), ("Shanta", "Shanthi", 0.75), ("ಶಾಂತ", "Shanti", 0.75),  # a final a/i, by sound
    ("Jayram", "Jayaraj", 0.55), ("Lourdu Selvam", "Lourdes Selvam", 0.38),               # dropped vowels: a slip
])
def test_final_round_fixes(a, b, score):
    assert match(a, b).score == score, match(a, b)


def test_accept_levels():
    from namematch import ACCEPT_LEVELS
    assert ACCEPT_LEVELS == {"relaxed": 0.65, "standard": 0.8, "strict": 0.95}
    r = match("Nagaraj", "Nataraj")                          # 0.75: medium
    assert r.level == "standard" and not r.accepted
    assert match("Nagaraj", "Nataraj", level="relaxed").accepted
    r = match("Ramesh Kumar", "Ramesh Kumaar", level="strict")
    assert r.accepted and r.score == match("Ramesh Kumar", "Ramesh Kumaar").score   # the score does not change
    assert not match("Kulkarmi", "Kulkarni", level="strict").accepted
    assert covers("Ravi & Sita", "Sita, Ravi", level="strict").accepted
    with pytest.raises(ValueError):
        match("a", "b", level="loose")


@pytest.mark.parametrize("a, b, score", [
    ("Mallesh", "Mahesh", 0.38), ("ಗಣೇಶ್", "ಗಿರೀಶ್", 0.38), ("Anil Kumar", "Sunil Kumar", 0.38),  # two names apart
    ("Siddhant Shetty", "Siddharth Shetty", 0.38), ("Zaheer", "Zameer", 0.55),                  # a letter apart: 0.55
    ("Kumari Swamy", "Ravi alias Kumar Swamy", 0.6), ("Ravi alias Kumari Swamy", "Kumar Swamy", 0.6),
])
def test_real_names_as_written_and_aliases(a, b, score):
    assert match(a, b).score == score, match(a, b)


def test_kumari_alias_of_hers_does_not_switch_the_check_off():
    for a, b in [("Kumari Swamy alias Ravi Kumar", "Kumar Swamy"), ("Kumari Swamy alias Kumar Raju", "Kumar Swamy")]:
        assert match(a, b).score == 0.6, match(a, b)


@pytest.mark.parametrize("a, b", [
    ("ROBERT D LOBO", "ರಾಬರ್ಟ್ ಡಿ ಲೋಬೊ"), ("Haidar Ali", "Hyder Ali"), ("Aayisha Banu", "Ayesha Banu"), ("Michael", "Maikal"),
])
def test_spelling_groups_added_in_1_0_0(a, b):
    assert match(a, b).band == "high", match(a, b)


@pytest.mark.parametrize("a, b", [("Jaan", "John"), ("Sam", "Syaam"), ("Rahman", "Rehaman")])
def test_ambiguous_renderings_are_not_grouped(a, b):
    assert match(a, b).score < 0.8, match(a, b)


def test_gender_by_standard_spelling():
    assert match("Syed", "Sayeeda").score < 0.8               # Sayeeda is a spelling of Syeda, the woman's Syed
    assert match("Syeda Begum", "Sayeeda Begum").band == "high"
    assert match("Syed Ali", "Sayeed Ali").band == "high"
