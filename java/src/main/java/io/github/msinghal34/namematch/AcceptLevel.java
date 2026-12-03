package io.github.msinghal34.namematch;

/**
 * The score at which a pair is accepted without an officer. Measured on 54,197 labelled pairs: relaxed finds 97% of
 * true matches with about 1 accept in 100 wrong, standard 94% with about 1 in 250, strict 84% with about 1 in 1,000.
 */
public enum AcceptLevel {
    /** Accept at 0.65 and above. */
    RELAXED("relaxed", 0.65),
    /** Accept at 0.80 and above (the default): the {@link Band#HIGH} band. */
    STANDARD("standard", 0.80),
    /** Accept at 0.95 and above. */
    STRICT("strict", 0.95);

    private final String id;
    private final double line;

    AcceptLevel(String id, double line) {
        this.id = id;
        this.line = line;
    }

    /** The level's name as the Python library writes it: "relaxed", "standard" or "strict". */
    public String id() {
        return id;
    }

    /** The lowest score accepted at this level. */
    public double line() {
        return line;
    }

    /** The level with this id ("relaxed", "standard" or "strict"). */
    public static AcceptLevel fromId(String id) {
        for (AcceptLevel l : values()) {
            if (l.id.equals(id)) {
                return l;
            }
        }
        throw new IllegalArgumentException("level must be one of relaxed, standard, strict; got " + id);
    }
}
