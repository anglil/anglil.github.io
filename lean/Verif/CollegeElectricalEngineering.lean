/-
  college-electrical-engineering -- verification of the steps published at
  https://anglil.github.io/verification/college-electrical-engineering.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.CollegeElectricalEngineering

theorem rc_step_identity (R C V t : ℝ) (hRC : R*C ≠ 0) :
    R*C * (V * Real.exp (-t/(R*C)) / (R*C)) + V*(1 - Real.exp (-t/(R*C))) = V := by
  field_simp

theorem lc_resonance (L C : ℝ) (hL : 0 < L) (hC : 0 < C) :
    (1/Real.sqrt (L*C)) * L = 1/((1/Real.sqrt (L*C)) * C) := by
  have hpos : (0:ℝ) < L*C := by positivity
  have hs : Real.sqrt (L*C) ≠ 0 := by positivity
  have hsq : Real.sqrt (L*C) * Real.sqrt (L*C) = L*C :=
    Real.mul_self_sqrt (le_of_lt hpos)
  field_simp
  linear_combination hsq

theorem parallel_resistance (R1 R2 : ℝ) (h1 : R1 ≠ 0) (h2 : R2 ≠ 0)
    (hs : R1 + R2 ≠ 0) :
    (1/R1 + 1/R2)⁻¹ = R1*R2/(R1+R2) := by
  rw [inv_eq_one_div]
  field_simp
  ring

theorem thevenin_divider (Vs R1 R2 RL : ℝ)
    (h2 : R2 + RL ≠ 0) (hs : R1 + R2 ≠ 0)
    (hd1 : R1*R2/(R1+R2) + RL ≠ 0) (hd2 : R1 + R2*RL/(R2+RL) ≠ 0) :
    (Vs*R2/(R1+R2)) * RL / (R1*R2/(R1+R2) + RL)
      = Vs * (R2*RL/(R2+RL)) / (R1 + R2*RL/(R2+RL)) := by
  field_simp
  ring

theorem power_triangle (S phi : ℝ) :
    (S*Real.cos phi)^2 + (S*Real.sin phi)^2 = S^2 := by
  linear_combination S^2 * Real.sin_sq_add_cos_sq phi

theorem college_electrical_engineering_ch01_01 (C G L om : ℝ)
    (h0 : I*C*L*om ^ 2 + G*L*om - I ≠ 0)
    (h1 : I*C*om + G - I/(L*om) ≠ 0)
    (h2 : -C*L*om ^ 2 + I*G*L*om + 1 ≠ 0)
    (h3 : L ≠ 0)
    (h4 : om ≠ 0) :
    1/(I*C*om + G - I/(L*om))
      = I*L*om/(-C*L*om ^ 2 + I*G*L*om + 1) := by
  field_simp
  ring

theorem college_electrical_engineering_ch01_02 (C R om : ℝ)
    (h0 : I*C*R*om + 1 ≠ 0)
    (h1 : C*R*om - I ≠ 0)
    (h2 : R - I/(C*om) ≠ 0)
    (h3 : C ≠ 0)
    (h4 : om ≠ 0) :
    -I/(C*om*(R - I/(C*om)))
      = 1/(I*C*R*om + 1) := by
  field_simp
  ring

theorem college_electrical_engineering_ch01_03 (C L R om : ℝ)
    (h0 : I*C*L*om ^ 2 + C*R*om - I ≠ 0)
    (h1 : I*L*om + R - I/(C*om) ≠ 0)
    (h2 : -C*L*om ^ 2 + I*C*R*om + 1 ≠ 0)
    (h3 : C ≠ 0)
    (h4 : om ≠ 0) :
    R/(I*L*om + R - I/(C*om))
      = I*C*R*om/(-C*L*om ^ 2 + I*C*R*om + 1) := by
  field_simp
  ring

theorem college_electrical_engineering_ch02_01 (G_p P_nA P_ni : ℝ)
    (h0 : G_p*P_ni ≠ 0)
    (h1 : G_p ≠ 0)
    (h2 : P_ni ≠ 0) :
    (G_p*P_ni + P_nA)/(G_p*P_ni)
      = 1 + P_nA/(G_p*P_ni) := by
  field_simp
  ring

end Verif.CollegeElectricalEngineering
