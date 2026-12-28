/-
  algorithms -- verification of the steps published at
  https://anglil.github.io/verification/algorithms.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.Algorithms

theorem geom_two (k : ℕ) :
    ∑ i in Finset.range (k+1), 2 ^ i = 2 ^ (k+1) - 1 := by
  induction k with
  | zero => simp
  | succ n ih =>
    rw [Finset.sum_range_succ, ih]
    have h : 1 ≤ 2 ^ (n+1) := Nat.one_le_two_pow
    have h2 : (2:ℕ) ^ (n+2) = 2 ^ (n+1) + 2 ^ (n+1) := by ring
    omega

theorem mergesort_rec_pow (m : ℕ) :
    2 * ((2:ℝ)^m * m) + 2^(m+1) = (2:ℝ)^(m+1) * (m+1) := by
  rw [pow_succ]
  ring

theorem strassen_exponent_lt_three : (7:ℝ) < 2 ^ (3:ℕ) := by
  norm_num

theorem harmonic_ten :
    ∑ j in Finset.range 10, (1 : ℚ)/(j+1) = 7381/2520 := by
  simp [Finset.sum_range_succ]
  norm_num

theorem doubling_total (m : ℕ) :
    ∑ i in Finset.range (m+1), 2 ^ i = 2 * 2 ^ m - 1 := by
  rw [geom_two, pow_succ]
  ring_nf

end Verif.Algorithms
