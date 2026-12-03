package io.github.msinghal34.namematch;

import io.github.msinghal34.namematch.Parser.Organisation;
import io.github.msinghal34.namematch.Parser.ParsedName;
import io.github.msinghal34.namematch.Parser.Person;
import io.github.msinghal34.namematch.Parser.Token;
import java.util.ArrayList;
import java.util.BitSet;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;

/**
 * Score how strongly two names denote the same person, the way a revenue officer reads them.
 *
 * <p>The score is evidence-weighted coverage: distinctive words that agree push it up, common words
 * (Kumar, Reddy) count for less, an initial that explains a spelled-out word counts as weak
 * agreement, and two different words in the same name, contradicting initials, or opposite genders
 * pull it down hard.
 */
final class Scorer {
    private Scorer() {
    }

    static final double MATCH_FLOOR = 0.70;   // token similarity below this is "not the same word"
    static final double NEAR_CAP = 0.64;      // the most a near pair can score: "needs a check", never accepted
    static final double INITIAL_CONFLICT = 0.6;   // per pair of initials that disagree: the same given name with another father
    static final double TYPO_SIM = 0.8;           // a word off by a letter or two when every other word is the same
    static final double FIRM_CAP = 0.6;           // a firm or company against a person of the same name: never accepted
    static final double CARRIED_CAP = 0.6;        // her name in front of his (Rekha Mahesh Kulkarni / Mahesh Kulkarni): a relative
    /** A part counts as common from 25 sightings per 153,218 persons: the sample the weights were tuned on. */
    private static final double COMMON_RATE = 25.0 / 153_218;

    private static final class Table {
        final java.util.Map<String, Integer> freq;
        final double common;
        final int top;

        Table(Rules.Freq f) {
            this.freq = f.counts;
            this.common = f.persons != 0 ? COMMON_RATE * f.persons : 25;
            int max = 1;
            boolean any = false;
            for (int n : f.counts.values()) {
                max = any ? Math.max(max, n) : n;
                any = true;
            }
            this.top = max;
        }
    }

    /** The frequency table, worked out once. */
    private static final Table TABLE = new Table(Rules.TOKEN_FREQ);

    /** 1.0 for a distinctive word, down to 0.35 for the commonest (kumar). */
    static double weight(String token) {
        int n = TABLE.freq.getOrDefault(Phonetic.key(token), 0);
        if (n <= TABLE.common) {
            return 1.0;
        }
        return WEIGHTS.computeIfAbsent(n, k -> {
            // Rounded to 9 decimals so that a last-bit difference between platforms' log (macOS, glibc, Java) can
            // never change a weight; every weight in the table is far from a 9-decimal rounding boundary.
            return Py.round(1.0 - 0.65 * Math.log(k / TABLE.common) / Math.log(TABLE.top / TABLE.common), 9);
        });
    }

    /** The weight for each count seen: Py.round is exact but slow, and the counts are few. */
    private static final java.util.concurrent.ConcurrentHashMap<Integer, Double> WEIGHTS =
        new java.util.concurrent.ConcurrentHashMap<>();

    private static final class Unit {
        final BitSet idx;
        final String text;
        final double w;
        final boolean kn;       // some word of it came from Kannada script

        Unit(BitSet idx, String text, double w, boolean kn) {
            this.idx = idx;
            this.text = text;
            this.w = w;
            this.kn = kn;
        }

        int size() {
            return idx.cardinality();
        }
    }

    /** Each full word, plus runs of 2-3 adjacent full words joined (for 'Sura Narayana' ~ 'Suranarayana'). */
    private static List<Unit> units(List<Token> tokens) {
        List<Unit> out = new ArrayList<>();
        int n = tokens.size();
        for (int i = 0; i < n; i++) {
            Token t = tokens.get(i);
            if (t.initial) {
                continue;
            }
            BitSet one = new BitSet();
            one.set(i);
            out.add(new Unit(one, t.text, weight(t.text), t.kn));
            for (int j = i + 2; j <= i + 3; j++) {
                if (j > n) {
                    continue;
                }
                boolean allFull = true;
                boolean kn = false;
                StringBuilder text = new StringBuilder();
                double w = 0;
                for (int k = i; k < j; k++) {
                    Token x = tokens.get(k);
                    allFull &= !x.initial;
                    kn |= x.kn;
                    text.append(x.text);
                    w = k == i ? weight(x.text) : Math.max(w, weight(x.text));
                }
                if (allFull) {
                    BitSet run = new BitSet();
                    run.set(i, j);
                    out.add(new Unit(run, text.toString(), w, kn));
                }
            }
        }
        return out;
    }

    private static final class Candidate {
        final double s;
        final int size;
        final Unit x;
        final Unit y;

        Candidate(double s, int size, Unit x, Unit y) {
            this.s = s;
            this.size = size;
            this.x = x;
            this.y = y;
        }
    }

    static final class Scored {
        final double score;
        final List<String> reasons;
        final double conflict;      // weight of the words that disagree (scoreTokens only)
        final double extra;         // weight of the words on one side only (scoreTokens only)
        final List<ReviewWord> reviewWords;     // words taken as one but too far apart to accept on (scoreTokens only)

        Scored(double score, List<String> reasons) {
            this(score, reasons, 0.0, 0.0, List.of());
        }

        Scored(double score, List<String> reasons, double conflict, double extra, List<ReviewWord> reviewWords) {
            this.score = score;
            this.reasons = reasons;
            this.conflict = conflict;
            this.extra = extra;
            this.reviewWords = reviewWords;
        }
    }

    /** A cap reviewWord set on a matched word pair: Python's (cap, x, y) tuple, ordered the same way. */
    static final class ReviewWord implements Comparable<ReviewWord> {
        final double cap;
        final String x;
        final String y;

        ReviewWord(double cap, String x, String y) {
            this.cap = cap;
            this.x = x;
            this.y = y;
        }

        @Override
        public int compareTo(ReviewWord o) {
            int c = Double.compare(cap, o.cap);
            if (c != 0) {
                return c;
            }
            c = compareCodePoints(x, o.x);
            return c != 0 ? c : compareCodePoints(y, o.y);
        }

        @Override
        public boolean equals(Object o) {
            return o instanceof ReviewWord && compareTo((ReviewWord) o) == 0;
        }

        @Override
        public int hashCode() {
            return java.util.Objects.hash(cap, x, y);
        }
    }

    private static final Set<String> FEMALE_WORDS =
        Set.of("kumari", "devi", "bai", "begum", "rani", "ben", "kaur", "bee", "bibi", "amma");

    /** One English-written word is the other plus a final a (Vineet / Vineeta, Vasanth / Vasantha). */
    static boolean finalA(String x, String y) {
        return Math.min(x.length(), y.length()) >= 3 && (x.equals(y + "a") || y.equals(x + "a"));
    }

    private static final String[][] OCR_PAIRS = {{"rn", "m"}, {"cl", "d"}, {"ii", "u"}};
    private static final String OCR_FROM = "ultrhe0158";
    private static final String OCR_TO = "viinbcoisb";

    /** The word with letters that handwriting OCR confuses made the same (u v, l i t, r n, rn m, cl d, h b, e c). */
    static String ocrKey(String word) {
        for (String[] ab : OCR_PAIRS) {
            word = word.replace(ab[0], ab[1]);
        }
        StringBuilder out = new StringBuilder(word.length());
        for (int i = 0; i < word.length(); i++) {
            char c = word.charAt(i);
            int k = OCR_FROM.indexOf(c);
            out.append(k >= 0 ? OCR_TO.charAt(k) : c);
        }
        return out.toString();
    }

    private static boolean anyFemaleWord(List<Token> tokens) {
        for (Token t : tokens) {
            if (FEMALE_WORDS.contains(t.text)) {
                return true;
            }
        }
        return false;
    }

    /** The word's gender, when it has one, is not the one the other side's record states. */
    private static boolean againstRecord(String word, String recorded) {
        String g = Phonetic.genderOf(word);
        return !recorded.isEmpty() && !g.isEmpty() && !g.equals(recorded);
    }

    /** A man's name: by the gender table or a male ending, and the -gowda / -gouda compounds (Channegowda). */
    private static boolean maleWord(String word) {
        return Phonetic.genderOf(word).equals("m") || (word.length() > 6 && (word.endsWith("gowda") || word.endsWith("gouda")));
    }

    static final double REVIEW_WORD = 0.75;       // a word taken as the other side's but too far from it to accept on: likely the same, check
    private static final double REVIEW_RATIO = 0.15; // costed distance of the sound keys over the longer key: at 0.15 or more, 79% of accepts were right

    /**
     * The most a pair may score when two words the rules took as one are not close enough to accept a name on (0 for
     * no limit). 0.75 when their sound keys differ by a costed 15% of their length or more (English only), or when
     * both are real names a hard letter apart (Nagaraj / Nataraj) or a final a and i apart (Shanta / Shanti). 0.60
     * for an i added to a man's name that ends in a consonant, making another real name (Jayanth / Jayanthi). Not a
     * misread the OCR rule found, and not words longer than the review net compares.
     */
    private static double reviewWord(Unit x, Unit y, double s) {
        if (!Switches.REVIEW_WORDS || s >= 0.95 || (s == 0.9 && ocrKey(x.text).equals(ocrKey(y.text)))
                || Math.max(x.text.length(), y.text.length()) > NET_MAX) {
            return 0.0;
        }
        String a = x.text.length() <= y.text.length() ? x.text : y.text;
        String b = x.text.length() <= y.text.length() ? y.text : x.text;
        if (a.length() >= 3 && b.equals(a + "i") && "aeiouy".indexOf(a.charAt(a.length() - 1)) < 0
                && Phonetic.genderOf(a).equals("m") && realName(b)) {
            return GENDER_ENDING;           // a man's name and a real name made from it with an i (Jayanth / Jayanthi)
        }
        String kx = Phonetic.rawKey(x.text);
        String ky = Phonetic.rawKey(y.text);
        double byKey = slipCost(kx, ky);
        double byText = slipCost(x.text, y.text);
        if (!x.kn && !y.kn && Math.min(byKey / Math.max(Math.max(kx.length(), ky.length()), 1),
                byText / Math.max(Math.max(x.text.length(), y.text.length()), 1)) >= REVIEW_RATIO) {
            return REVIEW_WORD;
        }
        String sx = sound(x.text);          // Shantha and ಶಾಂತ both read santa
        String sy = sound(y.text);
        if (realName(x.text) && realName(y.text) && (Math.min(byKey, byText) >= 1 || (sx.length() == sy.length()
                && !sx.isEmpty() && sx.substring(0, sx.length() - 1).equals(sy.substring(0, sy.length() - 1))
                && aiPair(sx.charAt(sx.length() - 1), sy.charAt(sy.length() - 1))))) {
            return REVIEW_WORD;
        }
        return 0.0;
    }

    /** Cap a score at the lowest limit reviewWord set for its words, with the reason. */
    private static Scored reviewCap(double s, List<String> reasons, List<ReviewWord> reviewWords) {
        if (reviewWords.isEmpty()) {
            return new Scored(s, reasons);
        }
        ReviewWord low = Collections.min(reviewWords);
        if (s <= low.cap) {
            return new Scored(s, reasons);
        }
        String why = low.cap < REVIEW_WORD ? "may be a gender: needs a check" : "may be another name: likely the same, check";
        return new Scored(low.cap, plus(reasons, low.x + "~" + low.y + " " + why));
    }

    /** A real name, as written or with a Kannada reading's long vowels made short (naagaraaj is nagaraj). */
    private static boolean realName(String word) {
        return Rules.NAME_WORDS.contains(word) || Rules.NAME_WORDS.contains(Py.sub(DOUBLED_LETTER, word, m -> m.group(1)));
    }

    private static boolean bothRealNames(String x, String y) {
        return Rules.NAME_WORDS.contains(x) && Rules.NAME_WORDS.contains(y);
    }

    /** The unit is exactly the one token at index i (Python's x.idx == {i}). */
    private static boolean isOnly(Unit u, Integer i) {
        return i != null && u.size() == 1 && u.idx.get(i);
    }

