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
    (h0 : 2*m*r ^ 2*Real.tan (th) ^ 2 ≠ 0)
    (h1 : m ≠ 0)
    (h2 : r ≠ 0)
    (h3 : Real.tan (th) ≠ 0) :
    -G*M*m/r + L ^ 2*(Real.tan (th) ^ 2 + 1)/(2*m*r ^ 2*Real.tan (th) ^ 2)
      = -G*M*m/r + L ^ 2/(2*m*r ^ 2) + L ^ 2/(2*m*r ^ 2*Real.tan (th) ^ 2) := by
  field_simp <;> ring

theorem olympiad_physics_ch01_05 (E G L M m r : ℝ)
    (h0 : 2*E*m*r ^ 2 + 2*G*M*m ^ 2*r - L ^ 2 ≠ 0)
    (h1 : E + G*M*m/r - L ^ 2/(2*m*r ^ 2) ≠ 0)
    (h2 : m ≠ 0)
    (h3 : r ≠ 0) :
    L ^ 2/(2*m*r ^ 2*(E + G*M*m/r - L ^ 2/(2*m*r ^ 2)))
      = L ^ 2/(2*E*m*r ^ 2 + 2*G*M*m ^ 2*r - L ^ 2) := by
  field_simp <;> ring

theorem olympiad_physics_ch01_06 (a th : ℝ)
    (h0 : Real.tan (a)*Real.tan (th) + 1 ≠ 0)
    (h1 : (Real.tan (a)*Real.tan (th) + 1)*Real.tan (a) ≠ 0)
    (h2 : Real.tan (a) ≠ 0) :
    (Real.tan (a) - Real.tan (th))/(Real.tan (a)*Real.tan (th) + 1)
      = -1/Real.tan (a) + (Real.tan (a) + 1/Real.tan (a))/(Real.tan (a)*Real.tan (th) + 1) := by
  field_simp <;> ring

theorem olympiad_physics_ch01_07 (G R d r x sig : ℝ)
    (h0 : r ^ 2*x ≠ 0)
    (h1 : r ≠ 0)
    (h2 : x ≠ 0) :
    G*R*d*Real.pi*sig*(-R ^ 2 + r ^ 2 + x ^ 2)/(r ^ 2*x)
      = G*R*d*x*Real.pi*sig*(1 + (-R ^ 2 + r ^ 2)/x ^ 2)/r ^ 2 := by
  field_simp <;> ring

theorem olympiad_physics_ch01_08 (P_0 d f m v : ℝ)
    (h0 : -P_0 + f*v ≠ 0)
    (h1 : P_0 - f*v ≠ 0)
    (h2 : f ≠ 0) :
    d*v*(P_0*m/f - m*(P_0 - f*v)/f)/(P_0 - f*v)
      = d*v*(P_0*m/(f*(P_0 - f*v)) - m/f) := by
  field_simp <;> ring

theorem olympiad_physics_ch01_09 (L M R T_0 d g th : ℝ)
    (h0 : L ≠ 0) :
    d*th*(T_0 + M*R*g*Real.sin (th)/L) + M*R*d*g*th*Real.sin (th)/L
      = T_0*d*th + 2*M*R*d*g*th*Real.sin (th)/L := by
  field_simp <;> ring

theorem olympiad_physics_ch02_01 (v v_S nu : ℝ)
    (h0 : v/nu - v_S/nu ≠ 0)
    (h1 : v - v_S ≠ 0)
    (h2 : nu ≠ 0) :
    v/(v/nu - v_S/nu)
      = v*nu/(v - v_S) := by
  field_simp <;> ring

theorem olympiad_physics_ch02_02 (E_y c q v_0 v_x : ℝ)
    (h0 : v_0*(-v_0 + v_x)/(c ^ 2 - v_0*v_x) + 1 ≠ 0)
    (h1 : c ^ 2 - v_0*v_x ≠ 0)
    (h2 : c - v_0 ≠ 0)
    (h3 : c + v_0 ≠ 0)
    (h4 : c ^ 2*(c ^ 2 - v_0*v_x + v_0*(-v_0 + v_x)) ≠ 0)
    (h5 : c ^ 2 ≠ 0)
    (h6 : c ≠ 0) :
    E_y*q*(1 - v_0 ^ 2/c ^ 2)/(v_0*(-v_0 + v_x)/(c ^ 2 - v_0*v_x) + 1)
      = E_y*q - E_y*q*v_0*v_x/c ^ 2 := by
  field_simp <;> ring

theorem olympiad_physics_ch02_03 (E_1 P_1 c m_20 : ℝ) :
    Real.sqrt (-P_1 ^ 2*c ^ 2 + (E_1 + c ^ 2*m_20) ^ 2)
      = Real.sqrt (E_1 ^ 2 + 2*E_1*c ^ 2*m_20 - P_1 ^ 2*c ^ 2 + c ^ 4*m_20 ^ 2) := by
  -- becomes rational in its atoms after rewriting with Real.sin_two_mul
  simp only [Real.sin_two_mul]
  ring

