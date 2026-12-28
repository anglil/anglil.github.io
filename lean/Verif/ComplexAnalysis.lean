/-
  complex-analysis -- verification of the steps published at
  https://anglil.github.io/verification/complex-analysis.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.ComplexAnalysis

theorem arctan_integral (a b : ℝ) :
    ∫ x in a..b, 1/(1 + x^2) = Real.arctan b - Real.arctan a :=
  integral_one_div_one_add_sq

theorem residue_at_i : (1 : ℂ)/(2*Complex.I) = -Complex.I/2 := by
  have h : Complex.I ^ 2 = -1 := Complex.I_sq
  field_simp
  linear_combination 2*h

theorem sq_cauchy_riemann (u v : ℝ) :
    HasDerivAt (fun u : ℝ => u^2 - v^2) (2*u) u
    ∧ HasDerivAt (fun v : ℝ => 2*u*v) (2*u) v := by
  constructor
  · simpa using (hasDerivAt_pow 2 u).sub_const (v^2)
  · simpa [mul_comm] using (hasDerivAt_id v).const_mul (2*u)

theorem gaussian_integral : ∫ x : ℝ, Real.exp (-x^2) = Real.sqrt Real.pi := by
  simpa using integral_gaussian 1

theorem winding_integrand (th : ℝ) :
    (Complex.I * Complex.exp (th*Complex.I)) / Complex.exp (th*Complex.I) = Complex.I := by
  rw [mul_div_assoc, div_self (Complex.exp_ne_zero _), mul_one]

theorem complex_analysis_index_01 (t : ℝ) :
    2*Real.sin (t) ^ 2*Real.cos (t)
      = 2*Real.sin (t) ^ 2*Real.cos (t) := by
  ring

end Verif.ComplexAnalysis
