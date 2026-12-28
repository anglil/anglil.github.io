/-
  college-computer-engineering -- verification of the steps published at
  https://anglil.github.io/verification/college-computer-engineering.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.CollegeComputerEngineering

theorem twos_complement_range (b : ℕ) (hb : b < 256) :
    -128 ≤ (if 128 ≤ b then (b : ℤ) - 256 else b)
    ∧ (if 128 ≤ b then (b : ℤ) - 256 else b) ≤ 127 := by
  constructor <;> split_ifs with h <;> push_cast <;> omega

theorem ieee754_one_bits :
    (0x3F800000 : ℕ) = 127 * 2^23 ∧ (127 : ℤ) - 127 = 0 := by
  constructor <;> norm_num

theorem ascii_anchors :
    '0'.toNat = 48 ∧ 'A'.toNat = 65 ∧ 'a'.toNat = 97 ∧ '~'.toNat = 126 := by
  refine ⟨?_, ?_, ?_, ?_⟩ <;> decide

theorem address_space (n : ℕ) :
    ∑ i in Finset.range n, 2 ^ i = 2 ^ n - 1 := by
  induction n with
  | zero => simp
  | succ m ih =>
    rw [Finset.sum_range_succ, ih]
    have h : 1 ≤ 2 ^ m := Nat.one_le_two_pow
    have h2 : (2:ℕ) ^ (m+1) = 2 ^ m + 2 ^ m := by ring
    omega

theorem little_endian_bytes :
    (0x12345678 : ℕ) % 256 = 0x78 ∧ (0x12345678 : ℕ) / 2^24 = 0x12 := by
  constructor <;> norm_num

end Verif.CollegeComputerEngineering
