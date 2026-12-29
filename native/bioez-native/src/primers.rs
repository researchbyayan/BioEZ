//! Clean-room MIT implementation of DNA primer nearest-neighbor thermodynamics.
//!
//! Strictly derived from peer-reviewed published literature:
//! - SantaLucia, J. Jr. (1998) "A unified view of polymer, dumbbell, and oligonucleotide
//!   DNA nearest-neighbor thermodynamics", PNAS 95(4):1460-1465.
//! - SantaLucia, J. Jr. & Hicks, D. (2004) "The thermodynamics of DNA structural motifs",
//!   Annu. Rev. Biophys. Biomol. Struct. 33:415-440.
//! - von Ahsen, N., Wittwer, C. T. & Schütz, E. (2001) "Oligonucleotide melting
//!   temperatures under PCR conditions: nearest-neighbor corrections for Mg2+,
//!   deoxynucleotide triphosphate, and dimethyl sulfoxide concentrations with
//!   comparison to alternative empirical formulas", Clin. Chem. 47(11):1956-1961.
//! - Allawi, H. T. & SantaLucia, J. Jr. (1997, 1998a, 1998b, 1998c) & Peyret, N. et al.
//!   (1999) single internal DNA mismatch nearest-neighbor parameters.
//! - Bommarito, S., Peyret, N. & SantaLucia, J. Jr. (2000) "Thermodynamic parameters for
//!   DNA sequences with dangling ends", Nucleic Acids Research 28(9):1929-1934.
//! - SantaLucia, J. Jr. & Peyret, N. (2001) DNA terminal mismatch parameters.

/// Gas constant R in cal / (mol * K).
const R_CAL: f64 = 1.987;
/// 0 °C in Kelvin.
const ZERO_C_K: f64 = 273.15;
/// Maximum internal/bulge loop size considered in DNA hairpin/dimer DP.
const MAX_LOOP: usize = 30;
/// Minimum unpaired nucleotides in a DNA hairpin loop.
const MIN_HAIRPIN_LOOP: usize = 3;
/// BioEZ primer count & length limits.
pub const MAX_PRIMERS: usize = 4;
pub const MIN_PRIMER_LEN: usize = 8;
pub const MAX_PRIMER_LEN: usize = 60;

/// Base encoding: A=0, C=1, G=2, T=3, N=4.
/// Watson-Crick complements satisfy `a + b == 3` for `a, b < 4`.
const BASE_A: usize = 0;
const BASE_C: usize = 1;
const BASE_G: usize = 2;
const BASE_T: usize = 3;
const BASE_N: usize = 4;

const INF: f64 = 1.0e9;

/// Default PCR conditions matching BioEZ (`50 mM Na+, 1.5 mM Mg2+, 0.6 mM dNTP, 50 nM primer, 37 °C`).
pub const DEFAULT_MV_CONC: f64 = 50.0;
pub const DEFAULT_DV_CONC: f64 = 1.5;
pub const DEFAULT_DNTP_CONC: f64 = 0.6;
pub const DEFAULT_DNA_CONC: f64 = 50.0;
pub const DEFAULT_TEMP_C: f64 = 37.0;

pub const PRIMERS_SOURCE: &str =
    "Calculated locally with BioEZ Native (SantaLucia 1998/2004 nearest-neighbour model, \
     50 mM Na\u{207a}, 1.5 mM Mg\u{00b2}\u{207a}, 50 nM primer). \u{0394}G values in kcal/mol; below about \u{2212}9 is a concern.";

/// Unified Watson-Crick nearest-neighbor parameters at 1 M NaCl
/// (SantaLucia 1998, PNAS 95:1460-1465, Table 1).
/// Indexed by `[b1][b2]` for `5'-b1 b2-3' / 3'-comp(b1) comp(b2)-5'`.
/// Tuples are `(delta_H [kcal/mol], delta_S [cal/(mol*K)])`.
const WC_STACK: [[(f64, f64); 4]; 4] = [
    // b1 = A
    [
        (-7.9, -22.2), // AA/TT
        (-8.4, -22.4), // AC/TG (= GT/CA)
        (-7.8, -21.0), // AG/TC (= CT/GA)
        (-7.2, -20.4), // AT/TA
    ],
    // b1 = C
    [
        (-8.5, -22.7), // CA/GT
        (-8.0, -19.9), // CC/GG (= GG/CC)
        (-10.6, -27.2), // CG/GC
        (-7.8, -21.0), // CT/GA
    ],
    // b1 = G
    [
        (-8.2, -22.2), // GA/CT
        (-9.8, -24.4), // GC/CG
        (-8.0, -19.9), // GG/CC
        (-8.4, -22.4), // GT/CA
    ],
    // b1 = T
    [
        (-7.2, -21.3), // TA/AT
        (-8.2, -22.2), // TC/AG (= GA/CT)
        (-8.5, -22.7), // TG/AC (= CA/GT)
        (-7.9, -22.2), // TT/AA (= AA/TT)
    ],
];

/// Terminal initiation parameters (SantaLucia 1998, PNAS Table 1).
const INIT_GC: (f64, f64) = (0.1, -2.8);
const INIT_AT: (f64, f64) = (2.3, 4.1);
/// Self-complementary duplex symmetry entropy penalty (cal/(mol*K)).
const SYM_DS: f64 = -1.4;

