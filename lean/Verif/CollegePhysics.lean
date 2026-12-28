/-
  college-physics -- verification of the steps published at
  https://anglil.github.io/verification/college-physics.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.CollegePhysics

theorem maxwell_mixed_partials (a b T V : ℝ) (hV : V ≠ 0) :
    HasDerivAt (fun V : ℝ => -2*a*T - b*V - Real.log V) (-b - 1/V) V
    ∧ HasDerivAt (fun T : ℝ => -b*T - T/V) (-b - 1/V) T := by
  have hb : HasDerivAt (fun V : ℝ => -2*a*T - b*V) (-(b*1)) V :=
    ((hasDerivAt_id V).const_mul b).const_sub (-2*a*T)
  have h1 : HasDerivAt (fun V : ℝ => -2*a*T - b*V - Real.log V) (-(b*1) - V⁻¹) V :=
    hb.sub (Real.hasDerivAt_log hV)
  have h2 : HasDerivAt (fun T : ℝ => -b*T - T/V) (-b*1 - 1/V) T :=
    ((hasDerivAt_id T).const_mul (-b)).sub ((hasDerivAt_id T).div_const V)
  refine ⟨?_, ?_⟩
  · convert h1 using 1; field_simp
  · convert h2 using 1; ring

theorem planck_to_rayleigh_algebra (h c k T nu : ℝ)
    (hc : c ≠ 0) (hk : k ≠ 0) (hT : T ≠ 0)
    (hd : Real.exp (h*nu/(k*T)) - 1 ≠ 0) :
    2*h*nu^3/c^2/(Real.exp (h*nu/(k*T)) - 1)
      = (2*nu^2*k*T/c^2) * ((h*nu/(k*T)) / (Real.exp (h*nu/(k*T)) - 1)) := by
  field_simp <;> ring

theorem planck_term_value (n : ℝ) (hn : n ≠ 0) :
    (6 : ℝ)/n^4 = 3 * 2 / n^4 := by
  norm_num

theorem wien_equation_rearranged (x : ℝ) (hx : x ≠ 0)
    (he : Real.exp x ≠ 0) (h : 5*(Real.exp x - 1) = x * Real.exp x) :
    5*(1 - Real.exp (-x)) = x := by
  rw [Real.exp_neg]
  field_simp
  linear_combination h

theorem compton_max (h m c : ℝ) :
    h/(m*c) * (1 - Real.cos Real.pi) = 2*h/(m*c) := by
  rw [Real.cos_pi]
  ring

theorem sho_ground_normalisation (a : ℝ) (ha : 0 < a) :
    Real.sqrt (a/Real.pi) * Real.sqrt (Real.pi/a) = 1 := by
  have hpi : (0:ℝ) < Real.pi := Real.pi_pos
  rw [← Real.sqrt_mul (by positivity)]
  rw [div_mul_div_comm, mul_comm a Real.pi, div_self (by positivity)]
  exact Real.sqrt_one

end Verif.CollegePhysics
