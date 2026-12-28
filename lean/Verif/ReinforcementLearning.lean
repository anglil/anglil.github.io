/-
  reinforcement-learning -- verification of the steps published at
  https://anglil.github.io/verification/reinforcement-learning.html

  Every theorem below is the proof shown on that page, character for
  character. The page is generated from the same string this file is.
-/
import Mathlib

set_option maxHeartbeats 1000000
set_option linter.unusedVariables false
set_option linter.unusedSectionVars false

namespace Verif.ReinforcementLearning

theorem discounted_geom_finite (g : ℝ) (hg : g ≠ 1) (n : ℕ) :
    ∑ i in Finset.range n, g ^ i = (g ^ n - 1) / (g - 1) :=
  geom_sum_eq hg n

theorem policy_eval_two_state :
    (20:ℚ)/11 = 1 + (9/10) * ((1/2) * ((20:ℚ)/11) + (1/2) * 0)
    ∧ (0:ℚ) = 0 + (9/10) * (0 * ((20:ℚ)/11) + 1 * 0) := by
  constructor <;> norm_num

theorem bellman_contraction_scalar (g x : ℝ) (hg : 0 ≤ g) :
    |g * x| ≤ g * |x| := by
  rw [abs_mul, abs_of_nonneg hg]

theorem contraction_fixed_point_unique {X : Type*} [MetricSpace X]
    (T : X → X) (g : ℝ) (h1 : g < 1)
    (hT : ∀ u v, dist (T u) (T v) ≤ g * dist u v)
    (u v : X) (hu : T u = u) (hv : T v = v) : u = v := by
  have h := hT u v
  rw [hu, hv] at h
  have hd : (0:ℝ) ≤ dist u v := dist_nonneg
  have hz : dist u v = 0 := by nlinarith
  exact dist_eq_zero.mp hz

end Verif.ReinforcementLearning
