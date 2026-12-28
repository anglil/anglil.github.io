/-
  machine-learning -- verification of the steps published at
  https://anglil.github.io/verification/machine-learning.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.MachineLearning

theorem sigmoid_deriv_identity (z : ℝ) :
    (Real.exp (-z)) / (1 + Real.exp (-z))^2
      = (1/(1 + Real.exp (-z))) * (1 - 1/(1 + Real.exp (-z))) := by
  have hpos : (0:ℝ) < 1 + Real.exp (-z) := by positivity
  field_simp <;> ring

theorem logistic_grad_identity (z y : ℝ) :
    (1/(1 + Real.exp (-z))) - y
      = (1 - y) * (1/(1 + Real.exp (-z))) - y * (1 - 1/(1 + Real.exp (-z))) := by
  have hpos : (0:ℝ) < 1 + Real.exp (-z) := by positivity
  field_simp <;> ring

open Matrix in
theorem ols_normal_eq {n p : ℕ} (X : Matrix (Fin n) (Fin p) ℝ)
    (y : Fin n → ℝ) (h : IsUnit (Xᵀ * X).det) :
    (Xᵀ * X).mulVec (((Xᵀ * X)⁻¹ * Xᵀ).mulVec y) = Xᵀ.mulVec y := by
  rw [Matrix.mulVec_mulVec, ← Matrix.mul_assoc,
      Matrix.mul_nonsing_inv _ h, Matrix.one_mul]

theorem softmax_sum_one {n : ℕ} (a : Fin n → ℝ)
    (hne : (Finset.univ : Finset (Fin n)).Nonempty) :
    ∑ i, Real.exp (a i) / ∑ j, Real.exp (a j) = 1 := by
  have hpos : (0:ℝ) < ∑ j, Real.exp (a j) :=
    Finset.sum_pos (fun j _ => Real.exp_pos _) hne
  rw [← Finset.sum_div, div_self (ne_of_gt hpos)]

theorem bias_variance (y Ey f : ℝ) :
    (y - f)^2 = (y - Ey)^2 + 2*(y - Ey)*(Ey - f) + (Ey - f)^2 := by
  ring

end Verif.MachineLearning
