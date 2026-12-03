package io.github.msinghal34.namematch;

/**
 * Confidence that the two strings name the same person, from the strongest band to the weakest. Only
 * {@link #HIGH} is safe to accept automatically; the library decides nothing below it.
 */
public enum Band {
    /** 0.80 and above: high confidence, about 99.6% the same person; safe to accept automatically. */
    HIGH("high", 0.80),
    /** 0.65 to 0.80: medium confidence; for an officer. */
    MEDIUM("medium", 0.65),
    /** 0.35 to 0.65: low confidence; for an officer. */
    LOW("low", 0.35),
    /** Below 0.35: very low confidence, mostly different people; for a senior officer on appeal. */
    VERY_LOW("very_low", 0.0);

    private final String id;
    private final double floor;

    Band(String id, double floor) {
        this.id = id;
        this.floor = floor;
    }

    /** The band's name as the Python library writes it: "high", "medium", "low" or "very_low". */
    public String id() {
        return id;
    }

    /** The lowest score in this band. */
    public double floor() {
        return floor;
    }

    /** The band a score falls in. */
    public static Band of(double score) {
        for (Band b : values()) {
            if (score >= b.floor) {
                return b;
            }
        }
        return VERY_LOW;
    }
}
