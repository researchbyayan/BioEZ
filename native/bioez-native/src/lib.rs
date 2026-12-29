//! `bioez-native`: Clean-room MIT Rust implementations of SantaLucia (1998/2004)
//! DNA primer thermodynamics and Turner 2004 / Zuker (1981) RNA MFE secondary structure
//! prediction, with optional PyO3 Python bindings (`--features python`).

pub mod primers;
pub mod rna_fold;

#[cfg(feature = "python")]
mod py_bindings {
    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;
    use pyo3::types::{PyDict, PyList};

    use crate::primers::{
        self, DEFAULT_DNA_CONC, DEFAULT_DNTP_CONC, DEFAULT_DV_CONC, DEFAULT_MV_CONC,
        DEFAULT_TEMP_C, PrimerAnalysis,
    };
    use crate::rna_fold;

    fn analysis_to_pydict<'py>(
        py: Python<'py>,
        analysis: &PrimerAnalysis,
    ) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        let rows = PyList::empty(py);
        for p in &analysis.primers {
            let row = PyDict::new(py);
            row.set_item("name", &p.name)?;
            row.set_item("sequence", &p.sequence)?;
            row.set_item("length", p.length)?;
            row.set_item("tm", p.tm)?;
            row.set_item("gc", p.gc)?;
            row.set_item("hairpin_dg", p.hairpin_dg)?;
            row.set_item("self_dimer_dg", p.self_dimer_dg)?;
            rows.append(row)?;
        }
        out.set_item("primers", rows)?;
        match &analysis.pair {
            Some(pair) => {
                let pdict = PyDict::new(py);
                pdict.set_item("tm_difference", pair.tm_difference)?;
                pdict.set_item("cross_dimer_dg", pair.cross_dimer_dg)?;
                out.set_item("pair", pdict)?;
            }
            None => {
                out.set_item("pair", py.None())?;
            }
        }
        out.set_item("source", &analysis.source)?;
        Ok(out)
    }

    /// Calculate DNA melting temperature Tm (°C) using SantaLucia (1998) + von Ahsen (2001).
    #[pyfunction]
    #[pyo3(signature = (seq, mv_conc=DEFAULT_MV_CONC, dv_conc=DEFAULT_DV_CONC, dntp_conc=DEFAULT_DNTP_CONC, dna_conc=DEFAULT_DNA_CONC))]
    fn calc_tm(
        seq: &str,
        mv_conc: f64,
        dv_conc: f64,
        dntp_conc: f64,
        dna_conc: f64,
    ) -> PyResult<f64> {
        primers::calc_tm(seq, mv_conc, dv_conc, dntp_conc, dna_conc).map_err(PyValueError::new_err)
    }

    /// Calculate DNA hairpin ΔG (kcal/mol), or None if no stable hairpin forms.
    #[pyfunction]
    #[pyo3(signature = (seq, temp_c=DEFAULT_TEMP_C, mv_conc=DEFAULT_MV_CONC, dv_conc=DEFAULT_DV_CONC, dntp_conc=DEFAULT_DNTP_CONC))]
    fn calc_hairpin_dg(
        seq: &str,
        temp_c: f64,
        mv_conc: f64,
        dv_conc: f64,
        dntp_conc: f64,
    ) -> PyResult<Option<f64>> {
        primers::calc_hairpin_dg(seq, temp_c, mv_conc, dv_conc, dntp_conc)
            .map_err(PyValueError::new_err)
    }

    /// Calculate DNA homodimer (self-dimer) ΔG (kcal/mol), or None if no stable dimer forms.
    #[pyfunction]
    #[pyo3(signature = (seq, temp_c=DEFAULT_TEMP_C, mv_conc=DEFAULT_MV_CONC, dv_conc=DEFAULT_DV_CONC, dntp_conc=DEFAULT_DNTP_CONC))]
    fn calc_homodimer_dg(
        seq: &str,
        temp_c: f64,
        mv_conc: f64,
        dv_conc: f64,
        dntp_conc: f64,
    ) -> PyResult<Option<f64>> {
        primers::calc_homodimer_dg(seq, temp_c, mv_conc, dv_conc, dntp_conc)
            .map_err(PyValueError::new_err)
    }

    /// Calculate DNA heterodimer (cross-dimer) ΔG (kcal/mol), or None if no stable dimer forms.
    #[pyfunction]
    #[pyo3(signature = (seq1, seq2, temp_c=DEFAULT_TEMP_C, mv_conc=DEFAULT_MV_CONC, dv_conc=DEFAULT_DV_CONC, dntp_conc=DEFAULT_DNTP_CONC))]
    fn calc_heterodimer_dg(
        seq1: &str,
        seq2: &str,
        temp_c: f64,
        mv_conc: f64,
        dv_conc: f64,
        dntp_conc: f64,
    ) -> PyResult<Option<f64>> {
        primers::calc_heterodimer_dg(seq1, seq2, temp_c, mv_conc, dv_conc, dntp_conc)
            .map_err(PyValueError::new_err)
    }

    /// Analyze a forward/reverse primer pair returning BioEZ's `primers_result` dict schema.
    #[pyfunction]
    #[pyo3(signature = (forward, reverse, mv_conc=DEFAULT_MV_CONC, dv_conc=DEFAULT_DV_CONC, dntp_conc=DEFAULT_DNTP_CONC, dna_conc=DEFAULT_DNA_CONC, temp_c=DEFAULT_TEMP_C))]
    fn analyze_primer_pair<'py>(
        py: Python<'py>,
        forward: &str,
        reverse: &str,
        mv_conc: f64,
        dv_conc: f64,
        dntp_conc: f64,
        dna_conc: f64,
        temp_c: f64,
    ) -> PyResult<Bound<'py, PyDict>> {
        let analysis = primers::analyze_primer_pair(
            forward, reverse, mv_conc, dv_conc, dntp_conc, dna_conc, temp_c,
        )
        .map_err(PyValueError::new_err)?;
        analysis_to_pydict(py, &analysis)
    }

    /// Analyze 1..=4 primers (list of `(name, sequence)` tuples) returning BioEZ's `primers_result` dict schema.
    #[pyfunction]
    #[pyo3(signature = (primers_list, mv_conc=DEFAULT_MV_CONC, dv_conc=DEFAULT_DV_CONC, dntp_conc=DEFAULT_DNTP_CONC, dna_conc=DEFAULT_DNA_CONC, temp_c=DEFAULT_TEMP_C))]
    fn analyze_primers<'py>(
        py: Python<'py>,
        primers_list: Vec<(String, String)>,
        mv_conc: f64,
        dv_conc: f64,
        dntp_conc: f64,
        dna_conc: f64,
        temp_c: f64,
    ) -> PyResult<Bound<'py, PyDict>> {
        let analysis = primers::analyze_primers(
            &primers_list,
            mv_conc,
            dv_conc,
            dntp_conc,
            dna_conc,
            temp_c,
        )
        .map_err(PyValueError::new_err)?;
        analysis_to_pydict(py, &analysis)
    }

    /// Fold an RNA sequence via Turner 2004 / Zuker MFE DP -> `(dot_bracket, mfe_kcal_mol, pairs)`.
    #[pyfunction]
    fn fold_rna(sequence: &str) -> PyResult<(String, f64, usize)> {
        let res = rna_fold::fold_rna(sequence).map_err(PyValueError::new_err)?;
        Ok((res.structure, res.mfe, res.pairs))
    }

    /// Compute clean-room MIT 2D radial layout coordinates `[(x, y), ...]` for an RNA dot-bracket structure.
    #[pyfunction]
    fn rna_layout_coords(structure: &str) -> PyResult<Vec<(f64, f64)>> {
        rna_fold::rna_layout_coords(structure).map_err(PyValueError::new_err)
    }

    #[pymodule]
    fn bioez_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(calc_tm, m)?)?;
        m.add_function(wrap_pyfunction!(calc_hairpin_dg, m)?)?;
        m.add_function(wrap_pyfunction!(calc_homodimer_dg, m)?)?;
        m.add_function(wrap_pyfunction!(calc_heterodimer_dg, m)?)?;
        m.add_function(wrap_pyfunction!(analyze_primer_pair, m)?)?;
        m.add_function(wrap_pyfunction!(analyze_primers, m)?)?;
        m.add_function(wrap_pyfunction!(fold_rna, m)?)?;
        m.add_function(wrap_pyfunction!(rna_layout_coords, m)?)?;
        Ok(())
    }
}
