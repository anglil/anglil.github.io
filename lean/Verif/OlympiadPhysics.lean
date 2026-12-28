/-
  olympiad-physics -- verification of the steps published at
  https://anglil.github.io/verification/olympiad-physics.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.OlympiadPhysics

theorem kepler_third (G M r T : ℝ) (hr : r ≠ 0) (hT : T ≠ 0)
    (hG : G ≠ 0) (hM : M ≠ 0) (h : G*M*T^2 = (2*Real.pi)^2 * r^3) :
    T^2/r^3 = 4*Real.pi^2/(G*M) := by
  field_simp
  linear_combination h

theorem escape_velocity (G M R : ℝ) (h : 0 ≤ 2*G*M/R) (hR : R ≠ 0) :
    Real.sqrt (2*G*M/R)^2 / 2 = G*M/R := by
  rw [Real.sq_sqrt h]
  field_simp <;> ring

theorem ring_inertia_diameter (m R : ℝ) (hpi : Real.pi ≠ 0) :
    (R^2 * m/(2*Real.pi)) * Real.pi = m*R^2/2 := by
  field_simp <;> ring

theorem string_wave_speed (T rho : ℝ) (h : 0 ≤ T/rho) (hr : rho ≠ 0) :
    Real.sqrt (T/rho)^2 * rho = T := by
  rw [Real.sq_sqrt h]
  field_simp

theorem projectile_range_stationary (v g : ℝ) (hg : g ≠ 0) :
    v^2 * (2 * Real.cos (2*(Real.pi/4)))/g = 0 := by
  have h : 2*(Real.pi/4) = Real.pi/2 := by ring
  rw [h, Real.cos_pi_div_two]
  simp

theorem olympiad_physics_ch01_01 (t : ℝ) :
    -4*Real.sin (t)*Real.cos (t) ^ 3 + 4*Real.sin (t)*Real.cos (t)
      = 4*Real.sin (t) ^ 3*Real.cos (t) := by
  linear_combination (-4*Real.sin (t)*Real.cos (t)) * Real.sin_sq_add_cos_sq (t)

theorem olympiad_physics_ch01_02 (R t : ℝ) :
    4*R*Real.sin (t)*Real.cos (t) ^ 2
      = 4*R*Real.sin (t)*Real.cos (t) ^ 2 := by
  ring

theorem olympiad_physics_ch01_03 (G L M m r t : ℝ) :
    -16*G*M*m ^ 3*r ^ 3*Real.sin (t) ^ 6 + 8*L ^ 2*m*r ^ 2*Real.sin (t) ^ 4
      = -16*G*M*m ^ 3*r ^ 3*Real.sin (t) ^ 6 + 8*L ^ 2*m*r ^ 2*Real.sin (t) ^ 6 + 8*L ^ 2*m*r ^ 2*Real.sin (t) ^ 4*Real.cos (t) ^ 2 := by
  linear_combination (-8*L ^ 2*m*r ^ 2*Real.sin (t) ^ 4) * Real.sin_sq_add_cos_sq (t)

theorem olympiad_physics_ch01_04 (G L M m r th : ℝ)
    (hda : 2*m*r ^ 2*Real.tan (th) ^ 2 ≠ 0)
    (hdb : 2*m*r ^ 2*Real.tan (th) ^ 2 ≠ 0) :
    (-2*G*M*m ^ 2*r*Real.tan (th) ^ 2 + L ^ 2*(Real.tan (th) ^ 2 + 1))/(2*m*r ^ 2*Real.tan (th) ^ 2)
      = (-2*G*M*m ^ 2*r*Real.tan (th) ^ 2 + L ^ 2*Real.tan (th) ^ 2 + L ^ 2)/(2*m*r ^ 2*Real.tan (th) ^ 2) := by
  rw [div_eq_div_iff hda hdb]
  ring

theorem olympiad_physics_ch01_06 (a th : ℝ)
    (hda : Real.tan (a)*Real.tan (th) + 1 ≠ 0)
    (hdb : (Real.tan (a)*Real.tan (th) + 1)*Real.tan (a) ≠ 0) :
    (Real.tan (a) - Real.tan (th))/(Real.tan (a)*Real.tan (th) + 1)
      = (Real.tan (a) ^ 2 - Real.tan (a)*Real.tan (th))/((Real.tan (a)*Real.tan (th) + 1)*Real.tan (a)) := by
  rw [div_eq_div_iff hda hdb]
  ring

theorem olympiad_physics_ch02_02 (E_y c q v_0 v_x : ℝ)
    (hda : c ^ 2*(c ^ 2 - v_0*v_x + v_0*(-v_0 + v_x)) ≠ 0)
    (hdb : c ^ 2 ≠ 0) :
    (E_y*q*(c ^ 2 - v_0 ^ 2)*(c ^ 2 - v_0*v_x))/(c ^ 2*(c ^ 2 - v_0*v_x + v_0*(-v_0 + v_x)))
      = (E_y*q*(c ^ 2 - v_0*v_x))/(c ^ 2) := by
  rw [div_eq_div_iff hda hdb]
  ring

theorem olympiad_physics_ch03_03 (u v : ℝ)
    (hda : u*(u - v) ≠ 0)
    (hdb : u ≠ 0) :
    (v*(-u + v))/(u*(u - v))
      = (-v)/(u) := by
  rw [div_eq_div_iff hda hdb]
  ring