/// Single internal DNA mismatch nearest-neighbor parameters at 1 M NaCl
/// (Allawi & SantaLucia 1997-1998; Peyret et al. 1999).
/// Indexed by `[x][y][z]` for `5'-x y-3' / 3'-comp(x) z-5'` where `(x, comp(x))` is WC
/// and `(y, z)` is a mismatch. Tuples are `(dH kcal/mol, dS cal/(mol*K))`.
const INTERNAL_MISMATCH: [[[(f64, f64); 4]; 4]; 4] = [
    // x = A (w = T)
    [
        [(1.2, 1.7), (2.3, 4.6), (-0.6, -2.3), (0.0, 0.0)],   // y = A
        [(5.3, 14.6), (0.0, -4.4), (0.0, 0.0), (0.7, 0.2)],   // y = C
        [(-0.7, -2.3), (0.0, 0.0), (-3.1, -9.5), (1.0, 0.9)], // y = G
        [(0.0, 0.0), (-1.2, -6.2), (-2.5, -8.3), (-2.7, -10.8)], // y = T
    ],
    // x = C (w = G)
    [
        [(-0.9, -4.2), (1.9, 3.7), (-0.7, -2.3), (0.0, 0.0)],    // y = A
        [(0.6, -0.6), (-1.5, -7.2), (0.0, 0.0), (-0.8, -4.5)],   // y = C
        [(-4.0, -13.2), (0.0, 0.0), (-4.9, -15.3), (-4.1, -11.7)], // y = G
        [(0.0, 0.0), (-1.5, -6.1), (-2.8, -8.0), (-5.0, -15.8)], // y = T
    ],
    // x = G (w = C)
    [
        [(-2.9, -9.8), (5.2, 14.2), (-0.6, -1.0), (0.0, 0.0)],   // y = A
        [(-0.7, -3.8), (3.6, 8.9), (0.0, 0.0), (2.3, 5.4)],      // y = C
        [(0.5, 3.2), (0.0, 0.0), (-6.0, -15.8), (3.3, 10.4)],    // y = G
        [(0.0, 0.0), (5.2, 13.5), (-4.4, -12.3), (-2.2, -8.4)],  // y = T
    ],
    // x = T (w = A)
    [
        [(4.7, 12.9), (3.4, 8.0), (0.7, 0.7), (0.0, 0.0)],       // y = A
        [(7.6, 20.2), (6.1, 16.4), (0.0, 0.0), (1.2, 0.7)],      // y = C
        [(3.0, 7.4), (0.0, 0.0), (1.6, 3.6), (-0.1, -1.7)],      // y = G
        [(0.0, 0.0), (1.0, 0.7), (-1.3, -5.3), (0.2, -1.5)],     // y = T
    ],
];

/// DNA terminal mismatch nearest-neighbor parameters at 1 M NaCl
/// (SantaLucia & Peyret 2001; SantaLucia & Hicks 2004).
/// Indexed by `[x][y][z]` for `5'-x y-3' / 3'-comp(x) z-5'`.
const TERMINAL_MISMATCH: [[[(f64, f64); 4]; 4]; 4] = [
    // x = A (w = T)
    [
        [(-3.1, -7.8), (-1.6, -4.0), (-1.9, -4.4), (0.0, 0.0)],
        [(-1.8, -3.8), (-0.1, 0.5), (0.0, 0.0), (-0.9, -1.7)],
        [(-2.5, -5.9), (0.0, 0.0), (-1.1, -2.1), (-3.2, -8.7)],
        [(0.0, 0.0), (-2.3, -6.3), (-3.5, -9.4), (-2.4, -6.5)],
    ],
    // x = C (w = G)
    [
        [(-4.3, -10.7), (-2.6, -5.9), (-3.9, -9.6), (0.0, 0.0)],
        [(-2.7, -6.0), (-2.1, -5.1), (0.0, 0.0), (-3.2, -8.0)],
        [(-6.0, -15.5), (0.0, 0.0), (-3.8, -9.5), (-3.8, -9.0)],
        [(0.0, 0.0), (-3.9, -10.6), (-6.6, -18.7), (-6.1, -16.9)],
    ],
    // x = G (w = C)
    [
        [(-8.0, -22.5), (-5.0, -13.8), (-4.3, -11.1), (0.0, 0.0)],
        [(-3.2, -7.1), (-3.9, -10.6), (0.0, 0.0), (-4.9, -13.5)],
        [(-4.6, -11.4), (0.0, 0.0), (-6.0, -15.8), (-5.7, -15.9)],
        [(0.0, 0.0), (-3.0, -7.8), (-5.9, -16.1), (-7.4, -21.2)],
    ],
    // x = T (w = A)
    [
        [(-2.5, -6.3), (-2.3, -5.9), (-2.0, -4.7), (0.0, 0.0)],
        [(-2.7, -7.0), (-0.7, -1.3), (0.0, 0.0), (-2.5, -6.3)],
        [(-2.4, -5.8), (0.0, 0.0), (-1.1, -2.7), (-3.9, -10.5)],
        [(0.0, 0.0), (-0.7, -1.2), (-3.6, -9.8), (-3.2, -8.9)],
    ],
];

/// 5' DNA dangling end parameters (Bommarito, Peyret & SantaLucia 2000, NAR 28:1929-1934).
/// Indexed by `[pair_5p][dangle_5p]` for `5'-dangle_5p pair_5p-3' / 3'-. comp(pair_5p)-5'`.
const DANGLE5: [[(f64, f64); 4]; 4] = [
    // pair_5p = A
    [(0.2, 2.3), (0.6, 3.3), (-1.1, -1.6), (-6.9, -20.0)],
    // pair_5p = C
    [(-6.3, -17.1), (-4.4, -12.6), (-5.1, -14.0), (-4.0, -10.9)],
    // pair_5p = G
    [(-3.7, -10.0), (-4.0, -11.9), (-3.9, -10.9), (-4.9, -13.8)],
    // pair_5p = T
    [(-2.9, -7.6), (-4.1, -13.0), (-4.2, -15.0), (-0.2, -0.5)],
];

/// 3' DNA dangling end parameters (Bommarito, Peyret & SantaLucia 2000, NAR 28:1929-1934).
/// Indexed by `[pair_3p][dangle_3p]` for `5'-pair_3p dangle_3p-3' / 3'-comp(pair_3p) .-5'`.
const DANGLE3: [[(f64, f64); 4]; 4] = [
    // pair_3p = A
    [(-0.5, -1.1), (4.7, 14.2), (-4.1, -13.1), (-3.8, -12.6)],
    // pair_3p = C
    [(-5.9, -16.5), (-2.6, -7.4), (-3.2, -10.4), (-5.2, -15.0)],
    // pair_3p = G
    [(-2.1, -3.9), (-0.2, -0.1), (-3.9, -11.2), (-4.4, -13.1)],
    // pair_3p = T
    [(-0.7, -0.8), (4.4, 14.9), (-1.6, -3.6), (2.9, 10.4)],
];

