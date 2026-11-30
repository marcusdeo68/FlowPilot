# Vendored axe-core (test-only)

- Version: axe-core 4.14.1 (unmodified `axe.min.js` and `LICENSE`)
- Source: https://registry.npmjs.org/axe-core/-/axe-core-4.14.1.tgz
- npm integrity: `sha512-FHfa+lmNjQZfJz1q8wKqIDwC6DExcHt/pkjNQb09a3NPjCKg2rhu5qb2S4r76ASyFNNtuFooJpZe37OgudVGtQ==`
- `axe.min.js` SHA-256: `29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c`
- License: MPL-2.0 (see `LICENSE`)

Used only by `tests/test_mobile_accessibility_browser.py`, which checks the
SHA-256 before injecting it into the test browser. It is never served by the
app. `.gitattributes` marks this folder `-text` so line endings cannot change
the hash.

To update: `npm pack axe-core@<version>`, verify the tarball's sha512 against
`npm view axe-core@<version> dist.integrity`, copy `package/axe.min.js` and
`package/LICENSE`, and update the version, hashes, and `AXE_SHA256` constant.
