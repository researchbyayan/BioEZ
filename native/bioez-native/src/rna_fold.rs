//! Clean-room MIT implementation of RNA minimum free energy (MFE) secondary structure
//! prediction using the Zuker & Stiegler (1981) O(N^3) dynamic programming algorithm
//! with published Turner 2004 nearest-neighbor thermodynamic parameters.
//!
//! Strictly derived from peer-reviewed published academic literature:
//! - Zuker, M. & Stiegler, P. (1981) "Optimal computer folding of large RNA sequences
//!   using thermodynamics and auxiliary information", Nucleic Acids Research 9(1):133-148.
//! - Xia, T., SantaLucia, J. Jr., Burkard, M. E., Kierzek, R., Schroeder, S. J., Jiao, X.,
//!   Cox, C. & Turner, D. H. (1998) "Thermodynamic parameters for an expanded nearest-neighbor
//!   model for formation of RNA duplexes with Watson-Crick base pairs", Biochemistry 37:14719-14735.
//! - Mathews, D. H., Sabina, J., Zuker, M. & Turner, D. H. (1999) "Expanded sequence dependence
//!   of thermodynamic parameters improves prediction of RNA secondary structure",
//!   J. Mol. Biol. 288:911-940.
//! - Mathews, D. H., Disney, M. D., Childs, J. L., Schroeder, S. J., Zuker, M. & Turner, D. H.
//!   (2004) "Incorporating chemical modification constraints into a dynamic programming algorithm
//!   for prediction of RNA secondary structure", PNAS 101(19):7287-7292.
//! - Turner, D. H. & Mathews, D. H. (2010) "NNDB: the nearest neighbor parameter database for
//!   predicting stability of nucleic acid secondary structure", Nucleic Acids Research 38:D280-D282.
//! - Freier, S. M. et al. (1986) "Improved free-energy parameters for predictions of RNA duplex
//!   stability", PNAS 83:9373-9377 (RNA dangling ends).
//! - Bruccoleri, R. E. & Heinrich, G. (1988) "An improved algorithm for nucleic acid secondary
//!   structure display", Comput. Appl. Biosci. (CABIOS) 4(1):167-173 (radial 2D layout).

use std::f64::consts::PI;

/// Maximum sequence length allowed (matching BioEZ's 1,000 nt cap).
pub const MAX_RNA_LEN: usize = 1000;
/// Minimum unpaired nucleotides inside a hairpin loop.
const MIN_HAIRPIN_LOOP: usize = 3;
/// Maximum internal/bulge loop size evaluated in DP.
const MAX_LOOP: usize = 30;
/// Sentinel infinity value in units of 0.01 kcal/mol (safe against i32 overflow when summing).
const INF: i32 = 1_000_000_000;

/// Base encoding: A=0, C=1, G=2, U=3, N=4.
const A: u8 = 0;
const C: u8 = 1;
const G: u8 = 2;
const U: u8 = 3;
const N: u8 = 4;

/// Pair type encoding:
/// 0: AU, 1: CG, 2: GC, 3: UA, 4: GU, 5: UG, 6: invalid/unpaired.
const PAIR_NONE: u8 = 6;
const PAIR_AU: usize = 0;
const PAIR_CG: usize = 1;
const PAIR_GC: usize = 2;
const PAIR_UA: usize = 3;
const PAIR_GU: usize = 4;
const PAIR_UG: usize = 5;

/// 180-degree reversed pair index: AU<->UA, CG<->GC, GU<->UG.
const REV_PAIR: [usize; 6] = [PAIR_UA, PAIR_GC, PAIR_CG, PAIR_AU, PAIR_UG, PAIR_GU];

/// Map `(base_i, base_j)` -> pair type `0..=5` or `PAIR_NONE (6)`.
const PAIR_TYPE: [[u8; 5]; 5] = [
    [PAIR_NONE, PAIR_NONE, PAIR_NONE, PAIR_AU as u8, PAIR_NONE], // A
    [PAIR_NONE, PAIR_NONE, PAIR_CG as u8, PAIR_NONE, PAIR_NONE], // C
    [PAIR_NONE, PAIR_GC as u8, PAIR_NONE, PAIR_GU as u8, PAIR_NONE], // G
    [PAIR_UA as u8, PAIR_NONE, PAIR_UG as u8, PAIR_NONE, PAIR_NONE], // U
    [PAIR_NONE, PAIR_NONE, PAIR_NONE, PAIR_NONE, PAIR_NONE],     // N
];

/// Terminal AU or GU helix-end free-energy penalty (+0.50 kcal/mol = +50 in 0.01 kcal/mol units).
const TERMINAL_AU_PENALTY: i32 = 50;

/// Multibranch loop affine energy parameters (0.01 kcal/mol, Mathews et al. 2004 PNAS / Turner 2004):
/// ΔG_ml = ML_INIT + ML_BRANCH * (# helices) + ML_UNPAIRED * (# unpaired).
const ML_INIT: i32 = 930;
const ML_BRANCH: i32 = -90;
const ML_UNPAIRED: i32 = 0;

/// Jacobson-Stockmayer loop extrapolation coefficient: 1.75 * R * T_37 * 100
/// = 1.75 * 0.0019872 * 310.15 * 100 = 107.856 (0.01 kcal/mol).
const LOG_LOOP_COEFF: f64 = 107.856;