/// DNA hairpin loop initiation ΔG°_37 (kcal/mol) at 1 M NaCl
/// (SantaLucia & Hicks 2004, Annu. Rev. Biophys. 33:415-440, Table 4).
const HAIRPIN_INIT_37: [f64; 10] = [
    0.0, 0.0, 0.0,
    3.5, // n = 3
    3.5, // n = 4
    3.3, // n = 5
    4.0, // n = 6
    4.2, // n = 7
    4.3, // n = 8
    4.5, // n = 9
];

/// DNA bulge loop initiation ΔG°_37 (kcal/mol) at 1 M NaCl (SantaLucia & Hicks 2004, Table 4).
const BULGE_INIT_37: [f64; 10] = [
    0.0,
    4.0, // n = 1 (plus flanking stack)
    2.9, // n = 2
    3.1, // n = 3
    3.2, // n = 4
    3.3, // n = 5
    3.5, // n = 6
    3.7, // n = 7
    3.9, // n = 8
    4.1, // n = 9
];

/// DNA internal loop initiation ΔG°_37 (kcal/mol) at 1 M NaCl (SantaLucia & Hicks 2004, Table 4).
const INTERNAL_INIT_37: [f64; 10] = [
    0.0, 0.0, 0.0,
    3.2, // n = 3
    3.6, // n = 4
    4.0, // n = 5
    4.4, // n = 6
    4.6, // n = 7
    4.8, // n = 8
    4.9, // n = 9
];

/// Special stable DNA triloop bonuses (SantaLucia & Hicks 2004, Table 2; kcal/mol at 37 °C).
/// 5-mer format: closing_5p + 3-nt loop + closing_3p.
const DNA_TRILOOPS: &[(&[u8; 5], f64)] = &[
    (b"AGAAT", -1.5),
    (b"CGAAG", -1.5),
    (b"CGATG", -1.5),
    (b"GGAAC", -1.5),
    (b"TGAAA", -1.5),
    (b"TGATA", -1.5),
    (b"CAAAG", -1.0),
    (b"GAAAC", -1.0),
];

/// Special stable DNA tetraloop bonuses (SantaLucia & Hicks 2004, Table 2; kcal/mol at 37 °C).
/// 6-mer format: closing_5p + 4-nt loop + closing_3p.
const DNA_TETRALOOPS: &[(&[u8; 6], f64)] = &[
    (b"CGAAAG", -3.0),
    (b"GGAAAC", -3.0),
    (b"CGGAAG", -2.5),
    (b"GGGAAC", -2.5),
    (b"CGCAAG", -2.0),
    (b"CGGTAG", -2.0),
    (b"CGTGAG", -2.0),
    (b"GGCAAC", -2.0),
    (b"CGAGAG", -1.5),
    (b"CGTACG", -1.5),
    (b"CGTTAG", -1.5),
    (b"GGAGAC", -1.5),
    (b"GGGGAC", -1.5),
    (b"GTTAAC", -1.5),
    (b"TGAAAA", -1.5),
    (b"TGCAAT", -1.5),
];

#[inline]
fn is_wc(a: usize, b: usize) -> bool {
    a < 4 && b < 4 && (a + b == 3)
}

#[inline]
fn is_at_base(b: usize) -> bool {
    b == BASE_A || b == BASE_T
}

#[inline]
fn dh_ds_to_dg(dh: f64, ds: f64, temp_k: f64) -> f64 {
    dh - temp_k * (ds / 1000.0)
}

/// Encode DNA sequence (whitespace stripped, uppercase) into 0..=4 bases.
fn encode_dna(seq: &str) -> Result<(String, Vec<usize>), String> {
    let mut cleaned = String::with_capacity(seq.len());
    let mut bases = Vec::with_capacity(seq.len());
    for ch in seq.chars() {
        if ch.is_ascii_whitespace() {
            continue;
        }
        let u = ch.to_ascii_uppercase();
        let code = match u {
            'A' => BASE_A,
            'C' => BASE_C,
            'G' => BASE_G,
            'T' => BASE_T,
            'N' => BASE_N,
            _ => {
                return Err(format!(
                    "The DNA sequence contains an invalid nucleotide: '{}'.",
                    u
                ))
            }
        };
        cleaned.push(u);
        bases.push(code);
    }
    if bases.is_empty() {
        return Err("The DNA sequence is empty.".to_string());
    }
    Ok((cleaned, bases))
}

/// Compute effective monovalent salt concentration [Na+]_eq in Molar
/// using von Ahsen, Wittwer & Schütz (2001):
///   [Na+]_eq (mM) = [Na+] + 120 * sqrt(max(0, [Mg2+] - [dNTP]))
#[inline]
fn effective_na_molar(mv_conc: f64, dv_conc: f64, dntp_conc: f64) -> Result<f64, String> {
    if !mv_conc.is_finite() || !dv_conc.is_finite() || !dntp_conc.is_finite() {
        return Err("Salt and dNTP concentrations must be finite numbers.".to_string());
    }
    if mv_conc < 0.0 || dv_conc < 0.0 || dntp_conc < 0.0 {
        return Err("Salt and dNTP concentrations must be non-negative.".to_string());
    }
    let mg_free = (dv_conc - dntp_conc).max(0.0);
    let na_eq_mm = mv_conc + 120.0 * mg_free.sqrt();
    if na_eq_mm <= 0.0 {
        return Err("Effective monovalent salt concentration must be positive.".to_string());
    }
    Ok(na_eq_mm / 1000.0)
}

#[inline]
fn is_self_complementary(bases: &[usize]) -> bool {
    let n = bases.len();
    if n == 0 || n % 2 != 0 {
        return false;
    }
    for i in 0..(n / 2) {
        if !is_wc(bases[i], bases[n - 1 - i]) {
            return false;
        }
    }
    true
}

