use bioez_native::primers::{
    analyze_primer_pair, analyze_primers, calc_hairpin_dg, calc_heterodimer_dg, calc_homodimer_dg,
    calc_tm, DEFAULT_DNA_CONC, DEFAULT_DNTP_CONC, DEFAULT_DV_CONC, DEFAULT_MV_CONC, DEFAULT_TEMP_C,
};
use bioez_native::rna_fold::{fold_rna, rna_layout_coords, MAX_RNA_LEN};

#[test]
fn integration_primer_tm_published_santalucia_values() {
    // 1 M NaCl, 100 uM (100_000 nM) non-self-complementary duplexes from SantaLucia (1998) PNAS.
    // Check that 20-mer PCR primers under standard BioEZ PCR buffer match published SantaLucia + von Ahsen.
    let cases = [
        ("ATGGTGCATCTGACTCCTGA", 58.42),
        ("TTAGTGATACTTGTGGGCCA", 56.14),
        ("GCGCGCGCAAAAGCGCGCGC", 74.39),
        ("GAATTCGAATTCGAATTC", 47.79),
    ];
    for (seq, expected) in cases {
        let tm = calc_tm(
            seq,
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
            DEFAULT_DNA_CONC,
        )
        .unwrap();
        assert!(
            (tm - expected).abs() <= 0.15,
            "seq={seq}: got {tm:.3}, expected {expected:.2}"
        );
    }
}

#[test]
fn integration_primer_hairpin_homodimer_heterodimer() {
    // Strong GC stem-loop primer -> negative hairpin & strong homodimer.
    let hp = calc_hairpin_dg(
        "GCGCGCGCAAAAGCGCGCGC",
        DEFAULT_TEMP_C,
        DEFAULT_MV_CONC,
        DEFAULT_DV_CONC,
        DEFAULT_DNTP_CONC,
    )
    .unwrap()
    .expect("GC stem-loop must have hairpin");
    assert!(hp < -7.0, "hp={hp}");

    // Palindromic EcoRI repeat -> negative homodimer.
    let hm = calc_homodimer_dg(
        "GAATTCGAATTCGAATTC",
        DEFAULT_TEMP_C,
        DEFAULT_MV_CONC,
        DEFAULT_DV_CONC,
        DEFAULT_DNTP_CONC,
    )
    .unwrap()
    .expect("EcoRI repeat must form homodimer");
    assert!(hm < -12.0, "hm={hm}");

    // Well-designed primer pair should have mild/low cross-dimer.
    let pair = analyze_primer_pair(
        "ATGGTGCATCTGACTCCTGA",
        "TTAGTGATACTTGTGGGCCA",
        DEFAULT_MV_CONC,
        DEFAULT_DV_CONC,
        DEFAULT_DNTP_CONC,
        DEFAULT_DNA_CONC,
        DEFAULT_TEMP_C,
    )
    .unwrap();
    assert_eq!(pair.primers.len(), 2);
    assert_eq!(pair.primers[0].length, 20);
    assert_eq!(pair.primers[1].length, 20);
    assert_eq!(pair.primers[0].tm, 58.4);
    assert_eq!(pair.primers[1].tm, 56.1);
    let pair_info = pair.pair.unwrap();
    assert_eq!(pair_info.tm_difference, 2.3);
    if let Some(cdg) = pair_info.cross_dimer_dg {
        assert!(cdg > -9.0, "well-designed HBB primers shouldn't exceed -9 concern: {cdg}");
    }

    // 3'-complementary primers must show strong heterodimer.
    let bad_cross = calc_heterodimer_dg(
        "AAAAAAAAGGCGCGCC",
        "TTTTTTTTGGCGCGCC",
        DEFAULT_TEMP_C,
        DEFAULT_MV_CONC,
        DEFAULT_DV_CONC,
        DEFAULT_DNTP_CONC,
    )
    .unwrap()
    .expect("3' palindromic GCGCGCC must cross-dimerize");
    assert!(bad_cross < -8.0, "bad_cross={bad_cross}");
}

#[test]
fn integration_primer_validation_bounds() {
    assert!(analyze_primers(&[], 50.0, 1.5, 0.6, 50.0, 37.0).is_err());
    let too_many = vec![("P".to_string(), "ATGGTGCATCTGACTCCTGA".to_string()); 5];
    assert!(analyze_primers(&too_many, 50.0, 1.5, 0.6, 50.0, 37.0).is_err());
    assert!(analyze_primers(
        &[("Short".to_string(), "ACGTACG".to_string())],
        50.0,
        1.5,
        0.6,
        50.0,
        37.0
    )
    .is_err());
    assert!(analyze_primers(
        &[("Long".to_string(), "A".repeat(61))],
        50.0,
        1.5,
        0.6,
        50.0,
        37.0
    )
    .is_err());
    assert!(analyze_primers(
        &[("Bad".to_string(), "ATGGTGCATCTGACTCCTGX".to_string())],
        50.0,
        1.5,
        0.6,
        50.0,
        37.0
    )
    .is_err());
}

#[test]
fn integration_rna_folding_motifs_and_invariants() {
    // 1. Hairpin with minimum loop size 3.
    let tri = fold_rna("GGGGAAAGCCC").unwrap();
    assert!(tri.mfe < 0.0 && tri.pairs >= 3);

    // 2. Two-hairpin sequence from BioEZ test suite.
    let two = fold_rna("GGGAAAUCCCAGGGAAACCCU").unwrap();
    assert_eq!(two.structure, "(((....)))((((...))))");
    assert_eq!(two.pairs, 7);
    assert!(two.mfe < -5.0);

    // 3. Bulge loop stability test: stem with 1-nt bulge still folds cleanly.
    let bulge = fold_rna("GGGGAGGGGAAAACCCCCCCC").unwrap();
    assert!(bulge.mfe < -10.0 && bulge.pairs >= 7);

    // 4. Internal loop test.
    let internal = fold_rna("GGGGAAAGGGGAAAACCCCUUCCCC").unwrap();
    assert!(internal.mfe < -10.0 && internal.pairs >= 7);

    // 5. Poly-A / Poly-C unstructured RNA -> MFE 0.0, zero pairs.
    let poly_a = fold_rna("AAAAAAAAAAAAAAAAAAAA").unwrap();
    assert_eq!(poly_a.structure, "....................");
    assert_eq!(poly_a.pairs, 0);
    assert_eq!(poly_a.mfe, 0.0);

    // 6. FASTA header stripping and whitespace handling.
    let fasta = fold_rna(">demo_hairpin\nGGGG AAAA\nCCCC").unwrap();
    assert_eq!(fasta.sequence, "GGGGAAAACCCC");
    assert_eq!(fasta.structure, "((((....))))");

    // 7. Reject > 1000 nt and invalid bases.
    assert!(fold_rna(&"A".repeat(MAX_RNA_LEN + 1)).is_err());
    assert!(fold_rna("GGGXCCC").is_err());
    assert!(fold_rna("").is_err());

    // 8. 2D layout coordinates produce distinct finite positions for cloverleaf.
    let trna = fold_rna(
        "GCGGAUUUAGCUCAGUUGGGAGAGCGCCAGACUGAAGAUCUGGAGGUCCUGUGUUCGAUCCACAGAAUUCGCACCA",
    )
    .unwrap();
    let coords = rna_layout_coords(&trna.structure).unwrap();
    assert_eq!(coords.len(), trna.sequence.len());
    assert!(coords.iter().all(|(x, y)| x.is_finite() && y.is_finite()));
}