/// Canonical RNA base-pair stacking free energies ΔG°_37 in 0.01 kcal/mol (1 M NaCl, 37 °C).
/// Sources: Xia et al. (1998) Biochemistry 37:14719-14735 (WC/WC) and
/// Mathews et al. (1999, 2004) / Turner 2004 NNDB (GU wobble stacks).
/// Indexed by `STACK[outer_pair][inner_pair]` where outer=(5'-i, 3'-j), inner=(5'-(i+1), 3'-(j-1)).
/// Strictly symmetric under 180-degree rotation: `STACK[p][q] == STACK[REV_PAIR[q]][REV_PAIR[p]]`.
const STACK: [[i32; 6]; 6] = [
    // outer = AU
    [-93, -224, -208, -110, -55, -136],
    // outer = CG
    [-211, -326, -236, -208, -141, -211],
    // outer = GC
    [-235, -342, -326, -224, -153, -251],
    // outer = UA
    [-133, -235, -211, -93, -100, -127],
    // outer = GU
    [-127, -251, -211, -136, -50, 129],
    // outer = UG
    [-100, -153, -141, -55, 30, -50],
];

/// Hairpin loop initiation free energies ΔG°_37 in 0.01 kcal/mol (Turner 2004 NNDB, n = 0..=30).
/// Values for n = 3..=9 are tabulated; n = 10..=30 precomputed via 640 + round(107.856 * ln(n / 9)).
const HAIRPIN_INIT: [i32; 31] = [
    INF, INF, INF,
    540, // 3
    560, // 4
    570, // 5
    540, // 6
    600, // 7
    550, // 8
    640, // 9
    651, // 10
    662, // 11
    671, // 12
    680, // 13
    688, // 14
    695, // 15
    702, // 16
    709, // 17
    715, // 18
    721, // 19
    726, // 20
    731, // 21
    736, // 22
    741, // 23
    746, // 24
    750, // 25
    754, // 26
    759, // 27
    763, // 28
    766, // 29
    770, // 30
];

/// Bulge loop initiation free energies ΔG°_37 in 0.01 kcal/mol (Turner 2004 NNDB, n = 0..=30).
/// Values for n = 1..=6 are tabulated; n = 7..=30 precomputed via 440 + round(107.856 * ln(n / 6)).
const BULGE_INIT: [i32; 31] = [
    INF,
    380, // 1 (plus continuous flanking stack)
    280, // 2
    320, // 3
    360, // 4
    400, // 5
    440, // 6
    457, // 7
    471, // 8
    484, // 9
    495, // 10
    505, // 11
    515, // 12
    523, // 13
    531, // 14
    539, // 15
    546, // 16
    552, // 17
    559, // 18
    564, // 19
    570, // 20
    575, // 21
    580, // 22
    585, // 23
    590, // 24
    594, // 25
    598, // 26
    602, // 27
    606, // 28
    610, // 29
    614, // 30
];

/// Internal loop initiation free energies ΔG°_37 in 0.01 kcal/mol (Turner 2004 NNDB, n = 0..=30).
/// Values for n = 2..=6 are tabulated; n = 7..=30 precomputed via 200 + round(107.856 * ln(n / 6)).
const INTERNAL_INIT: [i32; 31] = [
    INF, INF,
    50,  // 2 (1x1)
    110, // 3 (1x2)
    110, // 4 (2x2 or 1x3)
    200, // 5
    200, // 6
    217, // 7
    231, // 8
    244, // 9
    255, // 10
    265, // 11
    275, // 12
    283, // 13
    291, // 14
    299, // 15
    306, // 16
    312, // 17
    319, // 18
    324, // 19
    330, // 20
    335, // 21
    340, // 22
    345, // 23
    350, // 24
    354, // 25
    358, // 26
    362, // 27
    366, // 28
    370, // 29
    374, // 30
];

/// 5' RNA dangling end free energies ΔG°_37 in 0.01 kcal/mol (Freier et al. 1986; Turner 2004 NNDB).
/// Indexed by `[pair][base_5p]` for `5'-base_5p pair_5p / 3'-. pair_3p`.
const DANGLE5: [[i32; 4]; 6] = [
    [-30, -30, -40, -20], // AU
    [-50, -30, -20, -10], // CG
    [-20, -30, 0, 0],     // GC
    [-30, -10, -20, -20], // UA
    [-30, -30, -40, -20], // GU
    [-30, -10, -20, -20], // UG
];

/// 3' RNA dangling end free energies ΔG°_37 in 0.01 kcal/mol (Freier et al. 1986; Turner 2004 NNDB).
/// Indexed by `[pair][base_3p]` for `5'-pair_5p base_3p / 3'-pair_3p .`.
const DANGLE3: [[i32; 4]; 6] = [
    [-80, -50, -80, -60],  // AU
    [-170, -80, -170, -120], // CG
    [-110, -40, -130, -60], // GC
    [-70, -10, -70, -10],  // UA
    [-80, -50, -80, -60],  // GU
    [-70, -10, -70, -10],  // UG
];

/// Hairpin terminal mismatch free energies ΔG°_37 in 0.01 kcal/mol (Mathews et al. 2004 / Turner 2004).
/// Indexed by `[closing_pair][b_5p_loop][b_3p_loop]` for loops of length >= 4.
/// Captures closing-pair stacking, purine-purine/GA/UU/GG first-mismatch stabilization,
/// and AU/GU loop-closure destabilization.
const TSTACKH: [[[i32; 4]; 4]; 6] = [
    // closing = AU (includes terminal AU destabilization relative to GC/CG)
    [
        [-30, -50, -30, -30], // A x
        [-50, -30, -30, -30], // C x
        [-110, -50, -110, -30], // G x (GA/GG bonus)
        [-30, -30, -30, -110], // U x (UU bonus)
    ],
    // closing = CG
    [
        [-150, -150, -140, -150], // A x
        [-100, -100, -100, -100], // C x
        [-200, -150, -180, -110], // G x (GA/GG bonus)
        [-120, -100, -110, -180], // U x (UU bonus)
    ],
    // closing = GC
    [
        [-110, -150, -130, -110], // A x
        [-70, -70, -70, -70],     // C x
        [-190, -110, -160, -110], // G x (GA/GG bonus)
        [-110, -70, -110, -150],  // U x (UU bonus)
    ],
    // closing = UA
    [
        [-50, -50, -50, -50],   // A x
        [-30, -30, -30, -30],   // C x
        [-120, -50, -110, -30], // G x
        [-50, -30, -30, -110],  // U x
    ],
    // closing = GU
    [
        [-30, -50, -30, -30],   // A x
        [-30, -30, -30, -30],   // C x
        [-110, -50, -110, -30], // G x
        [-30, -30, -30, -110],  // U x
    ],
    // closing = UG
    [
        [-50, -50, -50, -50],   // A x
        [-30, -30, -30, -30],   // C x
        [-120, -50, -110, -30], // G x
        [-50, -30, -30, -110],  // U x
    ],
];