/// Nearest-neighbor (dH, dS) for a single step, averaging over ACGT if either base is N.
#[inline]
fn wc_step_dh_ds(b1: usize, b2: usize) -> (f64, f64) {
    if b1 < 4 && b2 < 4 {
        return WC_STACK[b1][b2];
    }
    let mut sum_h = 0.0;
    let mut sum_s = 0.0;
    let mut count = 0.0;
    let r1 = if b1 < 4 { b1..=b1 } else { 0..=3 };
    for a in r1 {
        let r2 = if b2 < 4 { b2..=b2 } else { 0..=3 };
        for b in r2 {
            let (h, s) = WC_STACK[a][b];
            sum_h += h;
            sum_s += s;
            count += 1.0;
        }
    }
    (sum_h / count, sum_s / count)
}

#[inline]
fn terminal_init_dh_ds(b: usize) -> (f64, f64) {
    match b {
        BASE_A | BASE_T => INIT_AT,
        BASE_C | BASE_G => INIT_GC,
        _ => (
            0.5 * (INIT_AT.0 + INIT_GC.0),
            0.5 * (INIT_AT.1 + INIT_GC.1),
        ),
    }
}

/// Calculate DNA oligonucleotide melting temperature Tm (°C) using the unified
/// SantaLucia (1998) nearest-neighbor model with von Ahsen et al. (2001)
/// divalent Mg2+ / dNTP salt correction.
///
/// Arguments:
/// - `seq`: DNA sequence (`A, C, G, T, N`)
/// - `mv_conc`: monovalent cation `[Na+]` concentration in mM (default `50.0`)
/// - `dv_conc`: divalent cation `[Mg2+]` concentration in mM (default `1.5`)
/// - `dntp_conc`: total dNTP concentration in mM (default `0.6`)
/// - `dna_conc`: primer strand concentration in nM (default `50.0`)
pub fn calc_tm(
    seq: &str,
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
    dna_conc: f64,
) -> Result<f64, String> {
    let (_, bases) = encode_dna(seq)?;
    if bases.len() < 2 {
        return Err("Primer sequence must be at least 2 nucleotides long.".to_string());
    }
    if !dna_conc.is_finite() || dna_conc <= 0.0 {
        return Err("DNA concentration must be a positive number.".to_string());
    }
    let na_m = effective_na_molar(mv_conc, dv_conc, dntp_conc)?;

    let mut dh = 0.0;
    let mut ds = 0.0;
    for i in 0..(bases.len() - 1) {
        let (h, s) = wc_step_dh_ds(bases[i], bases[i + 1]);
        dh += h;
        ds += s;
    }

    let (h_left, s_left) = terminal_init_dh_ds(bases[0]);
    let (h_right, s_right) = terminal_init_dh_ds(bases[bases.len() - 1]);
    dh += h_left + h_right;
    ds += s_left + s_right;

    let self_comp = is_self_complementary(&bases);
    if self_comp {
        ds += SYM_DS;
    }

    // SantaLucia (1998) Eq. 2 salt correction: dS([Na+]) = dS(1M) + 0.368 * (N - 1) * ln([Na+])
    let n_steps = (bases.len() - 1) as f64;
    let ds_salt = ds + 0.368 * n_steps * na_m.ln();

    let c_t = dna_conc * 1.0e-9;
    let c_eff = if self_comp { c_t } else { c_t / 4.0 };
    let denom = ds_salt + R_CAL * c_eff.ln();
    if denom.abs() < 1.0e-12 {
        return Err("Degenerate thermodynamic entropy denominator.".to_string());
    }
    let tm_c = (dh * 1000.0) / denom - ZERO_C_K;
    Ok(tm_c)
}

/// Hairpin loop initiation ΔG (kcal/mol) scaled entropically to `temp_k`
/// using SantaLucia & Hicks (2004) Table 4 & Jacobson-Stockmayer extrapolation.
#[inline]
fn hairpin_init_dg(loop_len: usize, temp_k: f64) -> f64 {
    let t37 = ZERO_C_K + 37.0;
    let dg37 = if loop_len < HAIRPIN_INIT_37.len() {
        HAIRPIN_INIT_37[loop_len]
    } else {
        HAIRPIN_INIT_37[9] + 2.44 * (R_CAL / 1000.0) * t37 * ((loop_len as f64) / 9.0).ln()
    };
    // Purely entropic loop closure scales linearly with absolute temperature T.
    dg37 * (temp_k / t37)
}

#[inline]
fn bulge_init_dg(bulge_len: usize, temp_k: f64) -> f64 {
    let t37 = ZERO_C_K + 37.0;
    let dg37 = if bulge_len < BULGE_INIT_37.len() {
        BULGE_INIT_37[bulge_len]
    } else {
        BULGE_INIT_37[9] + 2.44 * (R_CAL / 1000.0) * t37 * ((bulge_len as f64) / 9.0).ln()
    };
    dg37 * (temp_k / t37)
}

#[inline]
fn internal_init_dg(total_len: usize, n1: usize, n2: usize, temp_k: f64) -> f64 {
    let t37 = ZERO_C_K + 37.0;
    let base37 = if total_len < INTERNAL_INIT_37.len() {
        INTERNAL_INIT_37[total_len]
    } else {
        INTERNAL_INIT_37[9] + 2.44 * (R_CAL / 1000.0) * t37 * ((total_len as f64) / 9.0).ln()
    };
    let asym37 = (0.3 * (n1.abs_diff(n2) as f64)).min(3.0);
    (base37 + asym37) * (temp_k / t37)
}

#[inline]
fn dna_special_loop_bonus(cleaned: &[u8], i: usize, j: usize, temp_k: f64) -> f64 {
    let loop_len = j - i - 1;
    let t_scale = temp_k / (ZERO_C_K + 37.0);
    if loop_len == 3 {
        let sub = &cleaned[i..=j];
        for &(pat, bonus37) in DNA_TRILOOPS {
            if sub == pat {
                return bonus37 * t_scale;
            }
        }
    } else if loop_len == 4 {
        let sub = &cleaned[i..=j];
        for &(pat, bonus37) in DNA_TETRALOOPS {
            if sub == pat {
                return bonus37 * t_scale;
            }
        }
    }
    0.0
}