    /** Word similarity; a Kannada-written word against an English-written one uses Phonetic.crossSimilarity. */
    private static double similar(String x, boolean xKn, String y, boolean yKn, String recorded) {
        if (Switches.CROSS_SCRIPT && xKn != yKn) {
            String k = xKn ? x : y;
            String latin = xKn ? y : x;
            String g = Phonetic.genderOf(latin);
            // The gender the Kannada side's record states (Smt, W/o, D/o, kom) is not overridden by its readings.
            if (!recorded.isEmpty() && !g.isEmpty() && !g.equals(recorded)) {
                return Phonetic.similarity(k, latin);
            }
            return Phonetic.crossSimilarity(k, latin);
        }
        return Phonetic.similarity(x, y);
    }

    private static boolean genderClash(Token x, Token y) {
        if (Switches.CROSS_SCRIPT && x.kn != y.kn) {
            return x.kn ? Phonetic.crossGenderConflict(x.text, y.text) : Phonetic.crossGenderConflict(y.text, x.text);
        }
        return Phonetic.genderConflict(x.text, y.text);
    }

    private static double total(List<Integer> idx, List<Token> tokens) {
        double t = 0.0;
        for (int i : idx) {
            t += weight(tokens.get(i).text);
        }
        return t;
    }

    private static List<Integer> indices(List<Token> tokens, boolean initial, BitSet used) {
        List<Integer> out = new ArrayList<>();
        for (int i = 0; i < tokens.size(); i++) {
            if (tokens.get(i).initial == initial && !used.get(i)) {
                out.add(i);
            }
        }
        return out;
    }

    private static Integer firstFull(List<Token> tokens) {
        for (int i = 0; i < tokens.size(); i++) {
            if (!tokens.get(i).initial) {
                return i;
            }
        }
        return null;
    }

    static Scored scoreTokens(List<Token> a, List<Token> b, List<Token> relA, List<Token> relB) {
        return scoreTokens(a, b, relA, relB, "", "", true);
    }

    static Scored scoreTokens(List<Token> a, List<Token> b, List<Token> relA, List<Token> relB,
                              String genderA, String genderB, boolean typos) {
        List<String> reasons = new ArrayList<>();
        List<Unit> ua = units(a);
        List<Unit> ub = units(b);
        List<Candidate> candidates = new ArrayList<>();
        Integer givenA = givenIndex(a);
        Integer givenB = givenIndex(b);
        // The record states the same gender for both (titles or relations, or a female word such as Kumari or Devi
        // on both sides): then a final a is only spelling ('SUDHIR KUMARI' / 'SUDHIRA KUMARI').
        boolean sameGender = Switches.FINAL_A_REVIEW && ((!genderA.isEmpty() && genderA.equals(genderB))
            || (anyFemaleWord(a) && anyFemaleWord(b)));
        for (Unit x : ua) {
            for (Unit y : ub) {
                if (x.size() > 1 && y.size() > 1) {
                    continue;
                }
                String recorded = x.kn ? genderA : genderB;     // the gender the Kannada side's record states
                double s = similar(x.text, x.kn, y.text, y.kn, recorded);
                boolean single = x.size() == 1 && y.size() == 1;
                if (Switches.TITLED_FINAL_A && s != 0 && isOnly(x, givenA) && isOnly(y, givenB) && !x.kn && !y.kn
                        && herFinalA(x.text, genderA, y.text, genderB)) {
                    s = 0.0;
                }
                if (Switches.OCR_SLIP && MATCH_FLOOR <= s && s < 0.9 && single && !x.kn && !y.kn
                        && ocrKey(x.text).equals(ocrKey(y.text)) && !bothRealNames(x.text, y.text)) {
                    s = 0.9;            // a near spelling that is also a handwriting misread ('KVNDAPUR' / 'Kundapur')
                }
                if (sameGender && s < 0.95 && single && finalA(x.text, y.text)) {
                    s = 0.95;
                }
                if (s >= MATCH_FLOOR) {
                    candidates.add(new Candidate(s, x.size() + y.size(), x, y));
                }
            }
        }
        // Highest (similarity, size) first; ties keep their order, as Python's stable sort does.
        candidates.sort((p, q) -> p.s != q.s ? Double.compare(q.s, p.s) : Integer.compare(q.size, p.size));

        BitSet usedA = new BitSet();
        BitSet usedB = new BitSet();
        double matchedMass = 0.0;
        double matchedW = 0.0;
        int sameWords = 0;          // single words matched as the same spelling or a variant of it (0.95 or more)
        List<ReviewWord> reviewWords = new ArrayList<>();   // words taken as one but too far apart to accept on
        for (Candidate c : candidates) {
            if (c.x.idx.intersects(usedA) || c.y.idx.intersects(usedB)) {
                continue;
            }
            usedA.or(c.x.idx);
            usedB.or(c.y.idx);
            double w = (c.x.w + c.y.w) / 2;
            matchedMass += c.s * w;
            matchedW += w;
            if (c.x.size() == 1 && c.y.size() == 1 && c.s >= 0.95) {
                sameWords++;
            }
            if (!c.x.text.equals(c.y.text)) {
                reasons.add(c.x.text + "~" + c.y.text + " " + Py.fixed(c.s, 2));
                double cap = reviewWord(c.x, c.y, c.s);
                if (cap != 0) {
                    reviewWords.add(new ReviewWord(cap, c.x.text, c.y.text));
                }
            }
        }

        List<Integer> freeA = indices(a, false, usedA);
        List<Integer> freeB = indices(b, false, usedB);
        List<Integer> initA = indices(a, true, usedA);
        List<Integer> initB = indices(b, true, usedB);

        // Initials against initials of the same letter.
        int agreed = 0;
        for (Integer i : new ArrayList<>(initA)) {
            for (int k = 0; k < initB.size(); k++) {
                Integer j = initB.get(k);
                Token ti = a.get(i);
                Token tj = b.get(j);
                // A Kannada ಎ initial is the English letter A, but is written E by sound ('e. venkata' / 'ಎ. ವೆಂಕಟ').
                if (ti.text.equals(tj.text) || (ti.kn != tj.kn && !ti.text.equals(tj.text)
                        && (ti.text.equals("a") || ti.text.equals("e")) && (tj.text.equals("a") || tj.text.equals("e")))) {
                    initA.remove(i);
                    initB.remove(k);
                    agreed++;
                    break;
                }
            }
        }

        Integer firstA = firstFull(a);
        Integer firstB = firstFull(b);

        // Initials that explain a spelled-out word on the other side ('K' ~ 'Krishnamurthy').
        double explainedW = 0.0;
        Object[][] explainSides = {{initA, a, freeB}, {initB, b, freeA}};
        for (Object[] row : explainSides) {
            @SuppressWarnings("unchecked") List<Integer> inits = (List<Integer>) row[0];
            @SuppressWarnings("unchecked") List<Token> side = (List<Token>) row[1];
            @SuppressWarnings("unchecked") List<Integer> otherFree = (List<Integer>) row[2];
            List<Token> other = side == a ? b : a;
            for (Integer i : new ArrayList<>(inits)) {
                for (int k = 0; k < otherFree.size(); k++) {
                    Integer j = otherFree.get(k);
                    if (Phonetic.initialOf(other.get(j).text).contains(side.get(i).text)) {
                        inits.remove(i);
                        otherFree.remove(k);
                        explainedW += weight(other.get(j).text);
                        reasons.add(side.get(i).text.toUpperCase(Locale.ROOT) + ".=" + other.get(j).text);
                        break;
                    }
                }
            }
        }

        // A word on one side that is the other side's recorded relative ('PRABHAKARA K NARASIMHA' vs
        // 'PRABHAKARA K S/O K NARASIMHA'): the father's name appended, not a different person. Only
        // when the person who carries the relative was matched by their own given name.
        if (Switches.RELATIVE_EXPLAINS) {
            boolean carrierB = firstB != null && usedB.get(firstB);
            boolean carrierA = firstA != null && usedA.get(firstA);
            Object[][] relSides = {{a, freeA, relB, carrierB}, {b, freeB, relA, carrierA}};
            for (Object[] row : relSides) {
                if (!(Boolean) row[3]) {
                    continue;
                }
                @SuppressWarnings("unchecked") List<Token> side = (List<Token>) row[0];
                @SuppressWarnings("unchecked") List<Integer> free = (List<Integer>) row[1];
                @SuppressWarnings("unchecked") List<Token> rel = (List<Token>) row[2];
                List<String> relWords = new ArrayList<>();
                for (Token t : rel) {
                    if (!t.initial) {
                        relWords.add(t.text);
                    }
                }
                for (Integer i : new ArrayList<>(free)) {
                    for (String r : relWords) {
                        if (Phonetic.similarity(side.get(i).text, r) >= MATCH_FLOOR) {
                            free.remove(i);
                            explainedW += weight(side.get(i).text);
                            reasons.add(side.get(i).text + "=relative");
                            break;
                        }
                    }
                }
            }
        }

        int initConflicts = Math.min(initA.size(), initB.size());
        // An initial left over on one side while the other side still has an unexplained word:
        // 'Kavya Thimmappa K' vs 'K B Thimmappa' - B. should have been Kavya and is not.
        int wordConflicts = 0;
        if (Switches.WORD_CONFLICT && initConflicts == 0) {
            wordConflicts = Math.min(initA.size(), freeB.size()) + Math.min(initB.size(), freeA.size());
        }
        int missingInits = Math.max(initA.size(), initB.size()) - initConflicts - wordConflicts;
        if (missingInits != 0) {
            List<String> letters = new ArrayList<>();
            for (int i : initA) {
                letters.add(a.get(i).text.toUpperCase(Locale.ROOT));
            }
            for (int j : initB) {
                letters.add(b.get(j).text.toUpperCase(Locale.ROOT));
            }
            reasons.add("initials on one side only: " + String.join(" ", letters));
        }

        if (Switches.TYPO_WORD && typos && freeA.size() == 1 && freeB.size() == 1 && sameWords >= 1) {
            // One word left on each side after the given name, everything else the same: a typing slip when the
            // two spellings are not both real names (name_words.tsv), they start and end with the same letter,
            // and they differ only in vowels or by a letter or two. Never the given name, nor a relative's name.
            Token x = a.get(freeA.get(0));
            Token y = b.get(freeB.get(0));
            // 'Nithin Kumar' vs 'Smt Nithin Kuvar': a man's word against a record that says woman is no slip.
            boolean againstRecord = againstRecord(x.text, genderB) || againstRecord(y.text, genderA);
            boolean given = freeA.get(0).equals(givenA) || freeB.get(0).equals(givenB);
            if (!given && !bothRealNames(x.text, y.text) && !againstRecord && !x.kn && !y.kn && Math.min(x.text.length(), y.text.length()) >= 4
                    && x.text.charAt(0) == y.text.charAt(0)
                    && x.text.charAt(x.text.length() - 1) == y.text.charAt(y.text.length() - 1)
                    && !genderClash(x, y) && Phonetic.ratio(x.text, y.text) >= 0.8) {
                double w = (weight(x.text) + weight(y.text)) / 2;
                matchedMass += TYPO_SIM * w;
                matchedW += w;
                freeA = new ArrayList<>();
                freeB = new ArrayList<>();
                reasons.add(x.text + "~" + y.text + " a typing slip");
            }
        }
        if (Switches.OCR_SLIP && typos && freeA.size() == 1 && freeB.size() == 1 && (sameWords >= 1 || agreed >= 1)) {
            // A letter misread from handwriting, in any word, the given name too: the words differ only by letters
            // an OCR engine confuses and the misread one is no real name. Two real names stay apart.
            Token x = a.get(freeA.get(0));
            Token y = b.get(freeB.get(0));
            if (!x.kn && !y.kn && !x.text.equals(y.text) && Math.min(x.text.length(), y.text.length()) >= 4
                    && ocrKey(x.text).equals(ocrKey(y.text)) && !bothRealNames(x.text, y.text) && !genderClash(x, y)) {
                double w = (weight(x.text) + weight(y.text)) / 2;
                matchedMass += TYPO_SIM * w;
                matchedW += w;
                freeA = new ArrayList<>();
                freeB = new ArrayList<>();
                reasons.add(x.text + "~" + y.text + " misread letters");
            }
        }
        boolean genderClash = false;
        for (int i : freeA) {
            for (int j : freeB) {
                if (!(sameGender && finalA(a.get(i).text, b.get(j).text)) && genderClash(a.get(i), b.get(j))) {
                    genderClash = true;
                    break;
                }
            }
            if (genderClash) {
                break;
            }
        }
        double massA = total(freeA, a);
        double massB = total(freeB, b);
        double conflict = !freeA.isEmpty() && !freeB.isEmpty() ? Math.min(massA, massB) : 0.0;
        double extra = Math.max(massA, massB) - conflict;

        if (matchedW == 0) {
            if (genderClash) {
                reasons.add("gender conflict");
            }
            return new Scored(0.0, reasons, conflict, extra, reviewWords);
        }

        // An extra word on one side (surname, father's name) costs less than a word that disagrees.
        double denominator = matchedW + conflict + extra * 0.4 + explainedW * 0.08 + missingInits * 0.08;
        double score = matchedMass / denominator;
        if (conflict != 0) {
            score *= 0.55;
            List<String> names = new ArrayList<>();
            for (int i : freeA) {
                names.add(a.get(i).text);
            }
            names.add("/");
            for (int j : freeB) {
                names.add(b.get(j).text);
            }
            reasons.add("differs: " + String.join(" ", names));
        } else if (extra != 0) {
            List<String> names = new ArrayList<>();
            for (int i : freeA) {
                names.add(a.get(i).text);
            }
            for (int j : freeB) {
                names.add(b.get(j).text);
            }
            reasons.add("extra: " + String.join(" ", names));
        }
        if (initConflicts != 0) {
            score *= Math.pow(INITIAL_CONFLICT, initConflicts);
            reasons.add("initials differ (" + initConflicts + ")");
        }
        if (wordConflicts != 0) {
            // Milder when the given names (leading words) agree: 'Raghunandan B K' vs 'Raghunandan Venugopal Sharma'.
            boolean givenAgree = firstA != null && usedA.get(firstA) && firstB != null && usedB.get(firstB);
            score *= Math.pow(givenAgree ? 0.85 : 0.5, wordConflicts);
            reasons.add("initial does not fit a word (" + wordConflicts + ")");
        }
        if (genderClash) {
            score = Math.min(score, 0.2);
            reasons.add("gender conflict");
        }
        if (Switches.CARRIED_NAME && score > CARRIED_CAP) {
            // 'REKHA MAHESH KULKARNI' vs 'Mahesh Kulkarni', 'PRIYA ARVIND' vs 'ARVIND P': a woman's own name,
            // unmatched or only an initial's, in front of a man's name that matches the other side's given
            // name. She carries her husband's or father's name; she is not him. Not when her name and the next
            // word are together a man's name the records list: 'LAKSHMI NARAYANA' vs 'L NARAYANA' is one man
            // (the records only, not an ending: Vandana + Nandkumar ends in -kumar but is no name).
            Object[][] sides = {{a, usedA, firstA, usedB, firstB, b}, {b, usedB, firstB, usedA, firstA, a}};
            for (Object[] row : sides) {
                @SuppressWarnings("unchecked") List<Token> side = (List<Token>) row[0];
                BitSet used = (BitSet) row[1];
                Integer first = (Integer) row[2];
                BitSet oUsed = (BitSet) row[3];
                Integer oFirst = (Integer) row[4];
                @SuppressWarnings("unchecked") List<Token> other = (List<Token>) row[5];
                if (first == null || used.get(first) || oFirst == null || !oUsed.get(oFirst)) {
                    continue;
                }
                Integer nxt = null;
                for (int i = first + 1; i < side.size(); i++) {
                    if (!side.get(i).initial) {
                        nxt = i;
                        break;
                    }
                }
                if (nxt != null && "m".equals(Rules.NAME_GENDER.get(Phonetic.genderKey(side.get(first).text + side.get(nxt).text)))) {
                    continue;
                }
                boolean hisNameMatched = false;
                for (int i = used.nextSetBit(0); i >= 0; i = used.nextSetBit(i + 1)) {
                    hisNameMatched |= !side.get(i).initial && maleWord(side.get(i).text);
                }
                if (Phonetic.genderOf(side.get(first).text).equals("f") && !Phonetic.genderOf(other.get(oFirst).text).equals("f")
                        && hisNameMatched) {
                    score = CARRIED_CAP;
                    reasons.add(side.get(first).text + " carries a man's name: a relative");
                    break;
                }
            }
        }
        return new Scored(score, reasons, conflict, extra, reviewWords);
    }