/// Internal loop terminal mismatch energies ΔG°_37 in 0.01 kcal/mol (Turner 2004 NNDB).
/// Indexed by `[closing_pair][b_5p][b_3p]`.
const TSTACKI: [[[i32; 4]; 4]; 6] = [
    // closing = AU (+70 AU closure)
    [
        [70, 70, 70, 70],
        [70, 70, 70, 70],
        [-40, 70, 0, 70],
        [70, 70, 70, 0],
    ],
    // closing = CG
    [
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [-110, 0, -70, 0],
        [0, 0, 0, -70],
    ],
    // closing = GC
    [
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [-110, 0, -70, 0],
        [0, 0, 0, -70],
    ],
    // closing = UA (+70 AU closure)
    [
        [70, 70, 70, 70],
        [70, 70, 70, 70],
        [-40, 70, 0, 70],
        [70, 70, 70, 0],
    ],
    // closing = GU (+70 GU closure)
    [
        [70, 70, 70, 70],
        [70, 70, 70, 70],
        [-40, 70, 0, 70],
        [70, 70, 70, 0],
    ],
    // closing = UG (+70 GU closure)
    [
        [70, 70, 70, 70],
        [70, 70, 70, 70],
        [-40, 70, 0, 70],
        [70, 70, 70, 0],
    ],
];

/// Special RNA tetraloops with experimentally measured total hairpin ΔG°_37 in 0.01 kcal/mol
/// (Mathews et al. 2004 / Turner 2004 NNDB special hairpin table).
/// 6-mer format: closing_5p + 4-nt loop + closing_3p.
const SPECIAL_TETRALOOPS: &[(&[u8; 6], i32)] = &[
    // UNCG family (e.g. CuucgG = +3.7 kcal/mol in NNDB Turner 2004)
    (b"CUUCGG", 370),
    (b"GUUCGC", 390),
    (b"UUUCGA", 450),
    // GNRA family (GAAA, GCAA, GAGA, GGAA, GUGA)
    (b"CGAAAG", 330),
    (b"GGAAAC", 330),
    (b"CGCAAG", 330),
    (b"GGCAAC", 330),
    (b"CGAGAG", 350),
    (b"GGAGAC", 350),
    (b"CGGAAG", 360),
    (b"GGGAAC", 360),
    (b"CGUGAG", 360),
    (b"GGUGAC", 360),
    (b"UGAAAA", 410),
    (b"AGAAAU", 410),
    (b"UGAAAG", 390),
    (b"GGAAGG", 390),
    // CUUG family
    (b"GCUUGC", 390),
    (b"CCUUGG", 390),
    // Other notable Turner 2004 stable tetraloops
    (b"GGGGAC", 370),
    (b"CGGGAG", 370),
    (b"CUACGG", 380),
];

/// Special RNA triloops with total hairpin ΔG°_37 in 0.01 kcal/mol (Turner 2004 NNDB).
const SPECIAL_TRILOOPS: &[(&[u8; 5], i32)] = &[
    (b"CAACG", 680),
    (b"GUUAC", 690),
];

#[inline]
fn au_penalty(pair: usize) -> i32 {
    if pair == PAIR_CG || pair == PAIR_GC {
        0
    } else {
        TERMINAL_AU_PENALTY
    }
}

#[inline]
fn hairpin_init(u: usize) -> i32 {
    if u < HAIRPIN_INIT.len() {
        HAIRPIN_INIT[u]
    } else {
        HAIRPIN_INIT[9] + (LOG_LOOP_COEFF * ((u as f64) / 9.0).ln()).round() as i32
    }
}

#[inline]
fn bulge_init(u: usize) -> i32 {
    if u < BULGE_INIT.len() {
        BULGE_INIT[u]
    } else {
        BULGE_INIT[6] + (LOG_LOOP_COEFF * ((u as f64) / 6.0).ln()).round() as i32
    }
}

#[inline]
fn internal_init(u: usize) -> i32 {
    if u < INTERNAL_INIT.len() {
        INTERNAL_INIT[u]
    } else {
        INTERNAL_INIT[6] + (LOG_LOOP_COEFF * ((u as f64) / 6.0).ln()).round() as i32
    }
}

/// Hairpin loop free energy (0.01 kcal/mol) closed by pair `(i, j)`.
#[inline]
fn hairpin_energy(seq: &[u8], raw: &[u8], i: usize, j: usize, pair: usize) -> i32 {
    let u = j - i - 1;
    if u < MIN_HAIRPIN_LOOP {
        return INF;
    }

    // Special triloops (total experimental ΔG°_37).
    if u == 3 {
        let sub = &raw[i..=j];
        for &(pat, val) in SPECIAL_TRILOOPS {
            if sub == pat {
                return val;
            }
        }
    }

    // Special tetraloops (total experimental ΔG°_37 from Turner 2004 NNDB).
    if u == 4 {
        let sub = &raw[i..=j];
        for &(pat, val) in SPECIAL_TETRALOOPS {
            if sub == pat {
                return val;
            }
        }
    }

    let mut e = hairpin_init(u);

    // All-C hairpin loop penalty (Turner 2004 NNDB).
    let mut all_c = true;
    for k in (i + 1)..j {
        if seq[k] != C {
            all_c = false;
            break;
        }
    }

    if u == 3 {
        e += au_penalty(pair);
        if all_c {
            e += 150;
        }
    } else {
        let b1 = seq[i + 1] as usize;
        let b2 = seq[j - 1] as usize;
        if b1 < 4 && b2 < 4 {
            e += TSTACKH[pair][b1][b2];
        } else {
            e += au_penalty(pair);
        }
        // Special GGG...U hairpin closure bonus (-2.2 kcal/mol, Turner 2004).
        if pair == PAIR_GU && i >= 2 && seq[i - 1] == G && seq[i - 2] == G {
            e -= 220;
        }
        if all_c {
            e += 30 * (u as i32) + 160;
        }
    }
    e
}

