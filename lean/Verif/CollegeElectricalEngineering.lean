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
  have h : R*C * (V * Real.exp (-t/(R*C)) / (R*C)) = V * Real.exp (-t/(R*C)) := by
    field_simp
  rw [h]; ring

theorem lc_resonance (L C : ℝ) (hL : 0 < L) (hC : 0 < C) :
    (1/Real.sqrt (L*C)) * L = 1/((1/Real.sqrt (L*C)) * C) := by
  have hpos : (0:ℝ) < L*C := by positivity
  have hs : Real.sqrt (L*C) ≠ 0 := by positivity
  have hsq : Real.sqrt (L*C) ^ 2 = L*C := Real.sq_sqrt (le_of_lt hpos)
  field_simp
  linarith [hsq]

theorem parallel_resistance (R1 R2 : ℝ) (h1 : R1 ≠ 0) (h2 : R2 ≠ 0)
    (hs : R1 + R2 ≠ 0) :
    (1/R1 + 1/R2) * (R1*R2/(R1+R2)) = 1 := by
  field_simp <;> ring

theorem thevenin_divider (Vs R1 R2 RL : ℝ)
    (h2 : R2 + RL ≠ 0) (hs : R1 + R2 ≠ 0)
    (hd1 : R1*R2/(R1+R2) + RL ≠ 0) (hd2 : R1 + R2*RL/(R2+RL) ≠ 0) :
    (Vs*R2/(R1+R2)) * RL / (R1*R2/(R1+R2) + RL)
      = Vs * (R2*RL/(R2+RL)) / (R1 + R2*RL/(R2+RL)) := by
  field_simp <;> ring

theorem power_triangle (S phi : ℝ) :
    (S*Real.cos phi)^2 + (S*Real.sin phi)^2 = S^2 := by
  linear_combination S^2 * Real.sin_sq_add_cos_sq phi

theorem college_electrical_engineering_ch01_01 (C G L om : ℂ) :
    L*om*(-C*L*om ^ 2 + Complex.I*G*L*om + 1)
      = Complex.I*L*om*(C*Complex.I*L*om ^ 2 - Complex.I + G*L*om) := by
  linear_combination (-C*L ^ 2*om ^ 3 + L*om) * Complex.I_sq

theorem college_electrical_engineering_ch01_02 (C R om : ℂ) :
    -Complex.I*(C*Complex.I*R*om + 1)
      = C*R*om - Complex.I := by
  linear_combination (-C*R*om) * Complex.I_sq

theorem college_electrical_engineering_ch01_03 (C L R om : ℂ) :
    C*R*om*(C*Complex.I*R*om - C*L*om ^ 2 + 1)
      = C*Complex.I*R*om*(C*Complex.I*L*om ^ 2 + C*R*om - Complex.I) := by
  linear_combination (-C ^ 2*L*R*om ^ 3 + C*R*om) * Complex.I_sq

theorem college_electrical_engineering_ch02_01 (G_p P_nA P_ni : ℝ)
    (h0 : G_p*P_ni ≠ 0)
    (h1 : G_p ≠ 0)
    (h2 : P_ni ≠ 0) :
    (G_p*P_ni + P_nA)/(G_p*P_ni)
      = 1 + P_nA/(G_p*P_ni) := by
  field_simp <;> ring

end Verif.CollegeElectricalEngineering
