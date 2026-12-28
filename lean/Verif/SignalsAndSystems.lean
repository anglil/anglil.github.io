/-
  signals-and-systems -- verification of the steps published at
  https://anglil.github.io/verification/signals-and-systems.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.SignalsAndSystems

theorem laplace_exp_antiderivative (a t : ℝ) (ha : a ≠ 0) :
    HasDerivAt (fun t => -Real.exp (-a*t)/a) (Real.exp (-a*t)) t := by
  have h : HasDerivAt (fun t : ℝ => Real.exp (-a*t)) (-a * Real.exp (-a*t)) t := by
    simpa [mul_comm] using
      (Real.hasDerivAt_exp (-a*t)).comp t ((hasDerivAt_id t).const_mul (-a))
  simpa [div_eq_mul_inv, mul_comm, mul_assoc, ha] using (h.div_const a).neg

theorem rect_transform_core (x : ℝ) :
    Complex.exp (x*Complex.I) - Complex.exp (-x*Complex.I)
      = 2*Complex.I*Real.sin x := by
  rw [Complex.exp_mul_I, show ((-x : ℝ) : ℂ) = -(x : ℂ) by push_cast; ring,
      neg_mul, ← Complex.exp_neg, Complex.exp_neg, Complex.exp_mul_I]
  field_simp [Complex.exp_ne_zero]
  push_cast
  ring_nf
  simp [Complex.ext_iff, Real.sin_sq_add_cos_sq]

theorem sine_sq_half_angle (x : ℝ) :
    Real.sin x ^ 2 = (1 - Real.cos (2*x))/2 := by
  rw [Real.cos_two_mul]
  linear_combination (3/2 : ℝ) * Real.sin_sq_add_cos_sq x

theorem conv_delta_sifting {α : Type*} [MeasurableSpace α]
    [MeasurableSingletonClass α] (f : α → ℝ) (a : α) :
    ∫ x, f x ∂(MeasureTheory.Measure.dirac a) = f a :=
  MeasureTheory.integral_dirac f a

theorem euler_formula (t : ℝ) :
    Complex.exp (t * Complex.I) = Real.cos t + Real.sin t * Complex.I :=
  Complex.exp_mul_I

end Verif.SignalsAndSystems
