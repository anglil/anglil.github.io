/-
  information-theory -- verification of the steps published at
  https://anglil.github.io/verification/information-theory.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.InformationTheory

theorem binary_entropy_symm (p : ℝ) :
    -p * Real.logb 2 p - (1-p) * Real.logb 2 (1-p)
      = -(1-p) * Real.logb 2 (1-p) - (1-(1-p)) * Real.logb 2 (1-(1-p)) := by
  have h : (1 : ℝ) - (1 - p) = p := by ring
  rw [h]
  ring

theorem binEntropy_half_eq_one :
    -(1/2 : ℝ) * Real.logb 2 (1/2) - (1/2) * Real.logb 2 (1/2) = 1 := by
  have h : Real.logb 2 ((1:ℝ)/2) = -1 := by
    rw [one_div, Real.logb_inv, Real.logb_self_eq_one] <;> norm_num
  rw [h]
  norm_num

theorem binEntropy_second_deriv_denom_pos (p : ℝ)
    (h0 : 0 < p) (h1 : p < 1) : 0 < p * (1 - p) * Real.log 2 := by
  have h2 : 0 < Real.log 2 := Real.log_pos (by norm_num)
  have h3 : 0 < 1 - p := by linarith
  positivity

theorem kl_two_point_bound (p q : ℝ) (hp : 0 < p) (hq : 0 < q) :
    Real.log (q/p) ≤ q/p - 1 :=
  Real.log_le_sub_one_of_pos (by positivity)

theorem bsc_uniform_input_gives_uniform_output (p : ℝ) :
    (1/2 : ℝ) * (1-p) + (1 - 1/2) * p = 1/2 := by
  ring

theorem uniform_entropy_three :
    -3 * ((1/3 : ℝ) * Real.logb 2 (1/3)) = Real.logb 2 3 := by
  have h : Real.logb 2 ((1:ℝ)/3) = -Real.logb 2 3 := by
    rw [one_div, Real.logb_inv]
  rw [h]
  ring

end Verif.InformationTheory
