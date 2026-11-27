"""The lowest energies published for binary sequences of length N (the low-autocorrelation
binary sequence problem), with a sequence that has each energy. Two sources:

A. Zhang, Shen, Kumar, Pistoia, "New Improvements in Solving Large LABS Instances Using
   Massively Parallelizable Memetic Tabu Search", arXiv 2504.00987v2 (2025), Table 2.
   Sequences written as hex, kind "padded" (see labs.from_hex_padded).
B. "Parallel Self-Avoiding Walks for a Low-Autocorrelation Binary Sequences Problem" (the
   sokolskew solver), arXiv 2210.15962v2 (2022), Table 1. Skew-symmetric sequences, of which
   the hex gives the first half, kind "skew" (see labs.from_hex_skew).

BEST[N] is the lowest energy published for length N, found by search and not proved optimal
(the brief tells agents so).

PUBLISHED[N] = (kind, hex) is the published sequence that has energy BEST[N]. These sequences
are used ONLY by the tests, to prove each BEST value by recomputing its energy: they are never
placed in an agent's folder and never appear in the brief or in any feedback.
"""

BEST = {
    92: 490, 98: 529, 99: 553, 104: 600, 106: 645, 107: 645, 108: 670, 109: 658,
    110: 707, 112: 728, 113: 736, 114: 777, 116: 802, 118: 807, 119: 787, 120: 824,
    171: 1669, 185: 1932, 193: 2040, 197: 2162, 199: 2187, 219: 2605, 223: 2727,
}

PUBLISHED = {
    # source A, Table 2
    92: ("padded", "EE01C0E77667DD34DAE94B5"),
    98: ("padded", "993A76393CDB4BCF78FF00AA8"),
    99: ("padded", "0CF30C003783CBCC8DA92AAD4"),
    104: ("padded", "0F80F3C20AAB1844295B6ED666"),
    106: ("padded", "696D27CA748C66071EAFDD1177C"),
    107: ("padded", "E3C5CA9D21C2792DED3FC88AEEE"),
    108: ("padded", "F2401F3D9FF1CF46D58D96AA959"),
    109: ("padded", "DA62534CFBB114B94A3EBE3BE1F8"),
    110: ("padded", "33F83762F128DF55064B5B7BE79C"),
    112: ("padded", "A0496A493FAECCC8AFC3D50E738F"),
    113: ("padded", "5C3E8E2CC45A6DD1B794047295800"),
    114: ("padded", "B6C3648DB19C8C387A9EAA8578000"),
    116: ("padded", "52DF72096B92DCC87407044C8E1D5"),
    118: ("padded", "E003FB9F87C674E5CD6D34CCB2AD54"),
    119: ("padded", "81F0200DDD2B8C4E654E18ACA9A69A"),
    120: ("padded", "84AD68060864EE7989E1A6C0BA7551"),
    # source B, Table 1
    171: ("skew", "07F018C27F3C01849035B3"),
    185: ("skew", "0119ED2F78CF6800A4DE0623"),
    193: ("skew", "020C18D1A749035A04EFECC5A"),
    197: ("skew", "11556D25B59128BF09CDD2641"),
    199: ("skew", "0B09049607E02FB345D6C88E7"),
    219: ("skew", "0F1B163E62ACAA8F7814BF89231D"),
    223: ("skew", "03DC43EE6531A21CD95E148C084A"),
}