    private static final Set<String> PARENT = Set.of("s/o", "d/o", "bin", "binti", "bint", "son of", "daughter of");
    private static final Set<String> SPOUSE = Set.of("w/o", "h/o", "kom", "kon", "wife of", "husband of");

    private static String kind(String relation) {
        return PARENT.contains(relation) ? "parent" : SPOUSE.contains(relation) ? "spouse" : "";
    }

    /** Words before the given name in Muslim names: in 'MOHAMMED NAWAZ' the given name is the second word. */
    private static final Set<String> NAME_PREFIXES = Set.of("mohammed", "syed", "sheikh", "abdul");

    /** Index of the given name: the first full word, past Mohammed / Md / Syed / Shaik / Abdul. */
    private static Integer givenIndex(List<Token> tokens) {
        Integer firstFull = null;
        for (int i = 0; i < tokens.size(); i++) {
            Token t = tokens.get(i);
            if (t.initial) {
                continue;
            }
            if (firstFull == null) {
                firstFull = i;
            }
            if (!NAME_PREFIXES.contains(Phonetic.canonical(t.text))) {
                return i;
            }
        }
        return firstFull;
    }

    /**
     * 'Mrs T R SAMEERA' vs 'T R SAMEER': her given name is his plus a final a, his ends in a consonant, and the
     * record says the side with the a is a woman while the other side is not. Called for the given names only.
     */
    private static boolean herFinalA(String x, String gx, String y, String gy) {
        if (x.equals(y + "a")) {
            return gx.equals("f") && !gy.equals("f") && "aeiouy".indexOf(y.charAt(y.length() - 1)) < 0;
        }
        if (y.equals(x + "a")) {
            return gy.equals("f") && !gx.equals("f") && "aeiouy".indexOf(x.charAt(x.length() - 1)) < 0;
        }
        return false;
    }

    private static List<String> plus(List<String> reasons, String reason) {
        List<String> out = new ArrayList<>(reasons);
        out.add(reason);
        return out;
    }

    /** Use the recorded relatives as evidence against, not only for, a match. */
    private static Scored relatives(Person p, Person q, double score, List<String> reasons) {
        if (!Switches.RELATIVE_CONFLICT || score == 0) {
            return new Scored(score, reasons);
        }
        String kp = kind(p.relation);
        String kq = kind(q.relation);
        if (!p.relative.isEmpty() && !q.relative.isEmpty() && !kp.isEmpty() && !kq.isEmpty()) {
            // A relative's name must agree: no typing-slip rules.
            double r = scoreTokens(p.relative, q.relative, List.of(), List.of(), "", "", false).score;
            boolean sameInitials = !anyFull(p.relative) && !anyFull(q.relative) && texts(p.relative).equals(texts(q.relative));
            if (kp.equals(kq) && r < 0.35 && !sameInitials) {
                // 'Ramesh S/o Krishna' vs 'Ramesh S/o Gopal': namesakes with different fathers.
                return new Scored(score * 0.5, plus(reasons, "relatives differ"));
            }
            if (!kp.equals(kq) && r >= 0.8) {
                // 'Lakshmi W/o Ramesh' vs 'Lakshmi D/o Ramesh': his wife and his daughter.
                return new Scored(score * 0.5, plus(reasons, "same relative, different relation"));
            }
        }
        // An initial usually stands for the father: 'RAMESH B' vs 'RAMESH S/O KRISHNA'.
        Person[][] orders = {{p, q}, {q, p}};
        for (Person[] xy : orders) {
            Person x = xy[0];
            Person y = xy[1];
            if (!kind(y.relation).equals("parent") || y.relative.isEmpty() || !x.relative.isEmpty()) {
                continue;
            }
            List<String> father = new ArrayList<>();
            for (Token t : y.relative) {
                if (!t.initial) {
                    father.add(t.text);
                }
            }
            Set<String> own = new TreeSet<>(x.initials());
            own.removeAll(y.initials());
            if (Switches.FATHER_INITIAL_FIT && !father.isEmpty() && !own.isEmpty() && !anyFits(own, father.get(0))) {
                // 'S Ganapati' vs 'GANAPATI SHENOY S/O RAMAPPA SHENOY': S. is Shenoy, a word y has, not the father.
                // Not by the given name itself: in 'R RAMESH' vs 'RAMESH S/O GOPAL' the R is not Ramesh.
                List<String> words = new ArrayList<>();
                for (Token t : y.tokens) {
                    if (!t.initial) {
                        words.add(t.text);
                    }
                }
                List<String> later = words.isEmpty() ? words : words.subList(1, words.size());
                own.removeIf(i -> {
                    for (String w : later) {
                        if (Phonetic.initialOf(w).contains(i)) {
                            return true;
                        }
                    }
                    return false;
                });
            }
            if (!father.isEmpty() && !own.isEmpty()) {
                Set<String> fits = Phonetic.initialOf(father.get(0));
                boolean any = false;
                for (String i : own) {
                    any |= fits.contains(i);
                }
                if (!any) {
                    return new Scored(score * 0.75, plus(reasons,
                        "initials " + String.join(" ", own).toUpperCase(Locale.ROOT) + " do not fit father " + father.get(0)));
                }
            }
        }
        return new Scored(score, reasons);
    }

    private static boolean anyFits(Set<String> initials, String word) {
        Set<String> fits = Phonetic.initialOf(word);
        for (String i : initials) {
            if (fits.contains(i)) {
                return true;
            }
        }
        return false;
    }

    private static List<List<Token>> variants(Person p) {
        List<List<Token>> out = new ArrayList<>();
        out.add(p.tokens);
        out.addAll(p.aliases);
        return out;
    }

    static Scored personScore(Person p, Person q) {
        Scored first = wordScore(p, q);
        Scored floored = nameFloors(p, q, first.score, first.reasons);
        return recordChecks(p, q, floored.score, floored.reasons);
    }

    /**
     * What the record says beyond the name, applied after every rule and floor so that none can override it:
     * a different father or husband, a firm against a person, and opposite recorded genders.
     */
    private static Scored recordChecks(Person p, Person q, double score, List<String> reasons) {
        Scored r = relatives(p, q, score, reasons);
        score = r.score;
        reasons = r.reasons;
        if (Switches.FIRM_CAP && p.firm != q.firm && score > FIRM_CAP) {
            score = FIRM_CAP;
            reasons = plus(reasons, "M/s firm named after a person");
        }
        if (opposite(p, q) && score > 0.35) {
            score = 0.35;
            reasons = plus(reasons, "opposite honorific/relation gender");
        }
        if (score > GENDER_ENDING && (kumarAgainstKumari(p, q) || kumarAgainstKumari(q, p))) {
            score = GENDER_ENDING;
            reasons = plus(reasons, "kumar / kumari: a gender, needs a check");
        }
        return new Scored(score, reasons);
    }

    private static final Set<String> KUMAR_FORMS = Set.of("kumar", "kumara");

    private static boolean hasKumar(List<Token> tokens) {
        for (Token t : tokens) {
            if (!t.initial && KUMAR_FORMS.contains(sound(t.text))) {
                return true;
            }
        }
        return false;
    }

    /**
     * p's record calls her Kumari (read as a title, Miss), and Kumar is one of q's own words but not hers: a man
     * named Kumar against a girl ('Kumar Swamy' / 'Kumari Swamy'). His side through his aliases; hers by the name
     * itself. Only the person's own name, never a relative's or another owner's Kumar.
     */
    private static boolean kumarAgainstKumari(Person p, Person q) {
        if (!p.kumari) {
            return false;
        }
        boolean his = false;
        for (List<Token> v : variants(q)) {
            his |= hasKumar(v);
        }
        return his && !hasKumar(p.tokens);
    }

