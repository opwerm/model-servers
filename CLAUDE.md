# model-servers

Public repository: one directory per model server. No private host names,
addresses, serial numbers, ticket keys or names of private repositories.

- Licences first: see `docs/adding-a-server.md`. NVIDIA's files are never
  stripped or patched, and `scripts/release-gate.sh` must pass.
- Nothing of NVIDIA's is run on a CI machine: the server is started only on the
  target hardware.
- `just lint` needs no builder. Do not run a full build on a shared machine: the
  CUDA compile needs up to 3.9 GB and takes long.
