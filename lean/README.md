# Lean verification

The Lean 4 proofs published on <https://anglil.github.io/verification/>,
as a buildable Lake project, so the claim that they compile is a fact a
reader can re-run rather than a promise.

`.github/workflows/lean.yml` pins the toolchain to whatever Mathlib
master currently uses, fetches the Mathlib build cache and runs
`lake build`. One file per textbook, so a failure in one book does not
hide the state of the others.

These files are generated. The generator takes the same strings the
verification pages render, so a proof cannot be adjusted here and left
stale on the site.
