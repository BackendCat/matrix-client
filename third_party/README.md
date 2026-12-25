# What is copied, and from where

## coilson

- Source: https://github.com/iluebbe/coilson, the folder `coilson/`, commit 21ad707. All files are unchanged but `BUILD.bazel`, which got a line that lets the other packages
  here use it.
- Copyright 2026 the coilson authors, Apache-2.0: `coilson/LICENSE` and `coilson/NOTICE`.
- What it is for: reading and writing JSON, with proofs. Every answer of a server and every secret in the state file goes through it, so all of its code was read
  before copying.