#[inline]
fn terminal_mismatch_dg(x: usize, y: usize, z: usize, temp_k: f64) -> f64 {
    if x >= 4 || y >= 4 || z >= 4 || is_wc(y, z) {
        return 0.0;
    }
    let (dh, ds) = TERMINAL_MISMATCH[x][y][z];
    dh_ds_to_dg(dh, ds, temp_k)
}

#[inline]
fn internal_1x1_dg(
    x1: usize,
    m1: usize,
    m2: usize,
    x2: usize,
    temp_k: f64,
    dg_salt_step: f64,
) -> f64 {
    if x1 >= 4 || x2 >= 4 || m1 >= 4 || m2 >= 4 {
        return 2.0;
    }
    let w2 = 3 - x2;
    let (h1, s1) = if is_wc(m1, m2) {
        WC_STACK[x1][m1]
    } else {
        INTERNAL_MISMATCH[x1][m1][m2]
    };
    let (h2, s2) = if is_wc(m1, m2) {
        WC_STACK[m1][x2]
    } else {
        // 180-degree rotation of 5'-m1 x2-3' / 3'-m2 w2-5' -> 5'-w2 m2-3' / 3'-x2 m1-5'
        INTERNAL_MISMATCH[w2][m2][m1]
    };
    dh_ds_to_dg(h1 + h2, s1 + s2, temp_k) + 2.0 * dg_salt_step
}

#[inline]
fn exterior_end_bonus(
    pair_5p: usize,
    dangle_5p: Option<usize>,
    dangle_3p: Option<usize>,
    temp_k: f64,
) -> f64 {
    // At the exterior opening of a helix:
    // Top strand has `pair_5p` with optional 5' flanking base `dangle_5p`.
    // Bottom strand has `comp(pair_5p)` with optional 3' flanking base `dangle_3p`.
    let pair_3p = 3 - pair_5p;
    let mut best = 0.0_f64;
    if let Some(d5) = dangle_5p {
        if d5 < 4 {
            let (h, s) = DANGLE5[pair_5p][d5];
            best = best.min(dh_ds_to_dg(h, s, temp_k));
        }
    }
    if let Some(d3) = dangle_3p {
        if d3 < 4 {
            let (h, s) = DANGLE3[pair_3p][d3];
            best = best.min(dh_ds_to_dg(h, s, temp_k));
        }
    }
    if let (Some(d5), Some(d3)) = (dangle_5p, dangle_3p) {
        if d5 < 4 && d3 < 4 && !is_wc(d5, d3) {
            // Rotate 180 deg: 5'-pair_3p d3-3' / 3'-pair_5p d5-5'
            let (h, s) = TERMINAL_MISMATCH[pair_3p][d3][d5];
            best = best.min(dh_ds_to_dg(h, s, temp_k));
        }
    }
    best
}

/// Calculate minimum free energy ΔG (kcal/mol) of DNA hairpin secondary structure
/// using SantaLucia & Hicks (2004) thermodynamics with exact dynamic programming.
///
/// Returns `Ok(Some(dg))` when a thermodynamically favorable hairpin (`dg < 0.0`)
/// is predicted, or `Ok(None)` when no stable hairpin forms.
pub fn calc_hairpin_dg(
    seq: &str,
    temp_c: f64,
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
) -> Result<Option<f64>, String> {
    let (cleaned, bases) = encode_dna(seq)?;
    if !temp_c.is_finite() {
        return Err("Temperature must be finite.".to_string());
    }
    let na_m = effective_na_molar(mv_conc, dv_conc, dntp_conc)?;
    let n = bases.len();
    if n < MIN_HAIRPIN_LOOP + 2 {
        return Ok(None);
    }

    let temp_k = temp_c + ZERO_C_K;
    // Salt free energy increment per duplex nearest-neighbor step (kcal/mol).
    let dg_salt_step = -temp_k * (0.368 * na_m.ln()) / 1000.0;
    let cleaned_bytes = cleaned.as_bytes();
    let at_end_pen = dh_ds_to_dg(2.2, 6.9, temp_k) * 0.5; // SantaLucia 2004 AT terminal fraying

    // V[i * n + j]: minimum ΔG of a hairpin/stem-loop closed by WC pair (i, j).
    let mut v = vec![INF; n * n];

    for i in (0..n).rev() {
        let bi = bases[i];
        if bi >= 4 {
            continue;
        }
        for j in (i + MIN_HAIRPIN_LOOP + 1)..n {
            let bj = bases[j];
            if !is_wc(bi, bj) {
                continue;
            }
            let loop_len = j - i - 1;

            // 1. Hairpin loop closed directly by (i, j).
            let mut best = hairpin_init_dg(loop_len, temp_k);
            if loop_len == 3 {
                if is_at_base(bi) {
                    best += 0.5 * (temp_k / (ZERO_C_K + 37.0));
                }
            } else {
                best += terminal_mismatch_dg(bi, bases[i + 1], bases[j - 1], temp_k);
            }
            best += dna_special_loop_bonus(cleaned_bytes, i, j, temp_k);

            // 2. Canonical Watson-Crick stack: (i, j) stacked on (i+1, j-1).
            if j - i >= MIN_HAIRPIN_LOOP + 3 {
                let inner = v[(i + 1) * n + (j - 1)];
                if inner < INF * 0.5 {
                    let (h, s) = WC_STACK[bi][bases[i + 1]];
                    let stack_dg = dh_ds_to_dg(h, s, temp_k) + dg_salt_step;
                    best = best.min(stack_dg + inner);
                }
            }

            // 3. Bulges and internal loops closed by (i, j) with inner pair (p, q).
            let max_p = (i + MAX_LOOP + 1).min(j.saturating_sub(MIN_HAIRPIN_LOOP + 1));
            for p in (i + 1)..=max_p {
                let bp = bases[p];
                if bp >= 4 {
                    continue;
                }
                let n1 = p - i - 1;
                let rem = MAX_LOOP - n1;
                let min_q = (p + MIN_HAIRPIN_LOOP + 1).max(j.saturating_sub(rem + 1));
                for q in min_q..j {
                    let n2 = j - q - 1;
                    if n1 == 0 && n2 == 0 {
                        continue;
                    }
                    let inner = v[p * n + q];
                    if inner >= INF * 0.5 {
                        continue;
                    }
                    let loop_dg = if n1 == 0 || n2 == 0 {
                        let b_len = n1 + n2;
                        if b_len == 1 {
                            let (h, s) = WC_STACK[bi][bp];
                            bulge_init_dg(1, temp_k)
                                + dh_ds_to_dg(h, s, temp_k)
                                + dg_salt_step
                        } else {
                            let mut e = bulge_init_dg(b_len, temp_k);
                            if is_at_base(bi) {
                                e += at_end_pen;
                            }
                            if is_at_base(bp) {
                                e += at_end_pen;
                            }
                            e
                        }
                    } else if n1 == 1 && n2 == 1 {
                        internal_1x1_dg(bi, bases[i + 1], bases[j - 1], bp, temp_k, dg_salt_step)
                    } else {
                        let mut e = internal_init_dg(n1 + n2, n1, n2, temp_k);
                        e += terminal_mismatch_dg(bi, bases[i + 1], bases[j - 1], temp_k);
                        // Inner closing pair rotated 180 deg: (bases[q], bases[p]) facing (bases[q+1], bases[p-1])
                        e += terminal_mismatch_dg(bases[q], bases[q + 1], bases[p - 1], temp_k);
                        e
                    };
                    best = best.min(loop_dg + inner);
                }
            }

            v[i * n + j] = best;
        }
    }

    let mut best_hairpin = INF;
    for i in 0..n {
        for j in (i + MIN_HAIRPIN_LOOP + 1)..n {
            let val = v[i * n + j];
            if val >= INF * 0.5 {
                continue;
            }
            // Add exterior dangling end stabilization and terminal AT penalty on outer closing pair.
            let d5 = if i > 0 { Some(bases[i - 1]) } else { None };
            let d3 = if j + 1 < n { Some(bases[j + 1]) } else { None };
            let ext = exterior_end_bonus(bases[i], d5, d3, temp_k);
            let at_pen = if is_at_base(bases[i]) { at_end_pen } else { 0.0 };
            let total = val + ext + at_pen;
            if total < best_hairpin {
                best_hairpin = total;
            }
        }
    }

    if best_hairpin < 0.0 {
        Ok(Some(best_hairpin))
    } else {
        Ok(None)
    }
}