    private static boolean opposite(Person p, Person q) {
        return !p.gender.isEmpty() && !q.gender.isEmpty() && !p.gender.equals(q.gender);
    }

    static final double REVIEW_FLOOR = 0.35;    // below this a pair is called different: the floors below lift only such pairs
    static final double SPACED = 0.95;          // the same letters written with different spaces ('GUR PREETSINGH VIRK' / 'Gurpreet Singh Virk')
    static final double NEAR_SLIP = 0.7;        // the same name with a cheap slip (cost below 1): likely the same, an officer checks
    static final double LOW_SLIP = 0.55;        // a slip or two (cost below 1.5), or two real names that look alike: an officer decides
    static final double TWO_LETTERS = 0.5;      // two letters apart in a name of 7 or more: an officer checks, lower in the queue
    static final double GENDER_ENDING = 0.6;    // a final a or i the name tables say makes a man's name a woman's, the record saying nothing
    static final double GENDER_PAIR = 0.5;      // other gender pairs (Mallappa / Mallamma, Sahadeva / Sahadevi): an officer checks
    static final double SOUND_CLOSE = 0.55;     // the whole names, read by sound, differ by under 15% of their length
    static final double SOUND_NEAR = 0.45;      // ... under 20%, or every word of the shorter name (2 or more) is found on the other side
    static final double SOUND_FAR = 0.38;       // ... under 25%: about 38% of such pairs are the same person, as many are different
    static final int NET_MAX = 120;             // letters: longer strings are lists of owners, too long to compare whole
    static final double FINAL_A_SCORE = 0.7;    // two names that differ only by a final a: likely the same, an officer checks

    private static boolean anyFull(List<Token> tokens) {
        for (Token t : tokens) {
            if (!t.initial) {
                return true;
            }
        }
        return false;
    }

    private static boolean anyKn(List<Token> tokens) {
        for (Token t : tokens) {
            if (t.kn) {
                return true;
            }
        }
        return false;
    }

    private static List<String> texts(List<Token> tokens) {
        List<String> out = new ArrayList<>();
        for (Token t : tokens) {
            out.add(t.text);
        }
        return out;
    }

    /**
     * The whole name as one string of letters: words then initials (sorted), and every token in written order.
     * Spaces and dots do not count.
     */
    private static String[] letterForms(Person p) {
        StringBuilder words = new StringBuilder();
        StringBuilder all = new StringBuilder();
        for (Token t : p.tokens) {
            String c = Phonetic.canonical(t.text);
            if (!t.initial) {
                words.append(c);
            }
            all.append(c);
        }
        List<String> initials = p.initials();
        Collections.sort(initials);
        return new String[] {words + String.join("", initials), all.toString()};
    }

    private static final String[] SRI_SPELLINGS = {"sri", "shri", "shree", "sree"};

    /** The same letters, initials included, written with different spaces, or with a Sri dropped as a title. */
    private static boolean spacedSame(Person p, Person q) {
        if (anyKn(p.tokens) != anyKn(q.tokens)) {
            return false;               // one side Kannada, the other English: its letters cannot be compared exactly
        }
        if (texts(p.tokens).equals(texts(q.tokens))
                || Math.max(letterForms(p)[0].length(), letterForms(q)[0].length()) < 5) {
            return false;
        }
        String[] fa = letterForms(p);
        String[] fb = letterForms(q);
        int o = sameLetters(p, q, fa[1], fb[1]);
        int a = sameLetters(p, q, fa[0], fb[0]);
        boolean inOrder = o != 0;
        boolean asSet = a != 0;
        boolean sriUsed = o == 2 || a == 2;
        if (!(inOrder || asSet)) {
            return false;
        }
        if (!sriUsed && canonicalTexts(p.tokens).equals(canonicalTexts(q.tokens))) {
            return false;               // the same words: a spelling to compare, not a spacing difference
        }
        if (initialJoinsAName(p, q) || initialJoinsAName(q, p)) {
            return false;               // 'K Amala' / 'Kamala', 'S Uma' / 'Suma': two names, an officer checks
        }
        // Initials absorbed into a word on the other side ('NIKHIL JAI N' / 'Nikhil Jain') are spacing, but a vowel
        // initial absorbed at the end of a name makes a gender ending: 'VINAY A' is not 'Vinaya', 'A ARUN' not
        // 'Aruna'. A vowel between two words is spacing ('UMM-E-HANI').
        java.util.Map<String, Integer> absorbed = new java.util.HashMap<>();
        for (String i : p.initials()) {
            absorbed.merge(i, 1, Integer::sum);
        }
        for (String i : q.initials()) {
            absorbed.merge(i, -1, Integer::sum);
        }
        Set<String> vowels = new HashSet<>();
        for (java.util.Map.Entry<String, Integer> e : absorbed.entrySet()) {
            if (e.getValue() != 0 && "aeiou".contains(e.getKey())) {
                vowels.add(e.getKey());
            }
        }
        if (vowels.isEmpty()) {
            return true;
        }
        return inOrder && betweenWords(p, vowels) && betweenWords(q, vowels);
    }

    /**
     * An initial of p written in front of p's next word makes one of q's words, and that word of p is a real name of
     * its own, as is the joined word: 'K Amala' / 'Kamala', 'B Indu' / 'Bindu'.
     */
    private static boolean initialJoinsAName(Person p, Person q) {
        Set<String> words = new HashSet<>(q.full());
        List<Token> t = p.tokens;
        for (int k = 0; k + 1 < t.size(); k++) {
            String joined = t.get(k).text + t.get(k + 1).text;
            if (t.get(k).initial && !t.get(k + 1).initial && Rules.NAME_WORDS.contains(t.get(k + 1).text)
                    && words.contains(joined) && Rules.NAME_WORDS.contains(joined)) {
                return true;
            }
        }
        return false;
    }

    /** 1 when equal, 2 when equal with a Sri dropped as a title put back (in any of its spellings), else 0. */
    private static int sameLetters(Person p, Person q, String x, String y) {
        if (x.equals(y)) {
            return 1;
        }
        for (String sri : SRI_SPELLINGS) {
            if ((p.sri && (sri + x).equals(y)) || (q.sri && x.equals(sri + y))) {
                return 2;
            }
        }
        return 0;
    }

    private static List<String> canonicalTexts(List<Token> tokens) {
        List<String> out = new ArrayList<>();
        for (Token t : tokens) {
            out.add(Phonetic.canonical(t.text));
        }
        return out;
    }

    /** Every vowel initial among {@code vowels} sits between two full words. */
    private static boolean betweenWords(Person person, Set<String> vowels) {
        List<Token> t = person.tokens;
        for (int k = 0; k < t.size(); k++) {
            Token x = t.get(k);
            if (x.initial && vowels.contains(x.text)
                    && !(0 < k && k < t.size() - 1 && !t.get(k - 1).initial && !t.get(k + 1).initial)) {
                return false;
            }
        }
        return true;
    }

    /**
     * How two words that look alike differ in gender: "final" for a final a or i added, dropped or swapped where the
     * name tables give the two forms opposite genders or the i form is a woman's (Praveen / Praveena, Kumar / Kumari,
     * Sahadeva / Sahadevi); "plain" for a final a the tables do not call a gender (Ramesh / Ramesha); "pair" for any
     * other gender pair (Mallappa / Mallamma); "" for none.
     */
    static String endingKind(String x, String y) {
        String s = x;
        String l = y;
        if (y.length() < x.length()) {
            s = y;
            l = x;
        }
        if (s.length() >= 3 && (l.equals(s + "a") || l.equals(s + "i") || (s.length() == l.length()
                && s.substring(0, s.length() - 1).equals(l.substring(0, l.length() - 1))
                && aiPair(s.charAt(s.length() - 1), l.charAt(l.length() - 1))))) {
            String gx = Phonetic.genderOf(x);
            String gy = Phonetic.genderOf(y);
            if ((!gx.isEmpty() && !gy.isEmpty() && !gx.equals(gy)) || Phonetic.genderConflict(x, y)) {
                return "final";
            }
            return l.equals(s + "a") ? "plain" : "final";
        }
        if (Phonetic.genderConflict(x, y)) {
            return "pair";
        }
        String gx = Phonetic.genderOf(x);
        String gy = Phonetic.genderOf(y);
        return !gx.isEmpty() && !gy.isEmpty() && !gx.equals(gy) ? "pair" : "";
    }

    private static boolean aiPair(char c, char d) {
        return (c == 'a' && d == 'i') || (c == 'i' && d == 'a');
    }

    private static List<String> sortedInitials(Person p) {
        List<String> out = p.initials();
        Collections.sort(out);
        return out;
    }

