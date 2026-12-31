# Security

- **A bug in a server or a library** (whisper.cpp, FFmpeg): report it to that
  project, so it is fixed there. We build FFmpeg unchanged and whisper.cpp with
  two small patches (`whisper/require-gpu.patch`, `whisper/uploads.patch`); a
  bug in a patch is ours.
- **A problem in this repository** (recipe, image, chart, release): use "Report a
  vulnerability" under the Security tab. Please do not open a public issue for it.
- **Use of NVIDIA's files against their terms** (see `whisper/LICENSES/NVIDIA.md`):
  report it the same way.

The servers have no login and read audio from whoever connects. Keep the chart's
network policy closed to all but their clients.