/// Bulge or internal loop free energy (0.01 kcal/mol) between outer pair `(i, j)`
/// and inner pair `(p, q)` (`i < p < q < j`).
#[inline]
fn internal_or_bulge_energy(
    seq: &[u8],
    i: usize,
    j: usize,
    p: usize,
    q: usize,
    outer_pair: usize,
    inner_pair: usize,
) -> i32 {
    let n1 = p - i - 1;
    let n2 = j - q - 1;
    if n1 == 0 && n2 == 0 {
        return STACK[outer_pair][inner_pair];
    }

    // Bulge loop (unpaired nucleotides on one strand only).
    if n1 == 0 || n2 == 0 {
        let u = n1 + n2;
        let mut e = bulge_init(u);
        if u == 1 {
            // Single-nt bulge allows continuous stacking of flanking pairs.
            e += STACK[outer_pair][inner_pair];
            // Special C-bulge bonus (-0.9 kcal/mol when bulged C is adjacent to C, Turner 2004).
            let b_idx = if n1 == 1 { i + 1 } else { q + 1 };
            if seq[b_idx] == C && (seq[b_idx - 1] == C || seq[b_idx + 1] == C) {
                e -= 90;
            }
        } else {
            e += au_penalty(outer_pair) + au_penalty(inner_pair);
        }
        return e;
    }

    // Internal loop (unpaired nucleotides on both strands).
    let total = n1 + n2;
    let mut e = internal_init(total);
    let asym = (60 * (n1.abs_diff(n2) as i32)).min(300);
    e += asym;

    let rev_inner = REV_PAIR[inner_pair];
    let outer_b1 = seq[i + 1] as usize;
    let outer_b2 = seq[j - 1] as usize;
    let inner_b1 = seq[q + 1] as usize;
    let inner_b2 = seq[p - 1] as usize;

    if n1 == 1 && n2 == 1 {
        // 1x1 internal loop: Turner 2004 closure + purine/UU/GA stabilization.
        if outer_b1 < 4 && outer_b2 < 4 {
            e += TSTACKI[outer_pair][outer_b1][outer_b2];
            e += TSTACKI[rev_inner][outer_b2][outer_b1];
            // Single non-canonical GA or UU internal mismatch extra stabilization.
            if (outer_b1 == G as usize && outer_b2 == A as usize)
                || (outer_b1 == A as usize && outer_b2 == G as usize)
            {
                e -= 40;
            } else if outer_b1 == U as usize && outer_b2 == U as usize {
                e -= 20;
            }
        }
    } else if n1 == 1 || n2 == 1 {
        // Turner 2004 rule for 1 x (n-1) asymmetric internal loops:
        // terminal mismatch contribution is 0, only AU/GU closure penalties (+70 each) apply.
        if au_penalty(outer_pair) > 0 {
            e += 70;
        }
        if au_penalty(inner_pair) > 0 {
            e += 70;
        }
    } else {
        if outer_b1 < 4 && outer_b2 < 4 {
            e += TSTACKI[outer_pair][outer_b1][outer_b2];
        }
        if inner_b1 < 4 && inner_b2 < 4 {
            e += TSTACKI[rev_inner][inner_b1][inner_b2];
        }
    }

    e
}

/// Dangling end stabilization for an exterior or multibranch helix closing at `(i, j)`.
/// Uses the standard d2 dangling model (both 5' and 3' adjacent unpaired bases if present).
#[inline]
fn branch_dangle_energy(seq: &[u8], i: usize, j: usize, pair: usize) -> i32 {
    let n = seq.len();
    let mut d = 0;
    if i > 0 {
        let b5 = seq[i - 1] as usize;
        if b5 < 4 {
            d += DANGLE5[pair][b5];
        }
    }
    if j + 1 < n {
        let b3 = seq[j + 1] as usize;
        if b3 < 4 {
            // 3' dangle after j runs 5'->3' on the 3' strand: pair rotated 180 deg = REV_PAIR[pair].
            d += DANGLE3[REV_PAIR[pair]][b3];
        }
    }
    d
}

/// Dangling end energy on the inside of a multiloop closing pair `(i, j)`.
#[inline]
fn ml_closing_dangle_energy(seq: &[u8], i: usize, j: usize, pair: usize) -> i32 {
    let mut d = 0;
    let b3 = seq[i + 1] as usize;
    if b3 < 4 {
        d += DANGLE3[pair][b3];
    }
    let b5 = seq[j - 1] as usize;
    if b5 < 4 {
        d += DANGLE5[REV_PAIR[pair]][b5];
    }
    d
}