    /**
     * One floor for names that are nearly the same, in any script: the words that differ, read by sound, costed by
     * kind of difference (slipCost), an initial that differs costing 1. A slip costing under 1 is likely the same
     * (0.70); under 1.5, or under 15% of the words' length, 0.55; under 20% 0.45 and under 25% 0.38. Two real names
     * that look alike a letter apart (Rajesh / Ramesh) get at most 0.55, and further apart (Ganesh / Girish) 0.38; a
     * gender ending is a gender, never a slip (0.70 plain final a, 0.60 a final a or i the tables call a gender, 0.50
     * another gender pair). Opposite recorded genders mean no floor; the relatives and the firm cap come after.
     */
    private static Scored nameFloors(Person p, Person q, double score, List<String> reasons) {
        if (opposite(p, q)) {
            return new Scored(score, reasons);
        }
        List<String> ra = p.full();
        List<String> rb = q.full();
        if (ra.isEmpty() || rb.isEmpty() || texts(p.tokens).equals(texts(q.tokens))
                || Math.max(String.join("", ra).length(), String.join("", rb).length()) > NET_MAX) {
            return new Scored(score, reasons);
        }
        List<String[]> differing = new ArrayList<>();
        if (ra.size() == rb.size()) {
            for (int k = 0; k < ra.size(); k++) {
                if (!ra.get(k).equals(rb.get(k))) {
                    differing.add(new String[] {ra.get(k), rb.get(k)});
                }
            }
        }
        // Gender endings between the words that differ only: a man's given name against a woman's surname is no pair.
        List<List<String>> dd = differing(ra, rb, w -> w);
        Set<String> kinds = new HashSet<>();
        for (String x : dd.get(0)) {
            for (String y : dd.get(1)) {
                kinds.add(kind(p, q, x, y));
            }
        }
        kinds.remove("");
        boolean gendered = false;
        for (String r : reasons) {
            gendered |= r.contains("gender");
        }
        if (gendered && kinds.isEmpty()) {
            kinds.add("pair");
        }
        boolean cross = anyKn(p.tokens) != anyKn(q.tokens);
        boolean real = twoRealNames(ra, rb);
        List<List<String>> wd = differing(ra, rb, Scorer::plain);       // the differing words as written, for reasons
        List<String> waD = wd.get(0);
        List<String> wbD = wd.get(1);
        boolean realFar = twoNamesApart(ra, rb, cross);
        boolean sameInitials = sortedInitials(p).equals(sortedInitials(q));
        double floor = 0.0;
        String why = "";
        if (kinds.isEmpty() && realFar) {
            List<List<String>> sd = differing(ra, rb, Scorer::floorSound);
            List<String> sa = sd.get(0);
            List<String> sb = sd.get(1);
            if (sa.size() == 1 && sb.size() == 1 && Math.min(sa.get(0).length(), sb.get(0).length()) >= 4
                    && slipCost(sa.get(0), sb.get(0)) <= 1.5) {
                // Two real names a slip or two apart (Ganesh / Girish): two names as often as one, the bottom of review.
                floor = SOUND_FAR;
                why = waD.get(0) + "?" + wbD.get(0) + " two real names a slip apart: needs a check";
            }
        } else if (kinds.isEmpty()) {
            List<List<String>> sd = differing(ra, rb, Scorer::floorSound);
            List<String> sa = sd.get(0);
            List<String> sb = sd.get(1);
            double pen = sameInitials || p.initials().isEmpty() || q.initials().isEmpty() ? 0 : 1.0;
            boolean both = !sa.isEmpty() && !sb.isEmpty();
            double c;
            int n;
            double r = 0.0;
            if (sa.isEmpty() && sb.isEmpty()) {
                c = pen;
                n = 9;
            } else if (both) {
                String fa = String.join("", sa);
                String fb = String.join("", sb);
                n = Math.min(fa.length(), fb.length());
                c = Math.min(slipCost(fa, fb), slipCost(sortedJoin(sa), sortedJoin(sb))) + pen;
                r = c / Math.max(fa.length(), fb.length());
            } else {
                c = 9;
                n = 0;
            }
            if (n >= 4 && c < 1) {
                if (real) {
                    floor = LOW_SLIP;
                    why = "two real names that look alike: needs a check";
                } else {
                    floor = NEAR_SLIP;
                    why = "the same name with a slip: likely the same, check";
                }
            } else if (n >= 4 && (c <= 1.5 || (both && r < 0.15))) {
                floor = LOW_SLIP;
                why = "a slip or two apart: needs a check";
            } else if (n >= 4 && both && !real && r < 0.20) {
                floor = SOUND_NEAR;
                why = "the names sound alike in most letters: needs a check";
            } else if (n >= 4 && both && !real && r < 0.25) {
                floor = SOUND_FAR;
                why = "the names sound somewhat alike: needs a check";
            }
            // The rest agrees: a word both sides share, not a prefix such as Syed or Mohammed, or the same initials.
            Set<String> shared = new HashSet<>();
            for (String w : ra) {
                shared.add(plain(w));
            }
            Set<String> plainB = new HashSet<>();
            for (String w : rb) {
                plainB.add(plain(w));
            }
            shared.retainAll(plainB);
            boolean restAgrees = !p.initials().isEmpty() && sameInitials;
            for (String w : shared) {
                restAgrees |= !NAME_PREFIXES.contains(w);
            }
            String named0;
            String named1;
            if (waD.size() == 1 && wbD.size() == 1) {
                named0 = waD.get(0);
                named1 = wbD.get(0);
            } else {
                named0 = sa.isEmpty() ? "" : sa.get(0);
                named1 = sb.isEmpty() ? "" : sb.get(0);
            }
            if (sa.size() == 1 && sb.size() == 1 && restAgrees && Math.min(sa.get(0).length(), sb.get(0).length()) >= 3
                    && floor < LOW_SLIP && Phonetic.levenshtein(sa.get(0), sb.get(0)) <= 2
                    && Phonetic.ratio(sa.get(0), sb.get(0)) >= 0.6) {
                // One word a letter or two off, the rest agreeing ('TEJAS QADHAV' / 'TEJAS JADHAV'): about half the same.
                floor = LOW_SLIP;
                why = named0 + "?" + named1 + " a letter or two apart: needs a check";
            }
            if (both && sa.size() != sb.size() && floor < LOW_SLIP) {
                // A slipped word beside a word only one side has ('SUMIKH G' / 'Sumukh Gowda').
                List<String> small = sa.size() < sb.size() ? sa : sb;
                List<String> big = sa.size() < sb.size() ? sb : sa;
                if (small.size() == 1 && small.get(0).length() >= 4) {
                    double low = Double.POSITIVE_INFINITY;
                    for (String y : big) {
                        low = Math.min(low, slipCost(small.get(0), y));
                    }
                    if (low < 1) {
                        floor = LOW_SLIP;
                        why = "a slip, and a word only one side has: needs a check";
                    }
                }
            }
            if (both && floor < SOUND_FAR && Math.min(String.join("", sa).length(), String.join("", sb).length()) >= 4
                    && consonants(String.join("", sa)).equals(consonants(String.join("", sb)))) {
                // The same consonants with other vowels (Praveen / Parvin): a slip or another name, about a third the same.
                floor = SOUND_FAR;
                why = "the same consonants, other vowels: needs a check";
            }
        } else if (score < REVIEW_FLOOR) {
            boolean oneWord = differing.size() == 1 && sameInitials;
            String k0 = oneWord ? kind(p, q, differing.get(0)[0], differing.get(0)[1]) : "";
            if (Switches.FINAL_A_REVIEW && oneWord && (k0.equals("plain") || k0.equals("final"))) {
                if (k0.equals("plain")) {
                    floor = FINAL_A_SCORE;
                    why = "only a final a apart: likely the same, check";
                } else {
                    floor = GENDER_ENDING;
                    why = "a final a or i that may be a gender: needs a check";
                }
            } else {
                String la = plain(String.join("", ra));
                String lb = plain(String.join("", rb));
                if (Math.min(la.length(), lb.length()) >= 4 && Phonetic.levenshtein(la, lb) <= 2 && sameInitials) {
                    floor = GENDER_PAIR;
                    why = "a gender pair, or a slip: needs a check";
                }
            }
        }
        if (real && kinds.isEmpty() && floor > LOW_SLIP) {
            floor = LOW_SLIP;
            why = "two real names that look alike: needs a check";
        }
        if (floor > score) {
            return new Scored(floor, plus(reasons, why));
        }
        return new Scored(score, reasons);
    }

    private static String sortedJoin(List<String> words) {
        List<String> sorted = new ArrayList<>(words);
        sorted.sort(Scorer::compareCodePoints);
        return String.join("", sorted);
    }

    /** A word by sound for the floor: the phonetic key (which knows Kannada's readings), then sound. */
    private static String floorSound(String word) {
        return sound(Phonetic.rawKey(word));
    }

