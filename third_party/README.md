# What is copied, and from where

## coilson

- Source: https://github.com/iluebbe/coilson, the folder `coilson/`, commit 21ad707. All files are unchanged but `BUILD.bazel`, which got a line that lets the other packages
  here use it.
- Copyright 2026 the coilson authors, Apache-2.0: `coilson/LICENSE` and `coilson/NOTICE`.
- What it is for: reading and writing JSON, with proofs. Every answer of a server and every secret in the state file goes through it, so all of its code was read
  before copying.

## curdle

- Source: https://github.com/oddurs/curdle, commit c8382e6: the folders `spec`, `encoding`, `sha2`, `chacha_poly`, `x25519`, `bigint`, `x509` and `tls13`, without their
  `antt-project.json`. All files are unchanged but the `BUILD.bazel` ones, where the labels name the new place.
- Copyright (c) 2026 Oddur Sigurdsson, MIT: `curdle/LICENSE`.
- What it is for: TLS 1.3 with the check of the server's certificate. The password and the token go through it, so all of its code but the tests was read before copying.
- What it proves is that it never panics and always ends, and laws about parts such as the field arithmetic. That the handshake or the check of a chain of certificates is
  right as a whole is **not** proved. `tests/scenarios.py` tries it with false certificates and a wire that changes bytes.
- What it does not do: ask whether a certificate was revoked; TLS 1.2; any cipher but ChaCha20-Poly1305 and any key exchange but X25519. It still takes RSA keys of 1024 bits, and
  a name in the subject if the certificate has no list of names. Public authorities issue neither. It ignores limits on names that are not marked as critical.