/// Bimolecular DNA duplex alignment DP for homodimer and heterodimer ΔG (kcal/mol)
/// using SantaLucia (1998/2004), Allawi & SantaLucia (1997-1998), and Bommarito (2000).
fn calc_duplex_dg(
    seq1: &str,
    seq2: &str,
    temp_c: f64,
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
    is_homodimer: bool,
) -> Result<Option<f64>, String> {
    let (_, b1) = encode_dna(seq1)?;
    let (_, b2_fwd) = encode_dna(seq2)?;
    if !temp_c.is_finite() {
        return Err("Temperature must be finite.".to_string());
    }
    let na_m = effective_na_molar(mv_conc, dv_conc, dntp_conc)?;

    let n = b1.len();
    let m = b2_fwd.len();
    // Reverse seq2 so antiparallel alignment aligns b1[i] (5'->3') with b2_rev[j] (3'->5').
    let b2_rev: Vec<usize> = b2_fwd.iter().copied().rev().collect();

    let temp_k = temp_c + ZERO_C_K;
    let dg_salt_step = -temp_k * (0.368 * na_m.ln()) / 1000.0;

    // SantaLucia & Hicks (2004) duplex initiation + terminal AT penalty.
    let init_dg = dh_ds_to_dg(0.2, -5.7, temp_k);
    let at_term_dg = dh_ds_to_dg(2.2, 6.9, temp_k);

    // D[i * m + j]: minimum ΔG of a duplex starting at some (i0, j0) <= (i, j)
    // and ending with Watson-Crick pair (b1[i], b2_rev[j]).
    let mut dp = vec![INF; n * m];
    let mut start_coord = vec![(0usize, 0usize); n * m];

    for i in 0..n {
        let bi = b1[i];
        if bi >= 4 {
            continue;
        }
        for j in 0..m {
            let bj = b2_rev[j];
            if !is_wc(bi, bj) {
                continue;
            }

            // 1. Start a new duplex at (i, j).
            let left_d5 = if i > 0 { Some(b1[i - 1]) } else { None };
            let left_d3 = if j > 0 { Some(b2_rev[j - 1]) } else { None };
            let left_ext = exterior_end_bonus(bi, left_d5, left_d3, temp_k);
            let mut best = init_dg + if is_at_base(bi) { at_term_dg } else { 0.0 } + left_ext;
            let mut best_start = (i, j);

            // 2. Extend by Watson-Crick stack from (i-1, j-1).
            if i > 0 && j > 0 {
                let prev = dp[(i - 1) * m + (j - 1)];
                if prev < INF * 0.5 {
                    let (h, s) = WC_STACK[b1[i - 1]][bi];
                    let cand = prev + dh_ds_to_dg(h, s, temp_k) + dg_salt_step;
                    if cand < best {
                        best = cand;
                        best_start = start_coord[(i - 1) * m + (j - 1)];
                    }
                }
            }

            // 3. Extend by bulge or internal loop from (p, q) with p < i, q < j.
            let min_p = i.saturating_sub(MAX_LOOP + 1);
            for p in min_p..i {
                let bp = b1[p];
                if bp >= 4 {
                    continue;
                }
                let n1 = i - p - 1;
                let rem = MAX_LOOP - n1;
                let min_q = j.saturating_sub(rem + 1);
                for q in min_q..j {
                    let n2 = j - q - 1;
                    if n1 == 0 && n2 == 0 {
                        continue;
                    }
                    let prev = dp[p * m + q];
                    if prev >= INF * 0.5 {
                        continue;
                    }
                    let loop_dg = if n1 == 0 || n2 == 0 {
                        let b_len = n1 + n2;
                        if b_len == 1 {
                            let (h, s) = WC_STACK[bp][bi];
                            bulge_init_dg(1, temp_k)
                                + dh_ds_to_dg(h, s, temp_k)
                                + dg_salt_step
                        } else {
                            let mut e = bulge_init_dg(b_len, temp_k);
                            if is_at_base(bp) {
                                e += at_term_dg * 0.5;
                            }
                            if is_at_base(bi) {
                                e += at_term_dg * 0.5;
                            }
                            e
                        }
                    } else if n1 == 1 && n2 == 1 {
                        internal_1x1_dg(bp, b1[p + 1], b2_rev[q + 1], bi, temp_k, dg_salt_step)
                    } else {
                        let mut e = internal_init_dg(n1 + n2, n1, n2, temp_k);
                        e += terminal_mismatch_dg(bp, b1[p + 1], b2_rev[q + 1], temp_k);
                        e += terminal_mismatch_dg(bj, b2_rev[j - 1], b1[i - 1], temp_k);
                        e
                    };
                    let cand = prev + loop_dg;
                    if cand < best {
                        best = cand;
                        best_start = start_coord[p * m + q];
                    }
                }
            }

            dp[i * m + j] = best;
            start_coord[i * m + j] = best_start;
        }
    }

    let sym_dg = dh_ds_to_dg(0.0, SYM_DS, temp_k);
    let mut best_duplex = INF;
    for i in 0..n {
        for j in 0..m {
            let val = dp[i * m + j];
            if val >= INF * 0.5 {
                continue;
            }
            let (i0, j0) = start_coord[i * m + j];
            // Require at least 2 base pairs for a physical dimer helix.
            if i == i0 && j == j0 {
                continue;
            }
            // Right end closing at (i, j): rotate 180 deg so (bj, bi) is the 5'-top closing pair.
            let bj = b2_rev[j];
            let right_d5 = if j + 1 < m { Some(b2_rev[j + 1]) } else { None };
            let right_d3 = if i + 1 < n { Some(b1[i + 1]) } else { None };
            let right_ext = exterior_end_bonus(bj, right_d5, right_d3, temp_k);
            let mut total = val + if is_at_base(b1[i]) { at_term_dg } else { 0.0 } + right_ext;
            // Self-complementary homodimer symmetry penalty when aligned intervals are palindromic.
            if is_homodimer && i0 == (m - 1 - j) && i == (m - 1 - j0) {
                total += sym_dg;
            }
            if total < best_duplex {
                best_duplex = total;
            }
        }
    }

    if best_duplex < 0.0 {
        Ok(Some(best_duplex))
    } else {
        Ok(None)
    }
}

