/-
  applied-math -- verification of the steps published at
  https://anglil.github.io/verification/applied-math.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.AppliedMath

theorem sho_solution_algebra (C1 C2 t : ℝ) :
    (-4*(C1 * Real.cos (2*t) + C2 * Real.sin (2*t)))
      + 4 * (C1 * Real.cos (2*t) + C2 * Real.sin (2*t)) = 0 := by
  ring

theorem laplace_t_exp_antiderivative (b t : ℝ) (hb : b ≠ 0) :
    HasDerivAt (fun t => -(t/b + 1/b^2) * Real.exp (-b*t))
               (t * Real.exp (-b*t)) t := by
  have he : HasDerivAt (fun t : ℝ => Real.exp (-b*t)) (-b * Real.exp (-b*t)) t := by
    simpa [mul_comm] using
      (Real.hasDerivAt_exp (-b*t)).comp t ((hasDerivAt_id t).const_mul (-b))
  have hp : HasDerivAt (fun t : ℝ => -(t/b + 1/b^2)) (-(1/b)) t := by
    simpa using (((hasDerivAt_id t).div_const b).add_const (1/b^2)).neg
  have := hp.mul he
  field_simp at this ⊢
  convert this using 1
  field_simp
  ring

theorem rotation_generator_sq :
    (!![(0:ℝ), 1; -1, 0]) * (!![(0:ℝ), 1; -1, 0]) = -1 := by
  ext i j
  fin_cases i <;> fin_cases j <;>
    simp [Matrix.mul_apply, Fin.sum_univ_two, Matrix.one_apply,
          Matrix.neg_apply] <;> norm_num

theorem heat_equation_separation (x t : ℝ) :
    HasDerivAt (fun t : ℝ => Real.exp (-t) * Real.sin x)
               (-(Real.exp (-t) * Real.sin x)) t
    ∧ HasDerivAt (fun x : ℝ => Real.exp (-t) * Real.cos x)
                 (-(Real.exp (-t) * Real.sin x)) x := by
  constructor
  · have h : HasDerivAt (fun t : ℝ => Real.exp (-t)) (-Real.exp (-t)) t := by
      simpa using (Real.hasDerivAt_exp (-t)).comp t (hasDerivAt_neg t)
    simpa [neg_mul] using h.mul_const (Real.sin x)
  · simpa [mul_comm] using (Real.hasDerivAt_cos x).const_mul (Real.exp (-t))

theorem newton_sqrt_two_fixed : (Real.sqrt 2 + 2/Real.sqrt 2)/2 = Real.sqrt 2 := by
  have h : Real.sqrt 2 ≠ 0 := by positivity
  have hsq : Real.sqrt 2 * Real.sqrt 2 = 2 := Real.mul_self_sqrt (by norm_num)
  field_simp
  linear_combination hsq

end Verif.AppliedMath
