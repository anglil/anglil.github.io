/-
  mathematical-physics -- verification of the steps published at
  https://anglil.github.io/verification/mathematical-physics.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.MathematicalPhysics

theorem gamma_one_half : Real.Gamma (1/2) = Real.sqrt Real.pi :=
  Real.Gamma_one_half_eq

theorem gamma_nat_succ (n : ℕ) : Real.Gamma (n+1) = n.factorial := by
  simpa using Real.Gamma_nat_eq_factorial n

theorem legendre_norm_one : ∫ x in (-1:ℝ)..1, x^2 = 2/3 := by
  rw [integral_pow]
  norm_num

theorem square_wave_cos_at_odd (n : ℕ) (hn : Odd n) :
    Real.cos (n * Real.pi) = -1 := by
  rw [Real.cos_nat_mul_pi]
  simpa using hn.neg_one_pow

theorem bessel_series_coefficient (k : ℕ) :
    ((k:ℝ)+1) * 2 / ((k+1) * (k+1)) = 2 / ((k:ℝ)+1) := by
  have h : ((k:ℝ)+1) ≠ 0 := by positivity
  field_simp <;> ring

theorem mathematical_physics_index_01 (l : ℝ)
    (hda : 4 ≠ 0)
    (hdb : 4 ≠ 0) :
    (4*l*(l + 1) + 1)/(4)
      = ((2*l + 1) ^ 2)/(4) := by
  rw [div_eq_div_iff hda hdb]
  ring

end Verif.MathematicalPhysics