    private static String consonants(String s) {
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < s.length(); i++) {
            if ("aeiou".indexOf(s.charAt(i)) < 0) {
                out.append(s.charAt(i));
            }
        }
        return Py.sub(DOUBLED_LETTER, out.toString(), m -> m.group(1));
    }

    /** endingKind, with a final a on the side the record calls a woman read as hers (Smt Ramesha). */
    private static String kind(Person p, Person q, String x, String y) {
        String k = endingKind(x, y);
        return k.equals("plain") && (herFinalA(x, p.gender, y, q.gender) || herFinalA(y, q.gender, x, p.gender)) ? "final" : k;
    }

    /** Reasons from checks that decided a pair on evidence beyond spelling; the net never overrides them. */
    private static final List<String> SAFETY =
        List.of("relatives differ", "same relative, different relation", "M/s firm", "opposite honorific");

    private static boolean anySafety(List<String> reasons) {
        for (String r : reasons) {
            for (String prefix : SAFETY) {
                if (r.startsWith(prefix)) {
                    return true;
                }
            }
        }
        return false;
    }

    private static final Set<String> CHEAP = Set.of("wv", "zj", "ck", "qk", "fp", "yi", "sz");
    private static final Set<String> LOOKALIKE = Set.of("uv", "li", "lt", "it", "rn", "hb", "ec", "nu");

    /** Two letters an OCR engine reads as one. */
    private static final String[][] OCR_RUNS = {{"rn", "m"}, {"cl", "d"}};

    private static boolean isVowel(char c) {
        return "aeiou".indexOf(c) >= 0;
    }

    /** The cost of writing or dropping s[i]: an h or a doubled letter 0.25, a vowel or a y 0.5, another letter 1. */
    private static double indelCost(String s, int i) {
        char ch = s.charAt(i);
        return ch == 'h' || (i != 0 && s.charAt(i - 1) == ch) ? 0.25 : isVowel(ch) || ch == 'y' ? 0.5 : 1.0;
    }

    private static double subCost(char x, char y) {
        if (x == y) {
            return 0.0;
        }
        if (isVowel(x) && isVowel(y)) {
            return 0.25;
        }
        String pair = "" + x + y;
        String rev = "" + y + x;
        return CHEAP.contains(pair) || CHEAP.contains(rev) ? 0.3 : LOOKALIKE.contains(pair) || LOOKALIKE.contains(rev) ? 0.5 : 1.0;
    }

    /**
     * Edit distance where a difference costs by its kind: a vowel for a vowel 0.25, w/v, z/j, c/k, f/p 0.3, a letter
     * OCR confuses (u/v, l/i/t, r/n, h/b, e/c) 0.5, any other letter 1; an h or a doubled letter written or not 0.25,
     * a vowel 0.5, another letter 1; two letters swapped 0.5. Sums in the same order as the Python.
     */
    static double slipCost(String a, String b) {
        int n = a.length();
        int m = b.length();
        double[][] d = new double[n + 1][m + 1];
        for (int i = 1; i <= n; i++) {
            d[i][0] = d[i - 1][0] + indelCost(a, i - 1);
        }
        for (int j = 1; j <= m; j++) {
            d[0][j] = d[0][j - 1] + indelCost(b, j - 1);
        }
        for (int i = 1; i <= n; i++) {
            for (int j = 1; j <= m; j++) {
                double best = Math.min(Math.min(d[i - 1][j] + indelCost(a, i - 1), d[i][j - 1] + indelCost(b, j - 1)),
                    d[i - 1][j - 1] + subCost(a.charAt(i - 1), b.charAt(j - 1)));
                if (i > 1 && j > 1 && a.charAt(i - 1) == b.charAt(j - 2) && a.charAt(i - 2) == b.charAt(j - 1)) {
                    best = Math.min(best, d[i - 2][j - 2] + 0.5);
                }
                for (String[] run : OCR_RUNS) {
                    String two = run[0];
                    char one = run[1].charAt(0);
                    if (i > 1 && a.startsWith(two, i - 2) && b.charAt(j - 1) == one) {
                        best = Math.min(best, d[i - 2][j - 1] + 0.5);
                    }
                    if (j > 1 && b.startsWith(two, j - 2) && a.charAt(i - 1) == one) {
                        best = Math.min(best, d[i - 1][j - 2] + 0.5);
                    }
                }
                d[i][j] = best;
            }
        }
        // Rounded to two decimals, so that comparisons with 1, 1.5 and 2 do not depend on how the sum was formed.
        return Py.round(d[n][m], 2);
    }

    /** The names compared word by word, before the record's own checks (recordChecks). */
    private static Scored wordScore(Person p, Person q) {
        Scored best = null;
        for (List<Token> ta : variants(p)) {
            for (List<Token> tb : variants(q)) {
                Scored t = scoreTokens(ta, tb, p.relative, q.relative, p.gender, q.gender, true);
                Scored s = reviewCap(t.score, t.reasons, t.reviewWords);
                if (best == null || s.score > best.score) {
                    best = s;
                }
            }
        }
        boolean genderReason = false;
        for (String r : best.reasons) {
            genderReason |= r.contains("gender");
        }
        if (Switches.SPACED_SAME && best.score < SPACED && !genderReason
                && !opposite(p, q) && spacedSame(p, q)) {
            best = new Scored(SPACED, plus(best.reasons, "same letters, spaced differently"));
        }
        return best;
    }

    static Scored orgScore(Organisation o, Organisation r) {
        List<Token> a = new ArrayList<>();
        for (String t : o.tokens) {
            a.add(new Token(t, false));
        }
        List<Token> b = new ArrayList<>();
        for (String t : r.tokens) {
            b.add(new Token(t, false));
        }
        Scored s = scoreTokens(a, b, List.of(), List.of());
        return reviewCap(s.score, s.reasons, s.reviewWords);
    }

    /** A person or an organisation, in the order Python's _entities lists them. */
    private static List<Object> entities(ParsedName p) {
        List<Object> out = new ArrayList<>(p.persons);
        out.addAll(p.orgs);
        return out;
    }

    private static Scored pairScore(Object ea, Object eb) {
        boolean pa = ea instanceof Person;
        boolean pb = eb instanceof Person;
        if (pa != pb) {
            if (Switches.ORG_PERSON) {
                // A company name misspelled on one side is read as a person ('THE SUNLINE TREST' vs 'THE SUNLINE
                // TRUST'): the same words, every one accounted for, are the same company.
                Organisation org = (Organisation) (pa ? eb : ea);
                Person person = (Person) (pa ? ea : eb);
                List<Token> pw = new ArrayList<>();
                for (Token t : person.tokens) {
                    if (!ORG_NOISE.contains(t.text)) {
                        pw.add(new Token(t.text, false));
                    }
                }
                List<Token> ow = new ArrayList<>();
                for (String t : org.tokens) {
                    ow.add(new Token(t, false));
                }
                Scored s = scoreTokens(ow, pw, List.of(), List.of());
                boolean misspeltType = false;
                for (String r : s.reasons) {
                    if (r.contains("~")) {
                        String[] parts = r.split("~", -1);
                        misspeltType |= ORG_TYPES.contains(parts[0])
                            && !Rules.NAME_WORDS.contains(parts[1].strip().split("\\s+")[0]);
                    }
                }
                if (s.score >= ACCEPT && s.extra == 0 && s.conflict == 0 && misspeltType) {
                    return reviewCap(s.score, plus(s.reasons, "company name misspelt on one side"), s.reviewWords);
                }
                if (Switches.COMPANY_NAME_REVIEW && s.score > 0 && s.conflict == 0 && !pw.isEmpty()) {
                    // The company's own name written without its type words, or a person named like the company:
                    // not proof, so an officer checks.
                    return new Scored(FIRM_CAP, plus(s.reasons, "company and a name that matches it: needs a check"));
                }
            }
            return new Scored(0.0, List.of("person vs organisation"));
        }
        if (pa) {
            return personScore((Person) ea, (Person) eb);
        }
        return orgScore((Organisation) ea, (Organisation) eb);
    }

    private static List<OwnerRow> ownerRows(List<Object> x, List<Object> y, double[][] scores, boolean transpose) {
        List<OwnerRow> rows = new ArrayList<>();
        for (int i = 0; i < x.size(); i++) {
            Integer bestJ = null;
            double best = 0.0;
            for (int j = 0; j < y.size(); j++) {
                double s = transpose ? scores[j][i] : scores[i][j];
                if (bestJ == null || s > best) {
                    bestJ = j;
                    best = s;
                }
            }
            rows.add(new OwnerRow(x.get(i).toString(), bestJ == null ? null : y.get(bestJ).toString(),
                Py.round(Math.min(best, 1.0), 3)));
        }
        return Collections.unmodifiableList(rows);
    }

    private static final double ACCEPT = Band.HIGH.floor();
    private static final Set<String> ORG_NOISE = new HashSet<>(Rules.strings(Rules.table("lists"), "org_noise"));
    private static final Set<String> ORG_TYPES = new HashSet<>(Rules.strings(Rules.table("lists"), "org_words"));

    static MatchResult match(ParsedName pa, ParsedName pb, OwnerMode owners) {
        MatchResult result = matchOwners(pa, pb, owners);
        Joined joined = joinedOwners(pa, pb);
        if (joined != null && joined.score > result.score()) {
            result = new MatchResult(joined.score, joined.reasons, joined.left, joined.right, owners, false,
                result.ownersA(), result.ownersB());
        }
        return reviewNet(pa, pb, result, owners);
    }

    private static MatchResult lifted(MatchResult result, double s, String why) {
        return new MatchResult(s, plus(result.reasons(), why), result.left(), result.right(), result.ownerMode(),
            result.isPartial(), result.ownersA(), result.ownersB());
    }

    private static Set<String> genders(ParsedName pn) {
        Set<String> out = new HashSet<>();
        for (Person p : pn.persons) {
            if (!p.gender.isEmpty()) {
                out.add(p.gender);
            }
        }
        return out;
    }

    private static boolean anyFirm(ParsedName pn) {
        for (Person p : pn.persons) {
            if (p.firm) {
                return true;
            }
        }
        return false;
    }

    /**
     * A net under every rule: two records whose names look or sound nearly alike are never very low, however the
     * parser read them ('AN BHUVANESH' / 'Anbhuvanesh', where AN was read as 'and'). It compares one owner with one
     * owner, by the owners' own words only (not a father, husband or representative). The whole strings' letters are
     * also compared, for a parser misreading, when neither side names a relative or a representative. Never to
     * accept, a company against a person at most 0.6, and never past the record's own evidence. With owners "all" or
     * "all_a" it applies only to one owner against one.
     */
    private static MatchResult reviewNet(ParsedName pa, ParsedName pb, MatchResult result, OwnerMode owners) {
        if (!Switches.RAW_LETTERS_REVIEW || result.score() >= NEAR_CAP || pa.placeholder || pb.placeholder) {
            return result;
        }
        if (pa.empty() || pb.empty() || pa.repOnly != pb.repOnly) {
            // No name read on a side ('D O GIRISHKUMAR' read as D/o): only the very same letters are reviewed.
            String la = plain(pa.raw);
            if (genders(pa).equals(genders(pb)) && named(pa.raw) && la.length() >= 6 && la.equals(plain(pb.raw))) {
                return lifted(result, NEAR_CAP, "the same letters as written: needs a check");
            }
            return result;
        }
        List<Object> entsA = entities(pa);
        List<Object> entsB = entities(pb);
        if (owners != OwnerMode.ANY && entsA.size() + entsB.size() > 2) {
            return result;
        }
        if (gendered(result.reasons())) {
            return result;
        }
        double s = 0.0;
        String why = "";
        boolean allClear = true;
        boolean cross = !pa.script.equals(pb.script);
        for (Object ea : entsA) {
            for (Object eb : entsB) {
                if (!netPairAllowed(ea, eb)) {
                    allClear = false;
                    continue;
                }
                Scored s2 = netPair(entityWords(ea), entityWords(eb), entityLetters(ea), entityLetters(eb), cross);
                double v = s2.score;
                if ((ea instanceof Person) != (eb instanceof Person) || (ea instanceof Person && Switches.FIRM_CAP
                        && ((Person) ea).firm != ((Person) eb).firm)) {
                    v = Math.min(v, FIRM_CAP);      // a company or firm against a person: never above the firm cap
                }
                if (v > s) {
                    s = v;
                    why = s2.reasons.isEmpty() ? "" : s2.reasons.get(0);
                }
            }
        }
        boolean anyRelative = false;
        for (Person p : pa.persons) {
            anyRelative |= !p.relative.isEmpty();
        }
        for (Person p : pb.persons) {
            anyRelative |= !p.relative.isEmpty();
        }
        if (allClear && s < NEAR_CAP && !anyRelative && pa.representatives.isEmpty() && pb.representatives.isEmpty()) {
            List<String> wordsA = allWords(entsA);
            List<String> wordsB = allWords(entsB);
            List<List<String>> diff = differing(wordsA, wordsB, Scorer::plain);
            int[] dn = diff.get(0).isEmpty() && diff.get(1).isEmpty() ? new int[] {3, 0}      // not on initials alone
                : lettersApart(rawLetterForms(pa), rawLetterForms(pb));
            int d = dn[0];
            int n = dn[1];
            boolean real = twoRealNames(wordsA, wordsB);
            if (d <= 1 && real && LOW_SLIP > s) {
                s = LOW_SLIP;
                why = "two real names that look alike: needs a check";
            } else if (d <= 1 && !real && NEAR_CAP > s) {
                s = NEAR_CAP;
                why = "the letters as written are the same or a letter apart: needs a check";
            } else if (d == 2 && n >= 7 && !twoNamesApart(wordsA, wordsB, cross) && TWO_LETTERS > s) {
                s = TWO_LETTERS;
                why = "the letters as written are two apart: needs a check";
            }
        }
        return s > result.score() ? lifted(result, s, why) : result;
    }

    /** A reason from a gender check, or from the record's own evidence (SAFETY). */
    private static boolean gendered(List<String> reasons) {
        for (String r : reasons) {
            if (r.contains("gender") || anySafety(List.of(r))) {
                return true;
            }
        }
        return false;
    }

    private static List<String> allWords(List<Object> ents) {
        List<String> out = new ArrayList<>();
        for (Object e : ents) {
            out.addAll(entityWords(e));
        }
        return out;
    }

    /**
     * An owner pair the net may lift: not decided by the record (opposite genders, a firm against a person, a
     * different father or husband) nor by a gender pair, and a full word on each side.
     */
    private static boolean netPairAllowed(Object ea, Object eb) {
        if (ea instanceof Person && eb instanceof Person) {
            Person p = (Person) ea;
            Person q = (Person) eb;
            if (opposite(p, q) || relatives(p, q, 1.0, List.of()).score < 1.0) {
                return false;
            }
            if (gendered(personScore(p, q).reasons)) {
                return false;
            }
        }
        return !entityWords(ea).isEmpty() && !entityWords(eb).isEmpty();
    }

    /** One owner pair's net score and reason (as a one-element reason list, empty for none). */
    private static Scored netPair(List<String> wa, List<String> wb, String la, String lb, boolean cross) {
        double s = 0.0;
        String why = "";
        if (Math.max(la.length(), lb.length()) > NET_MAX) {
            return net(s, why);
        }
        boolean real = twoRealNames(wa, wb);
        List<List<String>> plainDiff = differing(wa, wb, Scorer::plain);
        if (plainDiff.get(0).isEmpty() && plainDiff.get(1).isEmpty()) {
            return net(s, why);         // the same words, other initials: a different initial is another person
        }
        boolean apart = twoNamesApart(wa, wb, cross);
        int[] dn = lettersApart(List.of(la), List.of(lb));
        int d = dn[0];
        int n = dn[1];
        if (d <= 1) {
            return real ? net(LOW_SLIP, "two real names that look alike: needs a check")
                : net(NEAR_CAP, "the letters are the same or a letter apart: needs a check");
        }
        if (d == 2 && n >= 7 && !apart) {
            s = TWO_LETTERS;
            why = "the letters are two apart: needs a check";         // not two names: a slip of two
        }
        if (!Switches.SOUND_REVIEW || apart) {
            return net(s, why);         // two real names are not lifted by sound (Ganesh / Girish)
        }
        // The words that differ, by sound: words both sides share say nothing about the rest.
        List<List<String>> rest = differing(wa, wb, Scorer::sound);
        String fa = String.join("", rest.get(0));
        String fb = String.join("", rest.get(1));
        if (Math.min(fa.length(), fb.length()) >= 4) {
            List<String> sa = new ArrayList<>(rest.get(0));
            List<String> sb = new ArrayList<>(rest.get(1));
            sa.sort(Scorer::compareCodePoints);
            sb.sort(Scorer::compareCodePoints);
            double r = Math.min(slipCost(fa, fb), slipCost(String.join("", sa), String.join("", sb)))
                / Math.max(fa.length(), fb.length());
            if (r < 0.15 && SOUND_CLOSE > s) {
                return net(SOUND_CLOSE, "the names sound nearly alike: needs a check");
            }
            if (r < 0.20 && SOUND_NEAR > s) {
                s = SOUND_NEAR;
                why = "the names sound alike in most letters: needs a check";
            } else if (r < 0.25 && SOUND_FAR > s) {
                s = SOUND_FAR;
                why = "the names sound somewhat alike: needs a check";
            }
        }
        List<List<String>> plainRest = plainDiff;
        String xa = String.join("", plainRest.get(0));
        String xb = String.join("", plainRest.get(1));
        if (SOUND_NEAR > s && Math.min(xa.length(), xb.length()) >= 4
                && (double) Phonetic.levenshtein(xa, xb) / Math.max(xa.length(), xb.length()) < 0.25) {
            s = SOUND_NEAR;
            why = "most letters agree: needs a check";
        }
        if (SOUND_NEAR > s && Math.min(wa.size(), wb.size()) >= 2
                && (wa.size() <= wb.size() ? allMatched(wa, wb) : allMatched(wb, wa))) {
            s = SOUND_NEAR;
            why = "every word of the shorter name is on the other side: needs a check";
        }
        return net(s, why);
    }

    private static Scored net(double s, String why) {
        return new Scored(s, why.isEmpty() ? List.of() : List.of(why));
    }

    /** Each side's words in the given form, less the ones both sides have (each taken once). */
    private static List<List<String>> differing(List<String> wa, List<String> wb, java.util.function.Function<String, String> form) {
        List<String> restA = new ArrayList<>();
        List<String> restB = new ArrayList<>();
        for (String w : wa) {
            restA.add(form.apply(w));
        }
        for (String w : wb) {
            restB.add(form.apply(w));
        }
        for (String w : new ArrayList<>(restA)) {
            if (restB.contains(w)) {
                restA.remove(w);
                restB.remove(w);
            }
        }
        return List.of(restA, restB);
    }

    /** The words that differ, one on each side, are both real names (Vinay / Vijay): two names, not a slip. */
    private static boolean twoRealNames(List<String> wa, List<String> wb) {
        List<List<RealForm>> x = differingReal(wa, wb);
        return x.get(0).size() == x.get(1).size() && !x.get(0).isEmpty() && allReal(x.get(0)) && allReal(x.get(1));
    }

    private static boolean allReal(List<RealForm> forms) {
        for (RealForm f : forms) {
            if (!f.real) {
                return false;
            }
        }
        return true;
    }

    private static final class RealForm {
        final String form;
        final boolean real;

        RealForm(String form, boolean real) {
            this.form = form;
            this.real = real;
        }
    }

    private static final java.util.regex.Pattern LONG_VOWEL = Py.re("([aeiou])\\1+");

    private static List<RealForm> realForms(List<String> words) {
        List<RealForm> out = new ArrayList<>();
        for (String w : words) {
            String pw = plain(w);
            out.add(new RealForm(Py.sub(LONG_VOWEL, pw, m -> m.group(1)), realName(pw)));
        }
        return out;
    }

    /**
     * The words that differ, compared with doubled vowels made single (Kannada's long vowels read short; a doubled
     * consonant stays, so Mallesh is not Malesh), each with whether it is a real name.
     */
    private static List<List<RealForm>> differingReal(List<String> wa, List<String> wb) {
        List<RealForm> fa = realForms(wa);
        List<RealForm> fb = realForms(wb);
        List<String> restB = new ArrayList<>();
        for (RealForm f : fb) {
            restB.add(f.form);
        }
        List<RealForm> xa = new ArrayList<>();
        for (RealForm f : fa) {
            if (restB.contains(f.form)) {
                restB.remove(f.form);
            } else {
                xa.add(f);
            }
        }
        List<String> used = new ArrayList<>();
        for (RealForm f : fa) {
            used.add(f.form);
        }
        List<RealForm> xb = new ArrayList<>();
        for (RealForm f : fb) {
            if (used.contains(f.form)) {
                used.remove(f.form);
            } else {
                xb.add(f);
            }
        }
        return List.of(xa, xb);
    }

    /**
     * Two real names that differ by more than a slip (Ganesh / Girish, Prakash / Prasad): not one written inside the
     * other (Kamala / Kamalamma), not the same consonants (Praveen / Parvin), not a letter apart once dropped vowels
     * are put back (Rajesh / Ramesh, Jayram / Jayaraj), and not Kannada against English.
     */
    private static boolean twoNamesApart(List<String> wa, List<String> wb, boolean cross) {
        if (cross) {
            return false;               // a Kannada rendering against English: measured, the rule cost same-person pairs
        }
        List<List<RealForm>> d = differingReal(wa, wb);
        List<RealForm> xa = d.get(0);
        List<RealForm> xb = d.get(1);
        if (!(xa.size() == xb.size() && !xa.isEmpty() && allReal(xa) && allReal(xb))) {
            return false;
        }
        if (xa.size() != 1) {
            return true;
        }
        String x = xa.get(0).form;
        String y = xb.get(0).form;
        return !(Phonetic.levenshtein(x, y) <= 1 || x.startsWith(y) || y.startsWith(x)
            || consonants(floorSound(x)).equals(consonants(floorSound(y))) || vowelsDroppedApart(x, y) <= 1);
    }

    /**
     * Letters apart once vowels missing from the shorter word are put back, a consonant changed only for a consonant
     * and a vowel for a vowel: Jayram / Jayaraj 1, Ganesh / Girish 3, Anil / Sunil not one.
     */
    static int vowelsDroppedApart(String x, String y) {
        String s = x;
        String l = y;
        if (y.length() < x.length()) {
            s = y;
            l = x;
        }
        if (s.length() == l.length()) {
            return Phonetic.levenshtein(s, l);
        }
        int inf = l.length() + 1;
        int[] prev = new int[l.length() + 1];
        for (int j = 1; j <= l.length(); j++) {
            prev[j] = "aeiou".indexOf(l.charAt(j - 1)) >= 0 ? prev[j - 1] : inf;
        }
        for (int i = 1; i <= s.length(); i++) {
            int[] cur = new int[l.length() + 1];
            java.util.Arrays.fill(cur, inf);
            for (int j = 1; j <= l.length(); j++) {
                char a = s.charAt(i - 1);
                char b = l.charAt(j - 1);
                boolean va = "aeiou".indexOf(a) >= 0;
                boolean vb = "aeiou".indexOf(b) >= 0;
                int best = prev[j - 1] + (a == b ? 0 : va == vb ? 1 : inf);
                if (vb) {
                    best = Math.min(best, cur[j - 1]);
                }
                cur[j] = best;
            }
            prev = cur;
        }
        return prev[l.length()];
    }

    /** The fewest edits between any two forms of at least 4 letters and lengths within 2, and the shorter length. */
    private static int[] lettersApart(List<String> formsA, List<String> formsB) {
        int d = 3;
        int n = 0;
        for (String la : formsA) {
            for (String lb : formsB) {
                int m = Math.min(la.length(), lb.length());
                if (m >= 4 && Math.abs(la.length() - lb.length()) <= 2 && Math.max(la.length(), lb.length()) <= NET_MAX) {
                    int e = Phonetic.levenshtein(la, lb);
                    if (e < d) {
                        d = e;
                        n = m;
                    }
                }
            }
        }
        return new int[] {d, n};
    }

    /** Every word of {@code small} paired with its own word of {@code big} (each used once), by wordFound. */
    private static boolean allMatched(List<String> small, List<String> big) {
        java.util.Map<Integer, Integer> match = new java.util.HashMap<>();
        for (int i = 0; i < small.size(); i++) {
            if (!place(small, big, match, i, new HashSet<>())) {
                return false;
            }
        }
        return true;
    }

    private static boolean place(List<String> small, List<String> big, java.util.Map<Integer, Integer> match, int i,
                                 Set<Integer> seen) {
        for (int j = 0; j < big.size(); j++) {
            if (!seen.contains(j) && wordFound(small.get(i), big.get(j))) {
                seen.add(j);
                if (!match.containsKey(j) || place(small, big, match, match.get(j), seen)) {
                    match.put(j, i);
                    return true;
                }
            }
        }
        return false;
    }

    private static final Set<String> NAMED_SKIP = namedSkip();

    private static Set<String> namedSkip() {
        Set<String> out = new HashSet<>(Rules.strings(Rules.table("lists"), "org_noise"));
        out.addAll(Rules.strings(Rules.table("lists"), "org_words"));
        out.addAll(Rules.strings(Rules.table("lists"), "placeholders"));
        return out;
    }

    /** Some word of 3 letters or more that is not a company or placeholder word ('Pvt Ltd' names nobody). */
    private static boolean named(String raw) {
        String text = raw == null ? "" : raw;
        StringBuilder cur = new StringBuilder();
        List<String> parts = new ArrayList<>();
        for (int i = 0; i < text.length(); ) {
            int c = text.codePointAt(i);
            i += Character.charCount(c);
            if (pyIsSpace(c) || c == '.' || c == ',' || c == '/') {
                parts.add(cur.toString());
                cur.setLength(0);
            } else {
                cur.appendCodePoint(c);
            }
        }
        parts.add(cur.toString());
        for (String x : parts) {
            String w = plain(x);
            if (w.length() >= 3 && !NAMED_SKIP.contains(w)) {
                return true;
            }
        }
        return false;
    }

    /**
     * An owner's own full words: a person's (not the relative's), a company's without Pvt, Ltd, M/s; the company's
     * type words (Traders, Constructions) stay, since they tell two firms apart.
     */
    private static List<String> entityWords(Object e) {
        List<String> out = new ArrayList<>();
        if (e instanceof Person) {
            for (Token t : ((Person) e).tokens) {
                if (!t.initial) {
                    out.add(t.text);
                }
            }
        } else {
            for (String t : ((Organisation) e).tokens) {
                if (!ORG_NOISE.contains(t)) {
                    out.add(t);
                }
            }
        }
        out.removeIf(w -> plain(w).length() < 3);
        return out;
    }

    /** An owner's own letters in written order, initials included. */
    private static String entityLetters(Object e) {
        StringBuilder out = new StringBuilder();
        if (e instanceof Person) {
            for (Token t : ((Person) e).tokens) {
                out.append(plain(t.text));
            }
        } else {
            for (String t : ((Organisation) e).tokens) {
                if (!ORG_NOISE.contains(t)) {
                    out.append(plain(t));
                }
            }
        }
        return out.toString();
    }

    /** Python's ordering of str: by code point. */
    private static int compareCodePoints(String x, String y) {
        int i = 0;
        int j = 0;
        while (i < x.length() && j < y.length()) {
            int a = x.codePointAt(i);
            int b = y.codePointAt(j);
            if (a != b) {
                return Integer.compare(a, b);
            }
            i += Character.charCount(a);
            j += Character.charCount(b);
        }
        return Integer.compare(x.length() - i, y.length() - j);
    }


    private static final java.util.regex.Pattern NOT_A_TO_Z = Py.re("[^a-z]");
    private static final java.util.regex.Pattern SRI_PREFIX = Py.re("^(?:sri|shri|shree|sree)");
    private static final java.util.regex.Pattern DOUBLED_LETTER = Py.re("(.)\\1+");
    private static final String[][] SOUND = {
        {"ph", "f"}, {"ck", "k"}, {"q", "k"}, {"x", "ks"}, {"w", "v"}, {"z", "j"}, {"ce", "se"}, {"ci", "si"}, {"c", "k"},
        {"sh", "s"}, {"th", "t"}, {"dh", "d"}, {"kh", "k"}, {"gh", "g"}, {"bh", "b"}, {"jh", "j"}, {"h", ""},
        {"ee", "i"}, {"oo", "u"}, {"y", "i"}, {"ou", "u"}, {"ow", "au"}};


    /** Letters only, Kannada read plainly in Latin (ಜೈ as 'jai', not the initial J). */
    static String plain(String text) {
        String t = Translit.plainKannada(java.text.Normalizer.normalize(text == null ? "" : text, java.text.Normalizer.Form.NFC));
        return Py.sub(NOT_A_TO_Z, Translit.toLatin(t).toLowerCase(Locale.ROOT), "");
    }

    /** A word as it sounds, roughly: ph as f, sh as s, th as t, an h dropped, ee as i, doubled letters as one. */
    static String sound(String word) {
        String w = plain(word);
        for (String[] ab : SOUND) {
            w = w.replace(ab[0], ab[1]);
        }
        return Py.sub(DOUBLED_LETTER, w, m -> m.group(1));
    }


    /** One word found as another: the same by the word rules, or a slip by sound. */
    private static boolean wordFound(String x, String y) {
        if (Phonetic.similarity(x, y) >= 0.75) {
            return true;
        }
        String a = sound(x);
        String b = sound(y);
        return Math.min(a.length(), b.length()) >= 4
            && (slipCost(a, b) <= 1 || (Math.min(a.length(), b.length()) >= 7 && slipCost(a, b) <= 2));
    }

    /** Python's str.split() with no arguments. */
    private static List<String> pySplit(String s) {
        List<String> out = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        for (int i = 0; i < s.length(); ) {
            int c = s.codePointAt(i);
            i += Character.charCount(c);
            if (pyIsSpace(c)) {
                if (cur.length() > 0) {
                    out.add(cur.toString());
                    cur.setLength(0);
                }
            } else {
                cur.appendCodePoint(c);
            }
        }
        if (cur.length() > 0) {
            out.add(cur.toString());
        }
        return out;
    }

    /**
     * The string's letters, and also with a Sri fused in front of a name taken off ('SRIRAMESH'), when what is left
     * is a real name or 8 letters or more, and the fused word is not a real name (Srinivas stays Srinivas).
     */
    private static List<String> rawLetterForms(ParsedName pn) {
        String raw = pn.raw == null ? "" : pn.raw;
        String letters = plain(raw);
        List<String> forms = new ArrayList<>();
        forms.add(letters);
        String first = "";
        for (String w : pySplit(raw)) {
            String pw = plain(w);
            if (!pw.isEmpty()) {
                first = pw;
                break;
            }
        }
        java.util.regex.Matcher m = SRI_PREFIX.matcher(first);
        if (m.find()) {
            String rest = first.substring(m.end());
            if (!Rules.NAME_WORDS.contains(first) && (Rules.NAME_WORDS.contains(rest) || rest.length() >= 8)) {
                int at = letters.indexOf(first);
                String form = at < 0 ? letters : letters.substring(0, at) + rest + letters.substring(at + first.length());
                if (!form.equals(letters)) {
                    forms.add(form);
                }
            }
        }
        return forms;
    }

    private static final class Joined {
        final double score;
        final List<String> reasons;
        final String left;
        final String right;

        Joined(double score, List<String> reasons, String left, String right) {
            this.score = score;
            this.reasons = reasons;
            this.left = left;
            this.right = right;
        }
    }

    private static Person joined(List<Person> ps) {
        List<Token> tokens = new ArrayList<>();
        List<Token> relative = new ArrayList<>();
        Set<String> genders = new HashSet<>();
        Set<String> kinds = new HashSet<>();
        boolean firm = false;
        for (Person p : ps) {
            tokens.addAll(p.tokens);
            relative.addAll(p.relative);
            genders.add(p.gender);
            if (!p.relation.isEmpty()) {
                kinds.add(p.relation);
            }
            firm |= p.firm;
        }
        return new Person(tokens, List.of(), relative, genders.size() == 1 ? genders.iterator().next() : "",
            kinds.size() == 1 ? kinds.iterator().next() : "", "owner", firm);
    }

    private static final List<String> LEFTOVERS =
        List.of("extra:", "differs:", "initials on one side only", "initials differ", "initial does not fit");

    /**
     * The same owners written together on one side and apart on the other ('NIKHIL RANE POOJA RANE' vs 'Nikhil Rane &amp;
     * Pooja Rane'): all the words of each side compared at once. Used only when that is an accept with every word and
     * every initial of both sides accounted for, and only when each owner written apart has a name and one more word
     * or initial. The same in every owner mode, so a mode never scores above a looser one.
     */
    private static Joined joinedOwners(ParsedName pa, ParsedName pb) {
        if (!Switches.JOINED_OWNERS || pa.persons.isEmpty() || pb.persons.isEmpty() || !pa.orgs.isEmpty()
                || !pb.orgs.isEmpty() || Math.min(pa.persons.size(), pb.persons.size()) != 1
                || Math.max(pa.persons.size(), pb.persons.size()) <= 1) {
            return null;
        }
        List<Person> apart = pa.persons.size() >= pb.persons.size() ? pa.persons : pb.persons;
        for (Person p : apart) {
            if (p.tokens.size() < 2 || p.full().isEmpty()) {
                return null;
            }
        }
        Person ja = joined(pa.persons);
        Person jb = joined(pb.persons);
        // Word by word in the same order, initials included ('RAMESH B & SURESH K' is not 'RAMESH K SURESH B').
        if (ja.tokens.size() != jb.tokens.size()) {
            return null;
        }
        for (int k = 0; k < ja.tokens.size(); k++) {
            Token x = ja.tokens.get(k);
            Token y = jb.tokens.get(k);
            if (x.initial != y.initial
                    || (x.initial ? !x.text.equals(y.text) : Phonetic.similarity(x.text, y.text) < MATCH_FLOOR)) {
                return null;
            }
        }
        Scored s = personScore(ja, jb);
        if (s.score < ACCEPT) {
            return null;
        }
        for (String r : s.reasons) {
            for (String l : LEFTOVERS) {
                if (r.startsWith(l)) {
                    return null;
                }
            }
        }
        return new Joined(Py.round(s.score, 3), plus(s.reasons, "same owners, written together on one side"),
            ja.toString(), jb.toString());
    }

    /** Letters in a script the matcher does not read (not Latin, not Kannada): Telugu, Devanagari, Tamil ... */
    static boolean unreadScript(String raw) {
        for (int i = 0; i < raw.length(); ) {
            int c = raw.codePointAt(i);
            i += Character.charCount(c);
            if (!Character.isLetter(c)) {
                continue;
            }
            String lower = new String(Character.toChars(c)).toLowerCase(Locale.ROOT);
            boolean latin = lower.compareTo("a") >= 0 && lower.compareTo("z") <= 0;
            if (!latin && !(c >= 0x0c80 && c <= 0x0cff)) {
                return true;
            }
        }
        return false;
    }

    /** Python's str.isspace() for one code point. */
    private static boolean pyIsSpace(int c) {
        return (c >= 0x09 && c <= 0x0d) || (c >= 0x1c && c <= 0x20) || c == 0x85 || c == 0xa0 || c == 0x1680
            || (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f || c == 0x3000;
    }

    /** The text without spaces and punctuation, vowel signs kept (सीता is not सोती). */
    static String letters(String raw) {
        String s = raw.toLowerCase(Locale.ROOT);
        StringBuilder out = new StringBuilder();
        boolean gap = false;
        for (int i = 0; i < s.length(); ) {
            int c = s.codePointAt(i);
            i += Character.charCount(c);
            boolean sep = pyIsSpace(c) || (c >= 0x21 && c <= 0x2f) || (c >= 0x3a && c <= 0x40) || (c >= 0x5b && c <= 0x60)
                || (c >= 0x7b && c <= 0x7e) || c == 0x0964 || c == 0x0965;
            if (sep) {
                gap = true;
                continue;
            }
            if (gap && out.length() > 0) {
                out.append(' ');
            }
            gap = false;
            out.appendCodePoint(c);
        }
        return out.toString();
    }

    private static MatchResult matchOwners(ParsedName pa, ParsedName pb, OwnerMode owners) {
        if (pa.placeholder || pb.placeholder) {
            return new MatchResult(0.0, List.of("placeholder name"), pa.raw, pb.raw, owners, false, List.of(), List.of());
        }
        if (Switches.SAME_UNREAD_TEXT && pa.empty() && pb.empty() && unreadScript(pa.raw)
                && letters(pa.raw).equals(letters(pb.raw))) {
            // Both in a script the matcher does not read (Telugu, Devanagari, Tamil), and the same text.
            return new MatchResult(1.0, List.of("same text, in a script not read"), pa.raw, pb.raw, owners, false,
                List.of(), List.of());
        }
        if (pa.empty() || pb.empty() || pa.repOnly != pb.repOnly) {
            return new MatchResult(0.0, List.of("no name to compare"), pa.raw, pb.raw, owners, false, List.of(), List.of());
        }
        List<Object> entsA = entities(pa);
        List<Object> entsB = entities(pb);
        Scored[][] detail = new Scored[entsA.size()][entsB.size()];
        double[][] scores = new double[entsA.size()][entsB.size()];
        for (int i = 0; i < entsA.size(); i++) {
            for (int j = 0; j < entsB.size(); j++) {
                detail[i][j] = pairScore(entsA.get(i), entsB.get(j));
                scores[i][j] = Math.min(detail[i][j].score, 1.0);
            }
        }
        List<OwnerRow> rowsA = ownerRows(entsA, entsB, scores, false);
        List<OwnerRow> rowsB = ownerRows(entsB, entsA, scores, true);
        // Only meaningful with several owners on a side: one owner against one is just the score itself.
        boolean partial = false;
        if (rowsA.size() + rowsB.size() > 2) {
            for (OwnerRow r : rowsA) {
                partial |= r.score() < Band.HIGH.floor();
            }
            for (OwnerRow r : rowsB) {
                partial |= r.score() < Band.HIGH.floor();
            }
        }
        Builder out = new Builder(pa, pb, entsA, entsB, detail, owners, partial, rowsA, rowsB);

        if (owners == OwnerMode.ANY) {
            int bi = 0;
            int bj = 0;
            for (int i = 0; i < entsA.size(); i++) {
                for (int j = 0; j < entsB.size(); j++) {
                    if (scores[i][j] > scores[bi][bj]) {
                        bi = i;
                        bj = j;
                    }
                }
            }
            return out.result(bi, bj, scores[bi][bj], List.of());   // a zero keeps the pair's own reason (gender, company)
        }

        if (owners == OwnerMode.ALL_A) {
            // The weakest owner of A, each taking its best counterpart in B.
            int wi = 0;
            double weakest = Double.NaN;
            for (int i = 0; i < entsA.size(); i++) {
                double best = scores[i][0];
                for (int j = 1; j < entsB.size(); j++) {
                    best = Math.max(best, scores[i][j]);
                }
                if (i == 0 || best < weakest) {
                    wi = i;
                    weakest = best;
                }
            }
            int bj = 0;
            for (int j = 1; j < entsB.size(); j++) {
                if (scores[wi][j] > scores[wi][bj]) {
                    bj = j;
                }
            }
            return out.result(wi, bj, scores[wi][bj],
                entsA.size() > 1 ? List.of("weakest of " + entsA.size() + " owner(s) in A") : List.of());
        }

        // ALL: pair owners one-to-one, strongest pairs first; an owner left over on either side scores 0.
        List<double[]> pairs = new ArrayList<>();
        for (int i = 0; i < entsA.size(); i++) {
            for (int j = 0; j < entsB.size(); j++) {
                pairs.add(new double[] {scores[i][j], i, j});
            }
        }
        pairs.sort((x, y) -> x[0] != y[0] ? Double.compare(y[0], x[0]) : x[1] != y[1] ? Double.compare(y[1], x[1])
            : Double.compare(y[2], x[2]));
        Set<Integer> usedA = new HashSet<>();
        Set<Integer> usedB = new HashSet<>();
        List<double[]> chosen = new ArrayList<>();
        for (double[] p : pairs) {
            int i = (int) p[1];
            int j = (int) p[2];
            if (!usedA.contains(i) && !usedB.contains(j)) {
                usedA.add(i);
                usedB.add(j);
                chosen.add(p);
            }
        }
        List<String> missing = new ArrayList<>();
        for (int k = 0; k < entsA.size(); k++) {
            if (!usedA.contains(k)) {
                missing.add("no counterpart in B for " + entsA.get(k));
            }
        }
        for (int k = 0; k < entsB.size(); k++) {
            if (!usedB.contains(k)) {
                missing.add("no counterpart in A for " + entsB.get(k));
            }
        }
        if (!missing.isEmpty()) {
            return out.result(null, null, 0.0, missing);
        }
        double[] weakest = chosen.get(0);
        for (double[] c : chosen) {
            if (c[0] < weakest[0] || (c[0] == weakest[0] && (c[1] < weakest[1] || (c[1] == weakest[1] && c[2] < weakest[2])))) {
                weakest = c;
            }
        }
        return out.result((int) weakest[1], (int) weakest[2], weakest[0],
            chosen.size() > 1 ? List.of("weakest of " + chosen.size() + " owner pair(s)") : List.of());
    }

    private static final class Builder {
        final ParsedName pa;
        final ParsedName pb;
        final List<Object> entsA;
        final List<Object> entsB;
        final Scored[][] detail;
        final OwnerMode owners;
        final boolean partial;
        final List<OwnerRow> rowsA;
        final List<OwnerRow> rowsB;

        Builder(ParsedName pa, ParsedName pb, List<Object> entsA, List<Object> entsB, Scored[][] detail, OwnerMode owners,
                boolean partial, List<OwnerRow> rowsA, List<OwnerRow> rowsB) {
            this.pa = pa;
            this.pb = pb;
            this.entsA = entsA;
            this.entsB = entsB;
            this.detail = detail;
            this.owners = owners;
            this.partial = partial;
            this.rowsA = rowsA;
            this.rowsB = rowsB;
        }

        MatchResult result(Integer i, Integer j, double score, List<String> extra) {
            List<String> reasons = new ArrayList<>();
            if (i != null) {
                List<String> own = detail[i][j].reasons;
                if (!own.isEmpty()) {
                    reasons.addAll(own);
                } else if (score == 0) {
                    reasons.add("no part agrees");
                }
            }
            reasons.addAll(extra);
            String left = i != null ? entsA.get(i).toString() : pa.raw;
            String right = j != null ? entsB.get(j).toString() : pb.raw;
            return new MatchResult(Py.round(score, 3), reasons, left, right, owners, partial, rowsA, rowsB);
        }
    }
}
