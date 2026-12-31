# Adding a model server

A server is one directory (`whisper/` is the model to copy): `Dockerfile`,
`smoke.sh`, `chart/`, `README.md`, `SETTINGS.md`, `LICENSES/`.

1. **Licences, before any code.** For the program, every library it links or
   ships, the base image, the model and its training data's terms: read the
   licence text itself and put it into `LICENSES/`. May each part be
   redistributed in a public image? Anything that is not open source gets a
   clear notice (README, image label, `/licenses`) and a check in the release
   gate. Vendor container images often forbid what you want: check before you
   use one as a base. LGPL and GPL parts: publish their source and the recipe
   with the release.
2. **Pin the model**: a fixed revision and its SHA-256, checked at download and
   again by the smoke test.
3. **Measure the settings** on the target hardware and write them, with the
   date of the build and the data, into `SETTINGS.md`. Settings nobody measured
   are marked as such.
4. **The image**: Debian by digest, user 65532, read-only root, no setuid, a
   `smoke` target and a `source` target. Nothing of a GPU vendor's runs at build
   time on CI, so the server is started only on the target hardware; say in the
   README how.
5. **The chart**: network policy closed by default, no private defaults, probes,
   a values example, and checks in `scripts/test-chart.sh`.
6. **Test against the client.** Run the server's API with the driver that will
   use it, [atoom](https://atoom.id)'s, on the target hardware, before the first
   release.
7. **Wire it up**: a job in `ci.yaml` with its paths, a release tag pattern
   `<name>/v*`, `scripts/lint.sh`, `renovate.json`, the table in the README.

The release gate (`scripts/release-gate.sh`, NVIDIA's files) and
`release.yaml` are written for whisper; `layout/` checks its licence texts in
its smoke test and is released by `release-layout.yaml`; `gigaam/` does the
same, with `release-gigaam.yaml`. Its second image, `gigaam/Dockerfile.cuda`,
holds NVIDIA's files, so it runs the release gate with its own list of licence
texts and is released by `release-gigaam-cuda.yaml`. `gate/` holds no model:
it takes `whisper-server` and NVIDIA's libraries from the released whisper
image, runs the release gate on the result, and is released by
`release-model-gate.yaml`, which checks that whisper release too. After a new
whisper release, set its tag and digest in `gate/Dockerfile`.