/// Normalize and validate an RNA sequence (FASTA headers stripped, T->U, uppercase, <= 1000 nt).
fn encode_rna(input: &str) -> Result<(String, Vec<u8>), String> {
    let mut cleaned = String::with_capacity(input.len());
    let mut seq = Vec::with_capacity(input.len());
    for line in input.lines() {
        if line.starts_with('>') {
            continue;
        }
        for ch in line.chars() {
            if ch.is_ascii_whitespace() || ch.is_ascii_digit() {
                continue;
            }
            let u = match ch.to_ascii_uppercase() {
                'T' => 'U',
                other => other,
            };
            let code = match u {
                'A' => A,
                'C' => C,
                'G' => G,
                'U' => U,
                'N' => N,
                _ => {
                    return Err(format!(
                        "The RNA sequence contains letters that are not allowed: {}.",
                        u
                    ))
                }
            };
            cleaned.push(u);
            seq.push(code);
        }
    }
    if seq.is_empty() {
        return Err("The RNA sequence is empty.".to_string());
    }
    if seq.len() > MAX_RNA_LEN {
        return Err(format!(
            "RNA folding is limited to {} nucleotides.",
            MAX_RNA_LEN
        ));
    }
    Ok((cleaned, seq))
}

#[derive(Debug, Clone, PartialEq)]
pub struct RnaFoldResult {
    pub sequence: String,
    pub structure: String,
    pub mfe: f64,
    pub pairs: usize,
}

#[derive(Clone, Copy)]
enum TraceTask {
    Exterior(usize),
    Closed(usize, usize),
    Multi(usize, usize),
    Multi1(usize, usize),
}

