"""python -m namematch "NAME A" "NAME B" [--level relaxed|standard|strict] [--owners any|all_a|all]  ->  score, band, decision and reasons."""

import argparse

from . import ACCEPT_LEVELS, OWNER_MODES, match, parse


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m namematch", description="Score two names: score, band, decision and reasons.")
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--level", choices=list(ACCEPT_LEVELS), default="standard",
                    help="accept at 0.65 (relaxed), 0.80 (standard) or 0.95 (strict)")
    ap.add_argument("--owners", choices=list(OWNER_MODES), default="any")
    args = ap.parse_args()
    a, b, level = args.a, args.b, args.level
    r = match(a, b, owners=args.owners, level=level)
    print(f"score  {r.score:.3f}  ({r.band})")
    print(f"{'accepted' if r.accepted else 'not accepted'} at the {level} level ({ACCEPT_LEVELS[level]:.2f})")
    print(f"pair   {r.left}  ~  {r.right}")
    for reason in r.reasons:
        print(f"  - {reason}")
    print(f"parsed A: {parse(a).persons} {parse(a).orgs}")
    print(f"parsed B: {parse(b).persons} {parse(b).orgs}")


if __name__ == "__main__":
    main()