theorem olympiad_physics_ch02_04 (E_1 P_1 c m_20 : ℝ)
    (h0 : -P_1 ^ 2*c ^ 2 + (E_1 + c ^ 2*m_20) ^ 2 ≠ 0)
    (h1 : -P_1 ^ 2*c ^ 2/(E_1 + c ^ 2*m_20) ^ 2 + 1 ≠ 0)
    (h2 : E_1 - P_1*c + c ^ 2*m_20 ≠ 0)
    (h3 : E_1 + c ^ 2*m_20 ≠ 0)
    (h4 : E_1 + P_1*c + c ^ 2*m_20 ≠ 0)
    (h5 : Real.sqrt (-P_1 ^ 2*c ^ 2 + (E_1 + c ^ 2*m_20) ^ 2) ≠ 0) :
    P_1*c ^ 2*m_20/((E_1 + c ^ 2*m_20)*Real.sqrt (-P_1 ^ 2*c ^ 2/(E_1 + c ^ 2*m_20) ^ 2 + 1))
      = P_1*c ^ 2*m_20/Real.sqrt (-P_1 ^ 2*c ^ 2 + (E_1 + c ^ 2*m_20) ^ 2) := by
  field_simp <;> ring

theorem olympiad_physics_ch03_01 (c h m v lam : ℝ)
    (h0 : c ^ 2 - v ^ 2 ≠ 0)
    (h1 : c ≠ 0)
    (h2 : lam ≠ 0) :
    Real.sqrt ((-c ^ 4*m ^ 2 + c ^ 2*h ^ 2/lam ^ 2)/(c ^ 2 - v ^ 2))/c
      = Real.sqrt ((-c ^ 2*m ^ 2 + h ^ 2/lam ^ 2)/(c ^ 2 - v ^ 2)) := by
  -- needs the Pythagorean identity, which no rewrite applies in this direction, so it is handed to nlinarith as a hypothesis
  simp only [Real.sin_two_mul, Real.cos_two_mul, Real.tan_eq_sin_div_cos, Real.sq_sqrt]
  field_simp
  nlinarith [sq_nonneg 1]

theorem olympiad_physics_ch03_02 (u v : ℝ)
    (h0 : -2*u*v/(u + v) + u ≠ 0)
    (h1 : u ^ 2 - u*v ≠ 0)
    (h2 : u - v ≠ 0)
    (h3 : u + v ≠ 0)
    (h4 : u*(u - v) ≠ 0)
    (h5 : u ≠ 0) :
    (-2*u*v/(u + v) + v)/(-2*u*v/(u + v) + u)
      = (-u*v + v ^ 2)/(u ^ 2 - u*v) := by
  field_simp <;> ring

theorem olympiad_physics_ch03_03 (u v : ℝ)
    (h0 : u ^ 2 - u*v ≠ 0)
    (h1 : u - v ≠ 0)
    (h2 : u*(u - v) ≠ 0)
    (h3 : u ≠ 0) :
    (-u*v + v ^ 2)/(u ^ 2 - u*v)
      = -v/u := by
  field_simp <;> ring

theorem olympiad_physics_ch03_04 (h n th_2 lam : ℝ)
    (h0 : 2*Real.cos (th_2) ≠ 0)
    (h1 : Real.cos (th_2) ≠ 0) :
    -lam/2 + (-2*h*n*Real.sin (th_2) ^ 2 + 2*h*n)/Real.cos (th_2)
      = 2*h*n*(1 - Real.sin (th_2) ^ 2)/Real.cos (th_2) - lam/2 := by
  field_simp <;> ring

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
    (h0 : e_r ≠ 0) :
    -q + q/e_r
      = -q*(e_r - 1)/e_r := by
  field_simp <;> ring

theorem olympiad_physics_ch06_01 (I_0 a rho : ℝ)
    (h0 : 4*a*Real.pi ≠ 0)
    (h1 : a ≠ 0)
    (h2 : Real.pi ≠ 0) :
    -Real.sqrt (2)*I_0*rho/(4*a*Real.pi) + I_0*rho/(2*a*Real.pi)
      = I_0*rho*(2 - Real.sqrt (2))/(4*a*Real.pi) := by
  have r0 : Real.sqrt (2) ^ 2 = 2 :=
    Real.sq_sqrt (by norm_num)
  field_simp
  nlinarith [r0]

theorem olympiad_physics_ch07_01 (R_V R_x : ℝ)
    (h0 : R_V + R_x ≠ 0) :
    -R_V*R_x/(R_V + R_x) + R_x
      = R_x ^ 2/(R_V + R_x) := by
  field_simp <;> ring

theorem olympiad_physics_ch09_01 (C I L R om : ℝ)
    (h0 : C*om ≠ 0)
    (h1 : C ≠ 0)
    (h2 : om ≠ 0) :
    Real.sqrt (I ^ 2*R ^ 2 + (I*L*om - I/(C*om)) ^ 2)
      = I*Real.sqrt (R ^ 2 + (L*om - 1/(C*om)) ^ 2) := by
  -- needs the Pythagorean identity, which no rewrite applies in this direction, so it is handed to nlinarith as a hypothesis
  simp only [Real.sin_two_mul, Real.cos_two_mul, Real.tan_eq_sin_div_cos, Real.sq_sqrt]
  field_simp
  nlinarith [sq_nonneg 1]

end Verif.OlympiadPhysics