/// Calculate homodimer (self-dimer) ΔG in kcal/mol.
pub fn calc_homodimer_dg(
    seq: &str,
    temp_c: f64,
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
) -> Result<Option<f64>, String> {
    calc_duplex_dg(seq, seq, temp_c, mv_conc, dv_conc, dntp_conc, true)
}

/// Calculate heterodimer (cross-dimer) ΔG in kcal/mol between two primers.
pub fn calc_heterodimer_dg(
    seq1: &str,
    seq2: &str,
    temp_c: f64,
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
) -> Result<Option<f64>, String> {
    calc_duplex_dg(seq1, seq2, temp_c, mv_conc, dv_conc, dntp_conc, false)
}

/// GC percentage (0.0..=100.0) of a cleaned DNA sequence.
pub fn gc_percent(seq: &str) -> f64 {
    let mut gc = 0usize;
    let mut total = 0usize;
    for b in seq.bytes() {
        match b.to_ascii_uppercase() {
            b'G' | b'C' => {
                gc += 1;
                total += 1;
            }
            b'A' | b'T' | b'N' => {
                total += 1;
            }
            _ => {}
        }
    }
    if total == 0 {
        0.0
    } else {
        (gc as f64) * 100.0 / (total as f64)
    }
}

#[inline]
fn round_to(val: f64, decimals: i32) -> f64 {
    let factor = 10.0_f64.powi(decimals);
    (val * factor).round() / factor
}