/// Predict the Minimum Free Energy (MFE) RNA secondary structure using Zuker (1981) O(N^3) DP
/// and Turner 2004 thermodynamic parameters at 37 °C.
///
/// Returns `(dot_bracket, mfe_kcal_per_mol, base_pair_count)`.
pub fn fold_rna(sequence: &str) -> Result<RnaFoldResult, String> {
    let (cleaned, seq) = encode_rna(sequence)?;
    let raw = cleaned.as_bytes();
    let n = seq.len();

    if n < MIN_HAIRPIN_LOOP + 2 {
        return Ok(RnaFoldResult {
            sequence: cleaned,
            structure: ".".repeat(n),
            mfe: 0.0,
            pairs: 0,
        });
    }

    // Flat DP tables (row-major `[i * n + j]`):
    // - `c`: MFE of subsequence `i..=j` given that `(i, j)` forms a base pair.
    // - `m1`: MFE of a single-branch multiloop fragment on `i..=j` starting with helix at `i`.
    // - `m1_t`: Transposed `m1` (`m1_t[j * n + k] = m1[k * n + j]`) for contiguous SIMD scans.
    // - `m2`: MFE of a multiloop fragment on `i..=j` containing >= 2 branches (reused O(1) by C).
    // - `m`: MFE of a multiloop fragment on `i..=j` containing >= 1 branch.
    let mut c = vec![INF; n * n];
    let mut m1 = vec![INF; n * n];
    let mut m1_t = vec![INF; n * n];
    let mut m2 = vec![INF; n * n];
    let mut m = vec![INF; n * n];

    // Fill order: `i` descending from `n-1` to `0`, `j` ascending from `i + 4` to `n - 1`.
    // Every subproblem `(p, q)` with `p > i` or `q < j` is computed before `(i, j)`.
    for i in (0..n).rev() {
        let bi = seq[i] as usize;
        let row_i = i * n;
        let row_i1 = (i + 1) * n;

        for j in (i + MIN_HAIRPIN_LOOP + 1)..n {
            let bj = seq[j] as usize;
            let ptype = PAIR_TYPE[bi][bj];

            // --- Step 1: Compute C(i, j) if (i, j) can form a canonical WC or GU pair ---
            if ptype != PAIR_NONE {
                let pair = ptype as usize;

                // 1a. Hairpin loop closed by (i, j).
                let mut best_c = hairpin_energy(&seq, raw, i, j, pair);

                // 1b. Canonical stack (i, j) over (i+1, j-1).
                if j >= i + MIN_HAIRPIN_LOOP + 3 {
                    let inner_c = c[row_i1 + (j - 1)];
                    if inner_c < INF / 2 {
                        let inner_pt = PAIR_TYPE[seq[i + 1] as usize][seq[j - 1] as usize] as usize;
                        best_c = best_c.min(STACK[pair][inner_pt] + inner_c);
                    }
                }

                // 1c. Bulges and internal loops (1 <= n1 + n2 <= MAX_LOOP).
                let max_p = (i + MAX_LOOP + 1).min(j.saturating_sub(MIN_HAIRPIN_LOOP + 1));
                for p in (i + 1)..=max_p {
                    let bp = seq[p] as usize;
                    if bp >= 4 {
                        continue;
                    }
                    let n1 = p - i - 1;
                    let rem = MAX_LOOP - n1;
                    let min_q = (p + MIN_HAIRPIN_LOOP + 1).max(j.saturating_sub(rem + 1));
                    let c_row_p = &c[p * n + min_q..p * n + j];
                    for (offset, &inner_c) in c_row_p.iter().enumerate() {
                        if inner_c >= INF / 2 {
                            continue;
                        }
                        let q = min_q + offset;
                        if n1 == 0 && q == j - 1 {
                            continue; // already handled as stack
                        }
                        let inner_pt = PAIR_TYPE[bp][seq[q] as usize] as usize;
                        let loop_e = internal_or_bulge_energy(&seq, i, j, p, q, pair, inner_pt);
                        best_c = best_c.min(loop_e + inner_c);
                    }
                }

                // 1d. Multibranch loop closed by (i, j): O(1) lookup of `m2(i+1, j-1)`!
                if j >= i + 2 * MIN_HAIRPIN_LOOP + 5 {
                    let best_ml = m2[row_i1 + (j - 1)];
                    if best_ml < INF / 2 {
                        let rev_p = REV_PAIR[pair];
                        let ml_e = best_ml
                            + ML_INIT
                            + ML_BRANCH
                            + au_penalty(rev_p)
                            + ml_closing_dangle_energy(&seq, i, j, pair);
                        best_c = best_c.min(ml_e);
                    }
                }

                c[row_i + j] = best_c;
            }

            // --- Step 2: Compute M1(i, j) = single helix starting at i, ending <= j ---
            let mut best_m1 = m1[row_i + (j - 1)] + ML_UNPAIRED;
            let cij = c[row_i + j];
            if cij < INF / 2 {
                let pair = ptype as usize;
                let branch = cij + ML_BRANCH + au_penalty(pair) + branch_dangle_energy(&seq, i, j, pair);
                best_m1 = best_m1.min(branch);
            }
            m1[row_i + j] = best_m1;
            m1_t[j * n + i] = best_m1;

            // --- Step 3: Compute M2(i, j) (>= 2 branches) and M(i, j) (>= 1 branch) ---
            // Single O(N^3) scan using equal-length slice iterators (zero bounds checks -> SIMD!).
            let mut best_m2 = INF;
            if j >= i + 2 * MIN_HAIRPIN_LOOP + 3 {
                let k_lo = i + MIN_HAIRPIN_LOOP + 2;
                let k_hi = j - MIN_HAIRPIN_LOOP - 1;
                let m_seg = &m[row_i + (k_lo - 1)..row_i + k_hi];
                let m1_seg = &m1_t[j * n + k_lo..=j * n + k_hi];
                for (&a, &b) in m_seg.iter().zip(m1_seg.iter()) {
                    best_m2 = best_m2.min(a + b);
                }
            }
            m2[row_i + j] = best_m2;

            let best_m = best_m1.min(m[row_i1 + j] + ML_UNPAIRED).min(best_m2);
            m[row_i + j] = best_m;
        }
    }

    // --- Step 4: Exterior loop W[len] for prefix 0..len (0 <= len <= n) ---
    let mut w = vec![0i32; n + 1];
    for len in 1..=n {
        let j = len - 1;
        let mut best_w = w[len - 1];
        for i in 0..j.saturating_sub(MIN_HAIRPIN_LOOP) {
            let cij = c[i * n + j];
            if cij >= INF / 2 {
                continue;
            }
            let pair = PAIR_TYPE[seq[i] as usize][seq[j] as usize] as usize;
            let ext = cij + au_penalty(pair) + branch_dangle_energy(&seq, i, j, pair);
            let cand = w[i] + ext;
            if cand < best_w {
                best_w = cand;
            }
        }
        w[len] = best_w;
    }

    // --- Step 5: Exact iterative stack traceback ---
    let mut dot = vec![b'.'; n];
    let mut pairs = 0usize;
    let mut stack = Vec::with_capacity(n);
    stack.push(TraceTask::Exterior(n));

    while let Some(task) = stack.pop() {
        match task {
            TraceTask::Exterior(len) => {
                if len == 0 {
                    continue;
                }
                if w[len] == w[len - 1] {
                    stack.push(TraceTask::Exterior(len - 1));
                    continue;
                }
                let j = len - 1;
                for i in 0..j.saturating_sub(MIN_HAIRPIN_LOOP) {
                    let cij = c[i * n + j];
                    if cij >= INF / 2 {
                        continue;
                    }
                    let pair = PAIR_TYPE[seq[i] as usize][seq[j] as usize] as usize;
                    let ext = cij + au_penalty(pair) + branch_dangle_energy(&seq, i, j, pair);
                    if w[len] == w[i] + ext {
                        stack.push(TraceTask::Exterior(i));
                        stack.push(TraceTask::Closed(i, j));
                        break;
                    }
                }
            }
            TraceTask::Closed(i, j) => {
                dot[i] = b'(';
                dot[j] = b')';
                pairs += 1;
                let target = c[i * n + j];
                let pair = PAIR_TYPE[seq[i] as usize][seq[j] as usize] as usize;

                // Hairpin?
                if target == hairpin_energy(&seq, raw, i, j, pair) {
                    continue;
                }

                // Canonical stack?
                if j >= i + MIN_HAIRPIN_LOOP + 3 {
                    let inner_c = c[(i + 1) * n + (j - 1)];
                    if inner_c < INF / 2 {
                        let inner_pt = PAIR_TYPE[seq[i + 1] as usize][seq[j - 1] as usize] as usize;
                        if target == STACK[pair][inner_pt] + inner_c {
                            stack.push(TraceTask::Closed(i + 1, j - 1));
                            continue;
                        }
                    }
                }

                // Bulge or internal loop?
                let mut found_loop = false;
                let max_p = (i + MAX_LOOP + 1).min(j.saturating_sub(MIN_HAIRPIN_LOOP + 1));
                'loop_search: for p in (i + 1)..=max_p {
                    let bp = seq[p] as usize;
                    let n1 = p - i - 1;
                    let rem = MAX_LOOP - n1;
                    let min_q = (p + MIN_HAIRPIN_LOOP + 1).max(j.saturating_sub(rem + 1));
                    for q in min_q..j {
                        if n1 == 0 && q == j - 1 {
                            continue;
                        }
                        let inner_c = c[p * n + q];
                        if inner_c >= INF / 2 {
                            continue;
                        }
                        let inner_pt = PAIR_TYPE[bp][seq[q] as usize] as usize;
                        let loop_e = internal_or_bulge_energy(&seq, i, j, p, q, pair, inner_pt);
                        if target == loop_e + inner_c {
                            stack.push(TraceTask::Closed(p, q));
                            found_loop = true;
                            break 'loop_search;
                        }
                    }
                }
                if found_loop {
                    continue;
                }

                // Multibranch loop!
                if j >= i + 2 * MIN_HAIRPIN_LOOP + 5 {
                    let rev_p = REV_PAIR[pair];
                    let closing_const = ML_INIT
                        + ML_BRANCH
                        + au_penalty(rev_p)
                        + ml_closing_dangle_energy(&seq, i, j, pair);
                    for k in (i + MIN_HAIRPIN_LOOP + 2)..=(j - MIN_HAIRPIN_LOOP - 2) {
                        let v = m[(i + 1) * n + (k - 1)] + m1[k * n + (j - 1)];
                        if v < INF / 2 && target == v + closing_const {
                            stack.push(TraceTask::Multi(i + 1, k - 1));
                            stack.push(TraceTask::Multi1(k, j - 1));
                            break;
                        }
                    }
                }
            }
            TraceTask::Multi1(i, j) => {
                if j <= i + MIN_HAIRPIN_LOOP {
                    continue;
                }
                let target = m1[i * n + j];
                let cij = c[i * n + j];
                if cij < INF / 2 {
                    let pair = PAIR_TYPE[seq[i] as usize][seq[j] as usize] as usize;
                    let branch =
                        cij + ML_BRANCH + au_penalty(pair) + branch_dangle_energy(&seq, i, j, pair);
                    if target == branch {
                        stack.push(TraceTask::Closed(i, j));
                        continue;
                    }
                }
                if target == m1[i * n + (j - 1)] + ML_UNPAIRED {
                    stack.push(TraceTask::Multi1(i, j - 1));
                }
            }
            TraceTask::Multi(i, j) => {
                if j <= i + MIN_HAIRPIN_LOOP {
                    continue;
                }
                let target = m[i * n + j];
                if target == m1[i * n + j] {
                    stack.push(TraceTask::Multi1(i, j));
                    continue;
                }
                if target == m[(i + 1) * n + j] + ML_UNPAIRED {
                    stack.push(TraceTask::Multi(i + 1, j));
                    continue;
                }
                for k in (i + MIN_HAIRPIN_LOOP + 1)..=(j - MIN_HAIRPIN_LOOP - 1) {
                    if target == m[i * n + (k - 1)] + m1[k * n + j] {
                        stack.push(TraceTask::Multi(i, k - 1));
                        stack.push(TraceTask::Multi1(k, j));
                        break;
                    }
                }
            }
        }
    }

    let mfe_kcal = (w[n] as f64) / 100.0;
    let mfe_rounded = (mfe_kcal * 100.0).round() / 100.0;
    let structure = String::from_utf8(dot).map_err(|e| e.to_string())?;

    Ok(RnaFoldResult {
        sequence: cleaned,
        structure,
        mfe: mfe_rounded,
        pairs,
    })
}