theorem olympiad_physics_ch03_05 (h n th_2 lam : ℝ) :
    -8*h*n*Real.sin (th_2) ^ 2 + 8*h*n - 2*lam*Real.cos (th_2)
      = 8*h*n*Real.cos (th_2) ^ 2 - 2*lam*Real.cos (th_2) := by
  linear_combination (-8*h*n) * Real.sin_sq_add_cos_sq (th_2)

theorem olympiad_physics_ch03_06 (a b : ℝ) :
    -4*Real.sin (a)*Real.sin (b)*Real.cos (a) ^ 2 - 4*Real.sin (b) ^ 2*Real.cos (a)*Real.cos (b)
      = -4*Real.sin (a)*Real.sin (b)*Real.cos (a) ^ 2 - 4*Real.sin (b) ^ 2*Real.cos (a)*Real.cos (b) := by
  ring

theorem olympiad_physics_ch03_07 (a b : ℝ) :
    -4*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a)*Real.cos (b) - 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 2 - 4*Real.sin (a)*Real.sin (b)*Real.cos (a) ^ 2*Real.cos (b) ^ 2 - 4*Real.sin (b) ^ 2*Real.cos (a) ^ 3*Real.cos (b)
      = -4*Real.sin (a)*Real.sin (b)*Real.cos (a) ^ 2 - 4*Real.sin (b) ^ 2*Real.cos (a)*Real.cos (b) := by
  linear_combination (-4*Real.sin (a)*Real.sin (b) ^ 3 - 4*Real.sin (a)*Real.sin (b)*Real.cos (b) ^ 2 + 4*Real.sin (a)*Real.sin (b) - 4*Real.sin (b) ^ 2*Real.cos (a)*Real.cos (b)) * Real.sin_sq_add_cos_sq (a) + (4*Real.sin (a) ^ 3*Real.sin (b) - 4*Real.sin (a)*Real.sin (b)) * Real.sin_sq_add_cos_sq (b)

theorem olympiad_physics_ch03_08 (a b : ℝ) :
    4*Real.sin (a) ^ 4*Real.cos (a) ^ 2*Real.cos (b) ^ 4 - 2*Real.sin (a) ^ 4*Real.cos (a) ^ 2*Real.cos (b) ^ 2 + 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a) ^ 3*Real.cos (b) ^ 3 - 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a) ^ 3*Real.cos (b) - 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) ^ 5 + 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) ^ 3 - 4*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 4*Real.cos (b) ^ 2 - 2*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 4 - 4*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 2*Real.cos (b) ^ 4 + 8*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 2*Real.cos (b) ^ 2 - 2*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (b) ^ 4 - 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 5*Real.cos (b) + 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 3*Real.cos (b) ^ 3 + 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 3*Real.cos (b) - 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a)*Real.cos (b) ^ 3 + 4*Real.sin (b) ^ 4*Real.cos (a) ^ 4*Real.cos (b) ^ 2 - 2*Real.sin (b) ^ 4*Real.cos (a) ^ 2*Real.cos (b) ^ 2
      = 4*Real.sin (a) ^ 4*Real.cos (a) ^ 2*Real.cos (b) ^ 4 - 2*Real.sin (a) ^ 4*Real.cos (a) ^ 2*Real.cos (b) ^ 2 - 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a) ^ 3*Real.cos (b) ^ 3 + 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a) ^ 3*Real.cos (b) + 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) ^ 5 - 4*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) ^ 3 - 4*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 4*Real.cos (b) ^ 2 - 2*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 4 - 4*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 2*Real.cos (b) ^ 4 + 8*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (a) ^ 2*Real.cos (b) ^ 2 - 2*Real.sin (a) ^ 2*Real.sin (b) ^ 2*Real.cos (b) ^ 4 + 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 5*Real.cos (b) - 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 3*Real.cos (b) ^ 3 - 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 3*Real.cos (b) + 4*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a)*Real.cos (b) ^ 3 + 4*Real.sin (b) ^ 4*Real.cos (a) ^ 4*Real.cos (b) ^ 2 - 2*Real.sin (b) ^ 4*Real.cos (a) ^ 2*Real.cos (b) ^ 2 := by
  linear_combination (8*Real.sin (a) ^ 3*Real.sin (b) ^ 3*Real.cos (a)*Real.cos (b) + 8*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) ^ 3 - 8*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) - 8*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a) ^ 3*Real.cos (b) + 8*Real.sin (a)*Real.sin (b) ^ 3*Real.cos (a)*Real.cos (b) ^ 3) * Real.sin_sq_add_cos_sq (a) + (-8*Real.sin (a) ^ 5*Real.sin (b)*Real.cos (a)*Real.cos (b) - 8*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b) ^ 3 + 8*Real.sin (a) ^ 3*Real.sin (b)*Real.cos (a)*Real.cos (b)) * Real.sin_sq_add_cos_sq (b)

theorem olympiad_physics_ch03_09 (t lam lam_c : ℝ) :
    2*lam ^ 2*Real.sin (t) ^ 2*Real.cos (t) + 2*lam*lam_c*Real.sin (t) ^ 2*Real.cos (t)
      = 2*lam ^ 2*Real.sin (t) ^ 2*Real.cos (t) + 2*lam*lam_c*Real.sin (t) ^ 2*Real.cos (t) := by
  ring

theorem olympiad_physics_ch05_01 (q e_r : ℝ)
    (hda : e_r ≠ 0)
    (hdb : e_r ≠ 0) :
    (q*(1 - e_r))/(e_r)
      = (-q*(e_r - 1))/(e_r) := by
  rw [div_eq_div_iff hda hdb]
  ring

end Verif.OlympiadPhysics