#[derive(Debug, Clone, PartialEq)]
pub struct PrimerMetrics {
    pub name: String,
    pub sequence: String,
    pub length: usize,
    pub tm: f64,
    pub gc: f64,
    pub hairpin_dg: Option<f64>,
    pub self_dimer_dg: Option<f64>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct PairMetrics {
    pub tm_difference: f64,
    pub cross_dimer_dg: Option<f64>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct PrimerAnalysis {
    pub primers: Vec<PrimerMetrics>,
    pub pair: Option<PairMetrics>,
    pub source: String,
}

/// Analyze 1..=4 primers and return the exact BioEZ `primers_result` schema.
pub fn analyze_primers(
    primers: &[(String, String)],
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
    dna_conc: f64,
    temp_c: f64,
) -> Result<PrimerAnalysis, String> {
    if primers.is_empty() || primers.len() > MAX_PRIMERS {
        return Err(format!(
            "Primer analysis accepts between 1 and {} primers.",
            MAX_PRIMERS
        ));
    }

    let mut rows = Vec::with_capacity(primers.len());
    for (idx, (raw_name, raw_seq)) in primers.iter().enumerate() {
        let name = if raw_name.trim().is_empty() {
            format!("Primer {}", idx + 1)
        } else {
            raw_name.clone()
        };
        let (sequence, _) = encode_dna(raw_seq)?;
        if sequence.len() < MIN_PRIMER_LEN || sequence.len() > MAX_PRIMER_LEN {
            return Err(format!(
                "Primer \"{}\" must be {}-{} nucleotides long.",
                name, MIN_PRIMER_LEN, MAX_PRIMER_LEN
            ));
        }
        let tm = round_to(calc_tm(&sequence, mv_conc, dv_conc, dntp_conc, dna_conc)?, 1);
        let gc = round_to(gc_percent(&sequence), 1);
        let hairpin_dg = calc_hairpin_dg(&sequence, temp_c, mv_conc, dv_conc, dntp_conc)?
            .map(|v| round_to(v, 2));
        let self_dimer_dg = calc_homodimer_dg(&sequence, temp_c, mv_conc, dv_conc, dntp_conc)?
            .map(|v| round_to(v, 2));

        rows.push(PrimerMetrics {
            name,
            sequence: sequence.clone(),
            length: sequence.len(),
            tm,
            gc,
            hairpin_dg,
            self_dimer_dg,
        });
    }

    let pair = if rows.len() == 2 {
        let cross_dimer_dg = calc_heterodimer_dg(
            &rows[0].sequence,
            &rows[1].sequence,
            temp_c,
            mv_conc,
            dv_conc,
            dntp_conc,
        )?
        .map(|v| round_to(v, 2));
        let tm_difference = round_to((rows[0].tm - rows[1].tm).abs(), 1);
        Some(PairMetrics {
            tm_difference,
            cross_dimer_dg,
        })
    } else {
        None
    };

    Ok(PrimerAnalysis {
        primers: rows,
        pair,
        source: PRIMERS_SOURCE.to_string(),
    })
}

/// Analyze a forward + reverse primer pair returning BioEZ's `primers_result` schema.
pub fn analyze_primer_pair(
    forward: &str,
    reverse: &str,
    mv_conc: f64,
    dv_conc: f64,
    dntp_conc: f64,
    dna_conc: f64,
    temp_c: f64,
) -> Result<PrimerAnalysis, String> {
    let input = vec![
        ("Forward".to_string(), forward.to_string()),
        ("Reverse".to_string(), reverse.to_string()),
    ];
    analyze_primers(&input, mv_conc, dv_conc, dntp_conc, dna_conc, temp_c)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_santalucia_canonical_primer_tm() {
        // BioEZ reference HBB primer pair (50 mM Na+, 1.5 mM Mg2+, 0.6 mM dNTP, 50 nM primer).
        let tm_f = calc_tm(
            "ATGGTGCATCTGACTCCTGA",
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
            DEFAULT_DNA_CONC,
        )
        .unwrap();
        let tm_r = calc_tm(
            "TTAGTGATACTTGTGGGCCA",
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
            DEFAULT_DNA_CONC,
        )
        .unwrap();
        assert!((tm_f - 58.42).abs() < 0.1, "tm_f={tm_f}");
        assert!((tm_r - 56.14).abs() < 0.1, "tm_r={tm_r}");
        assert!(((tm_f - tm_r).abs() - 2.28).abs() < 0.1);
    }

    #[test]
    fn test_self_complementary_symmetry_tm() {
        let tm = calc_tm(
            "GAATTCGAATTCGAATTC",
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
            DEFAULT_DNA_CONC,
        )
        .unwrap();
        assert!((tm - 47.79).abs() < 0.1, "self-comp tm={tm}");
    }

    #[test]
    fn test_salt_and_concentration_monotonicity() {
        let seq = "ATGGTGCATCTGACTCCTGA";
        let tm_low_salt = calc_tm(seq, 50.0, 0.0, 0.0, 50.0).unwrap();
        let tm_std = calc_tm(seq, 50.0, 1.5, 0.6, 50.0).unwrap();
        let tm_high_salt = calc_tm(seq, 100.0, 1.5, 0.6, 50.0).unwrap();
        let tm_high_dna = calc_tm(seq, 50.0, 1.5, 0.6, 250.0).unwrap();
        assert!(tm_low_salt < tm_std && tm_std < tm_high_salt);
        assert!(tm_std < tm_high_dna);
    }

    #[test]
    fn test_strong_gc_hairpin_negative_dg() {
        let dg = calc_hairpin_dg(
            "GCGCGCGCAAAAGCGCGCGC",
            DEFAULT_TEMP_C,
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
        )
        .unwrap();
        let val = dg.expect("strong GC hairpin must form");
        assert!(val < -6.0, "expected strong negative hairpin dG, got {val}");
    }

    #[test]
    fn test_weak_or_homopolymer_no_hairpin() {
        let dg = calc_hairpin_dg(
            "CCCCCCCCCCCC",
            DEFAULT_TEMP_C,
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
        )
        .unwrap();
        assert!(dg.is_none());
    }

    #[test]
    fn test_palindromic_homodimer_and_heterodimer() {
        let hm = calc_homodimer_dg(
            "GCGCGCGCAAAAGCGCGCGC",
            DEFAULT_TEMP_C,
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
        )
        .unwrap()
        .expect("palindromic homodimer must form");
        assert!(hm < -15.0, "expected strong homodimer dG, got {hm}");

        let ht = calc_heterodimer_dg(
            "ATGGTGCATCTGACTCCTGA",
            "TCAGGAGTCAGATGCACCAT",
            DEFAULT_TEMP_C,
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
        )
        .unwrap()
        .expect("exact reverse complement heterodimer must form");
        assert!(ht < -20.0, "expected strong reverse-complement heterodimer, got {ht}");
    }

    #[test]
    fn test_analyze_primer_pair_schema() {
        let res = analyze_primer_pair(
            "ATGGTGCATCTGACTCCTGA",
            "TTAGTGATACTTGTGGGCCA",
            DEFAULT_MV_CONC,
            DEFAULT_DV_CONC,
            DEFAULT_DNTP_CONC,
            DEFAULT_DNA_CONC,
            DEFAULT_TEMP_C,
        )
        .unwrap();
        assert_eq!(res.primers.len(), 2);
        assert_eq!(res.primers[0].tm, 58.4);
        assert_eq!(res.primers[1].tm, 56.1);
        assert_eq!(res.primers[0].gc, 50.0);
        assert_eq!(res.primers[1].gc, 45.0);
        let pair = res.pair.unwrap();
        assert_eq!(pair.tm_difference, 2.3);
    }
}