/// Clean-room MIT 2D radial layout for an RNA dot-bracket secondary structure
/// (after Bruccoleri & Heinrich 1988, CABIOS 4:167-173).
/// Returns `(x, y)` coordinates for each nucleotide so SVGs can be drawn with zero
/// external RNA libraries.
pub fn rna_layout_coords(structure: &str) -> Result<Vec<(f64, f64)>, String> {
    let bytes = structure.as_bytes();
    let n = bytes.len();
    if n == 0 {
        return Ok(Vec::new());
    }

    // Parse balanced dot-bracket pairs.
    let mut partner = vec![None::<usize>; n];
    let mut open_stack = Vec::new();
    for (idx, &ch) in bytes.iter().enumerate() {
        match ch {
            b'(' => open_stack.push(idx),
            b')' => {
                let open = open_stack
                    .pop()
                    .ok_or_else(|| "Unbalanced closing ')' in dot-bracket structure.".to_string())?;
                partner[open] = Some(idx);
                partner[idx] = Some(open);
            }
            b'.' => {}
            _ => {
                return Err(format!(
                    "Invalid character '{}' in dot-bracket structure.",
                    ch as char
                ))
            }
        }
    }
    if !open_stack.is_empty() {
        return Err("Unbalanced opening '(' in dot-bracket structure.".to_string());
    }

    let mut coords = vec![(0.0_f64, 0.0_f64); n];
    let step = 15.0_f64; // Backbone / pair spacing in logical layout units.

    fn layout_loop(
        start: usize,
        end: usize,
        is_exterior: bool,
        partner: &[Option<usize>],
        coords: &mut [(f64, f64)],
        origin: (f64, f64),
        entry_angle: f64,
        step: f64,
    ) {
        // Collect top-level items inside `start..=end`: unpaired bases and child helices.
        #[derive(Clone, Copy)]
        enum Elem {
            Base(usize),
            Stem(usize, usize),
        }
        let mut elems = Vec::new();
        let mut k = start;
        while k <= end {
            if let Some(p) = partner[k] {
                if p > k && p <= end {
                    elems.push(Elem::Stem(k, p));
                    k = p + 1;
                    continue;
                }
            }
            elems.push(Elem::Base(k));
            k += 1;
        }

        if is_exterior {
            // Lay out exterior bases horizontally along x, stems rising radially.
            let mut x = origin.0;
            let y = origin.1;
            for elem in elems {
                match elem {
                    Elem::Base(idx) => {
                        coords[idx] = (x, y);
                        x += step;
                    }
                    Elem::Stem(i, j) => {
                        let stem_mid_x = x + step * 0.5;
                        layout_stem(i, j, partner, coords, (stem_mid_x, y), -PI / 2.0, step);
                        x += step * 2.0;
                    }
                }
            }
            return;
        }

        // Interior loop polygon: 2 vertices for closing pair + 1 per unpaired + 2 per child stem.
        let mut slots = 2usize;
        for &e in &elems {
            slots += match e {
                Elem::Base(_) => 1,
                Elem::Stem(_, _) => 2,
            };
        }
        let radius = (slots as f64 * step) / (2.0 * PI);
        let radius = radius.max(step * 0.9);
        let dtheta = (2.0 * PI) / (slots as f64);

        // Circle center lies along `entry_angle` from midpoint of closing pair.
        let half_chord = (step * 0.5).min(radius * 0.95);
        let dist_center = (radius * radius - half_chord * half_chord).sqrt();
        let cx = origin.0 + dist_center * entry_angle.cos();
        let cy = origin.1 + dist_center * entry_angle.sin();

        // Starting angle just past the closing pair's 5' nucleotide.
        let base_angle = entry_angle + PI;
        let mut slot_idx = 1usize;
        for elem in elems {
            match elem {
                Elem::Base(idx) => {
                    let ang = base_angle + (slot_idx as f64 + 0.5) * dtheta;
                    coords[idx] = (cx + radius * ang.cos(), cy + radius * ang.sin());
                    slot_idx += 1;
                }
                Elem::Stem(i, j) => {
                    let ang1 = base_angle + (slot_idx as f64 + 0.5) * dtheta;
                    let ang2 = base_angle + (slot_idx as f64 + 1.5) * dtheta;
                    let mid_ang = 0.5 * (ang1 + ang2);
                    let p1 = (cx + radius * ang1.cos(), cy + radius * ang1.sin());
                    let p2 = (cx + radius * ang2.cos(), cy + radius * ang2.sin());
                    let mid = (0.5 * (p1.0 + p2.0), 0.5 * (p1.1 + p2.1));
                    layout_stem(i, j, partner, coords, mid, mid_ang, step);
                    slot_idx += 2;
                }
            }
        }
    }

    fn layout_stem(
        mut i: usize,
        mut j: usize,
        partner: &[Option<usize>],
        coords: &mut [(f64, f64)],
        start_mid: (f64, f64),
        dir_angle: f64,
        step: f64,
    ) {
        let dx = dir_angle.cos();
        let dy = dir_angle.sin();
        // Perpendicular unit vector pointing from 3' base to 5' base.
        let px = -dy;
        let py = dx;
        let half_w = step * 0.5;
        let mut mx = start_mid.0;
        let mut my = start_mid.1;

        loop {
            coords[i] = (mx + px * half_w, my + py * half_w);
            coords[j] = (mx - px * half_w, my - py * half_w);
            if i + 1 < j && partner[i + 1] == Some(j - 1) {
                i += 1;
                j -= 1;
                mx += dx * step;
                my += dy * step;
            } else {
                break;
            }
        }

        if i + 1 < j {
            layout_loop(i + 1, j - 1, false, partner, coords, (mx, my), dir_angle, step);
        }
    }

    layout_loop(0, n - 1, true, &partner, &mut coords, (0.0, 0.0), 0.0, step);
    Ok(coords)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_stack_matrix_180_degree_symmetry() {
        for p in 0..6 {
            for q in 0..6 {
                assert_eq!(
                    STACK[p][q],
                    STACK[REV_PAIR[q]][REV_PAIR[p]],
                    "asymmetric stack entry ({p}, {q})"
                );
            }
        }
    }

    #[test]
    fn test_classic_rna_hairpin_and_tetraloop() {
        let r1 = fold_rna("GGGGAAAACCCC").unwrap();
        assert_eq!(r1.structure, "((((....))))");
        assert_eq!(r1.pairs, 4);
        assert!((r1.mfe - (-5.38)).abs() < 0.25, "mfe={}", r1.mfe);

        let r2 = fold_rna("GGGCUUCGGCCC").unwrap();
        assert_eq!(r2.structure, "((((....))))");
        assert_eq!(r2.pairs, 4);
        assert!(r2.mfe < r1.mfe, "CUUCGG tetraloop must be more stable than AAAA");
        assert!((r2.mfe - (-6.24)).abs() < 0.25, "mfe={}", r2.mfe);
    }

    #[test]
    fn test_bioez_two_hairpin_regression() {
        // Exact sequence from BioEZ backend/tests/test_bio_tools.py
        let r = fold_rna("GGGAAAUCCCAGGGAAACCCU").unwrap();
        assert_eq!(r.structure, "(((....)))((((...))))");
        assert_eq!(r.pairs, 7);
        assert!(r.mfe < -5.0, "expected strong negative MFE, got {}", r.mfe);
    }

    #[test]
    fn test_terminator_hairpin_with_gu_wobble() {
        let r = fold_rna("GGGAGCCCUGGAAAGGGCUCCUUUUUUUU").unwrap();
        assert!(r.pairs >= 8, "expected strong terminator stem, got {}", r.structure);
        assert!(r.mfe < -12.0, "mfe={}", r.mfe);
    }

    #[test]
    fn test_yeast_trna_phe_multiloop_cloverleaf() {
        let trna = "GCGGAUUUAGCUCAGUUGGGAGAGCGCCAGACUGAAGAUCUGGAGGUCCUGUGUUCGAUCCACAGAAUUCGCACCA";
        let r = fold_rna(trna).unwrap();
        assert_eq!(r.structure.len(), trna.len());
        assert!(r.mfe < -18.0, "tRNA MFE={}", r.mfe);
        assert!(r.pairs >= 18, "tRNA pairs={} structure={}", r.pairs, r.structure);
        // Verify balanced dot-bracket.
        let mut depth = 0i32;
        for ch in r.structure.chars() {
            match ch {
                '(' => depth += 1,
                ')' => {
                    depth -= 1;
                    assert!(depth >= 0);
                }
                '.' => {}
                _ => panic!("invalid char"),
            }
        }
        assert_eq!(depth, 0);
    }

    #[test]
    fn test_length_cap_and_dna_t_to_u_normalization() {
        let long = "G".repeat(MAX_RNA_LEN + 1);
        assert!(fold_rna(&long).is_err());

        let r = fold_rna("GGGGTTTTCCCC").unwrap();
        assert_eq!(r.sequence, "GGGGUUUUCCCC");
        assert_eq!(r.structure, "((((....))))");
    }

    #[test]
    fn test_rna_layout_coords_finite_and_balanced() {
        let r = fold_rna("GGGAAAUCCCAGGGAAACCCU").unwrap();
        let coords = rna_layout_coords(&r.structure).unwrap();
        assert_eq!(coords.len(), r.sequence.len());
        assert!(coords.iter().all(|(x, y)| x.is_finite() && y.is_finite()));
    }
}
