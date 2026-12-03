"""Switches for the live rules, all on in production.

Each switch turns one rule on or off, so its effect on a labelled set of name pairs can be measured
alone. Rules that a sealed evaluation set showed to add false accepts, or to bring no measurable
benefit, were deleted rather than left switched off. The Kannada / English rules came in v0.5.0, from
name pairs in Karnataka's property records, each kept only after a sealed evaluation set confirmed it.
v0.6.0 simplified the rules after an audit that switched every rule off in turn: rules that changed
almost no decision were deleted, and two narrow review-only rules became one, vowel_slip.
v1.0.0 made the score a confidence: names a slip of a letter or two apart, or spaced differently, are never
called different, and the bands are high, medium, low and very_low; one costed review floor replaced five
narrower review rules, and a word too far from the other side's to accept on sends the pair to a check.
"""

ON = {
    "vowel_drop": True,          # 'kumr' ~ 'kumar'
    "short_floor": True,         # short names need near-identity: kamala != komal
    "word_conflict": True,       # leftover initial vs an unexplained word ('Pallavi Ramappa K' vs 'K B Ramappa')
    "firm_cap": True,            # 'M/s <person>' vs the person capped at 0.6
    "holder_for": True,          # '<agent> GPA holder for <owner>'
    "spelled_initials": True,    # 'EM' = M
    "relative_explains": True,   # extra word that is the other side's S/o name
    "relative_conflict": True,   # different fathers / relation kinds / initials vs father
    # v0.5.0: Kannada / English rules from name pairs in Karnataka's property records.
    "kannada_jna": True,        # ಜ್ಞ (and its misspelling ಜ್ಙ) is gn or jn in English; a word-initial jn is gn (jnana ~ gnana)
    "ow_vowel": True,           # 'ow' before a consonant is 'au': sowmya ~ saumya, gowri ~ gauri
    "y_vowel": True,            # 'y' between consonants is 'ai': shylaja ~ shailaja
    "script_split": True,       # 'Kಲಕ್ಷ್ಮಿ' -> 'K ಲಕ್ಷ್ಮಿ': a word that changes script is two words
    "cross_script": True,       # a Kannada word against an English one: final a is gender-neutral
    "cross_readings": True,      # a Kannada word also read without the y of ಯಾ (ದ್ಯಾಸ್ ~ Das) and with m for its nasal (ಹಂಸ ~ Hamsa)
    "mined_variants": True,     # rules.toml variants.mined_groups: rao ~ raav, naidu ~ naaydu, begum ~ begam, ...
    # v0.6.0
    "comma_initials": True,     # 'MEERA,K,BHAT': a comma beside initials joins one name instead of splitting owners
    "father_initial_fit": True, # an initial explained by one of the person's own words is not checked against the father
    "carried_name": True,       # 'REKHA MAHESH KULKARNI' ~ 'Mahesh Kulkarni': her name before his is a relative -> review
    # v1.0.0: names that must match themselves (an audit matched every real name against itself)
    "keep_name_word": True,     # 'SELVI B', 'BABY K': a title-or-name word stays when only initials would be left
    "owner_fallback": True,     # a string whose every word went to a representative or alias clause names that person
    "title_splits_owners": True,  # 'Mr VIKRAM S Mrs MEGHANA P D': Mr / Mrs / Smt inside a name starts the next owner
    "joined_owners": True,      # owners written together on one side and apart on the other ('NIKHIL RANE POOJA RANE')
    "typo_word": True,          # one word after the given name slipped into a spelling that is no real name (Kulkarmi / Kulkarni)
    "same_unread_text": True,   # the same text in a script the matcher does not read (Telugu, Devanagari) is the same
    "kannada_abbrev": True,     # ಡಾ|| and ಮೆ|| written 'DA//', 'DA||', 'ME||' are Dr and M/s
    "role_words": True,         # Anubhavadara (occupant), Occupier: a role, not a name
    "org_person": True,         # a company misspelt on one side ('SUNLINE HOLIDINGS') against the company: the same words
    "titled_final_a": True,     # 'Mrs T R SAMEERA' vs 'T R SAMEER': a final a on a woman's recorded name is her own name
    "spaced_same": True,        # the same letters spaced differently, or a dropped Sri that was part of the name: accept
    "final_a_review": True,     # names a final a apart: 0.70 (likely same, check); no gender clash when the record states one gender
    "company_name_review": True,  # a company against a name that matches it: 0.64 (check)
    "ocr_slip": True,           # a word misread from handwriting (u/v, l/i/t, r/n, rn/m) into no real name: accept, any word
    "raw_letters_review": True,  # the raw strings' letters the same or a slip of one or two apart: never very low (0.64 / 0.50)
    "final_i_gender": True,     # a final i added or put for a final a, the tables calling it a woman's name: Mahadev / Mahadevi
    "sound_review": True,       # the names by sound, or most letters, or every word of the shorter name, nearly alike: 0.55 / 0.45 (check)
    "review_words": True,       # a word taken as one but costed 15% apart, or two real names a hard letter apart: capped at 0.75 (check)
}
