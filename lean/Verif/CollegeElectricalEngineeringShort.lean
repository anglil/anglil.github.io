/-
  college-electrical-engineering-short -- verification of the steps published at
  https://anglil.github.io/verification/college-electrical-engineering-short.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.CollegeElectricalEngineeringShort

theorem rc_step_identity (R C V t : ℝ) (hRC : R*C ≠ 0) :
    R*C * (V * Real.exp (-t/(R*C)) / (R*C)) + V*(1 - Real.exp (-t/(R*C))) = V := by
  rw [← mul_div_assoc, mul_comm (R*C) (V * Real.exp (-t/(R*C))), mul_div_assoc,
      div_self hRC, mul_one]
  ring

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

end Verif.CollegeElectricalEngineeringShort
