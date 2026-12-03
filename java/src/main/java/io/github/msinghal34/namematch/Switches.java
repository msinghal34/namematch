package io.github.msinghal34.namematch;

/** The live rules, all on; mirrors switches.py in the Python library. */
final class Switches {
    private Switches() {
    }

    static final boolean VOWEL_DROP = true;          // 'kumr' ~ 'kumar'
    static final boolean SHORT_FLOOR = true;         // short names need near-identity: kamala != komal
    static final boolean WORD_CONFLICT = true;       // leftover initial vs an unexplained word ('Pallavi Ramappa K' vs 'K B Ramappa')
    static final boolean FIRM_CAP = true;            // 'M/s <person>' vs the person capped at 0.6
    static final boolean HOLDER_FOR = true;          // '<agent> GPA holder for <owner>'
    static final boolean SPELLED_INITIALS = true;    // 'EM' = M
    static final boolean RELATIVE_EXPLAINS = true;   // extra word that is the other side's S/o name
    static final boolean RELATIVE_CONFLICT = true;   // different fathers / relation kinds / initials vs father
    // v0.5.0: Kannada / English rules from name pairs in Karnataka's property records.
    static final boolean KANNADA_JNA = true;         // ಜ್ಞ (and ಜ್ಙ) is gn or jn in English; a word-initial jn is gn (jnana ~ gnana)
    static final boolean OW_VOWEL = true;            // 'ow' before a consonant is 'au': sowmya ~ saumya, gowri ~ gauri
    static final boolean Y_VOWEL = true;             // 'y' between consonants is 'ai': shylaja ~ shailaja
    static final boolean SCRIPT_SPLIT = true;        // 'Kಲಕ್ಷ್ಮಿ' -> 'K ಲಕ್ಷ್ಮಿ': a word that changes script is two words
    static final boolean CROSS_SCRIPT = true;        // a Kannada word against an English one: final a is gender-neutral
    static final boolean CROSS_READINGS = true;      // a Kannada word also read without the y of ಯಾ (ದ್ಯಾಸ್ ~ Das) and with m for its nasal (ಹಂಸ ~ Hamsa)
    static final boolean MINED_VARIANTS = true;      // rules.toml variants.mined_groups: rao ~ raav, naidu ~ naaydu, begum ~ begam, ...
    // v0.6.0
    static final boolean COMMA_INITIALS = true;      // 'MEERA,K,BHAT': a comma beside initials joins one name instead of splitting owners
    static final boolean FATHER_INITIAL_FIT = true;  // an initial explained by one of the person's own words is not checked against the father
    static final boolean CARRIED_NAME = true;        // 'REKHA MAHESH KULKARNI' ~ 'Mahesh Kulkarni': her name before his is a relative -> review
    // v1.0.0: names that must match themselves (an audit matched every real name against itself)
    static final boolean KEEP_NAME_WORD = true;      // 'SELVI B', 'BABY K': a title-or-name word stays when only initials would be left
    static final boolean OWNER_FALLBACK = true;      // a string whose every word went to a representative or alias clause names that person
    static final boolean TITLE_SPLITS_OWNERS = true; // 'Mr VIKRAM S Mrs MEGHANA P D': Mr / Mrs / Smt inside a name starts the next owner
    static final boolean JOINED_OWNERS = true;       // owners written together on one side and apart on the other ('NIKHIL RANE POOJA RANE')
    static final boolean TYPO_WORD = true;           // one word after the given name slipped into a spelling that is no real name (Kulkarmi / Kulkarni)
    static final boolean SAME_UNREAD_TEXT = true;    // the same text in a script the matcher does not read (Telugu, Devanagari) is the same
    static final boolean KANNADA_ABBREV = true;      // ಡಾ|| and ಮೆ|| written 'DA//', 'DA||', 'ME||' are Dr and M/s
    static final boolean ROLE_WORDS = true;          // Anubhavadara (occupant), Occupier: a role, not a name
    static final boolean ORG_PERSON = true;          // a company misspelt on one side ('SUNLINE HOLIDINGS') against the company: the same words
    static final boolean TITLED_FINAL_A = true;      // 'Mrs T R SAMEERA' vs 'T R SAMEER': a final a on a woman's recorded name is her own name
    static final boolean SPACED_SAME = true;         // the same letters spaced differently, or a dropped Sri that was part of the name: accept
    static final boolean FINAL_A_REVIEW = true;      // names a final a apart: 0.70 (likely same, check); no gender clash when the record states one gender
    static final boolean COMPANY_NAME_REVIEW = true; // a company against a name that matches it: 0.64 (check)
    static final boolean OCR_SLIP = true;            // a word misread from handwriting (u/v, l/i/t, r/n, rn/m) into no real name: accept, any word
    static final boolean RAW_LETTERS_REVIEW = true;  // the raw strings' letters the same or a slip of one or two apart: never very low (0.64 / 0.50)
    static final boolean FINAL_I_GENDER = true;      // a final i added or put for a final a, the tables calling it a woman's name: Mahadev / Mahadevi
    static final boolean SOUND_REVIEW = true;        // the names by sound, or most letters, or every word of the shorter name, nearly alike: 0.55 / 0.45 (check)
    static final boolean REVIEW_WORDS = true;        // a word taken as one but costed 15% apart, or two real names a hard letter apart: capped at 0.75 (check)
}
