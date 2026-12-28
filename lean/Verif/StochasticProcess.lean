/-
  stochastic-process -- verification of the steps published at
  https://anglil.github.io/verification/stochastic-process.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.StochasticProcess

theorem poisson_normalisation (lam : ℝ) :
    Real.exp (-lam) * Real.exp lam = 1 := by
  rw [← Real.exp_add]
  simp

theorem poisson_variance_identity (lam : ℝ) :
    (lam^2 + lam) - lam^2 = lam := by
  ring

theorem exp_memoryless (lam s t : ℝ) :
    Real.exp (-lam*(s+t)) / Real.exp (-lam*s) = Real.exp (-lam*t) := by
  rw [← Real.exp_sub]
  congr 1
  ring

theorem two_state_stationary (a b : ℝ) (hab : a + b ≠ 0) :
    (b/(a+b)) * (1-a) + (a/(a+b)) * b = b/(a+b)
    ∧ (b/(a+b)) * a + (a/(a+b)) * (1-b) = a/(a+b) := by
  constructor <;> field_simp <;> ring

theorem poisson_add_mgf (m1 m2 u : ℝ) :
    Real.exp (m1 * (Real.exp u - 1)) * Real.exp (m2 * (Real.exp u - 1))
      = Real.exp ((m1 + m2) * (Real.exp u - 1)) := by
  rw [← Real.exp_add]
  congr 1
  ring

theorem stochastic_process_index_01 (e tau : ℝ)
    (h0 : e ^ (tau ^ 2) ≠ 0) :
    -4*tau ^ 2/e ^ (tau ^ 2) + 3/e ^ (tau ^ 2)
      = (3 - 4*tau ^ 2)/e ^ (tau ^ 2) := by
  field_simp <;> ring

theorem stochastic_process_index_02 (s : ℝ)
    (h0 : 3 - s ^ 2 ≠ 0)
    (h1 : s ^ 2 - 3 ≠ 0) :
    (8 - s ^ 2)/(3 - s ^ 2)
      = (s ^ 2 - 8)/(s ^ 2 - 3) := by
  field_simp <;> ring

theorem stochastic_process_index_03 (s : ℝ)
    (h0 : s ^ 2 - 3 ≠ 0)
    (h1 : s - Real.sqrt (3) ≠ 0)
    (h2 : s + Real.sqrt (3) ≠ 0)
    (h3 : (s - Real.sqrt (3))*(s + Real.sqrt (3)) ≠ 0) :
    (s ^ 2 - 8)/(s ^ 2 - 3)
      = (s - 2*Real.sqrt (2))*(s + 2*Real.sqrt (2))/((s - Real.sqrt (3))*(s + Real.sqrt (3))) := by
  have r0 : Real.sqrt (2) ^ 2 = 2 :=
    Real.sq_sqrt (by norm_num)
  have r1 : Real.sqrt (3) ^ 2 = 3 :=
    Real.sq_sqrt (by norm_num)
  field_simp
  nlinarith [r0, r1]

end Verif.StochasticProcess
