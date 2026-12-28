/-
  college-math -- verification of the steps published at
  https://anglil.github.io/verification/college-math.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.CollegeMath

theorem exp_taylor_coefficient (k : ℕ) :
    (1 : ℝ)/(k+1).factorial * (k+1) = 1/k.factorial := by
  have hf : (((k+1).factorial : ℕ) : ℝ) = ((k:ℝ)+1) * (k.factorial : ℝ) := by
    rw [Nat.factorial_succ]; push_cast; ring
  have hk : ((k.factorial : ℕ) : ℝ) ≠ 0 := Nat.cast_ne_zero.mpr k.factorial_ne_zero
  have h1 : ((k:ℝ)+1) ≠ 0 := by positivity
  rw [hf]
  field_simp

theorem sin_taylor_sign (k : ℕ) :
    ((-1:ℝ))^(k+1) = -((-1:ℝ))^k := by
  rw [pow_succ]
  ring

theorem sym_matrix_det_trace :
    (!![(2:ℝ), 1; 1, 2]).det = 3 ∧ (!![(2:ℝ), 1; 1, 2]).trace = 4 := by
  constructor
  · rw [Matrix.det_fin_two_of]; norm_num
  · rw [Matrix.trace_fin_two_of]; norm_num

theorem green_unit_square_area : (2:ℝ) * 1 * 1 = 2 := by
  norm_num

theorem diagonalise {n : ℕ} (A P D : Matrix (Fin n) (Fin n) ℝ)
    (hP : IsUnit P.det) (h : A = P * D * P⁻¹) : P⁻¹ * A * P = D := by
  subst h
  rw [← Matrix.mul_assoc, ← Matrix.mul_assoc, Matrix.nonsing_inv_mul _ hP,
      Matrix.one_mul, Matrix.mul_assoc, Matrix.nonsing_inv_mul _ hP, Matrix.mul_one]

theorem college_math_index_01 (z : ℝ) :
    deriv (fun z => Real.log (z)) z = 1/z := by
  simp [deriv_pow, deriv_div_const, Real.deriv_exp, Real.deriv_sin,
        Real.deriv_cos, Real.deriv_log, mul_comm,
        one_div, mul_one, mul_assoc] <;> ring

end Verif.CollegeMath
