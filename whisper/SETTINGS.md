# The settings in the image, and what they were measured with

The command in the image: `--language auto`, voice detection on
(`--vad -vt 0.3 -vp 300 -vsd 500`), `-mc 0`, `-t 1`,
`--no-language-probabilities`, `--convert` with `/tmp`.

| setting | why |
|---|---|
| large-v3-turbo, q5_0 | about 1.5 GB of memory on the Orin |
| `-mc 0` | without it long English audio looped (word error rate 63 to 66 %) |
| voice detection | without it the model invents text in silence |
| `-t 1` | as fast as 4 threads; the GPU does the work |

## Measurements

On a Jetson Orin Nano 8 GB (JetPack 7.2, CUDA 13.2), **with an earlier build of
the same whisper.cpp 1.9.6 on an Ubuntu base. Word error rates of this Debian
image have not been measured.** A short clip took 1.8 to 1.9 s, 60 s of audio
4.2 to 5.1 s. Word error rate in %, on the FLEURS development set (CC BY 4.0):

| language | short clips | 60 s | 300 s |
|---|---|---|---|
| ru | 3.2 | 0.0 | 3.9 |
| en | 6.0 | 5.3 | 4.8 |
| nl | 7.9 | 9.8 | 8.8 |

Two requests at once are served one after the other.

## This image: speed and memory

Chart 1.9.6-r2 on the same kind of board, 26 December 2026: 30 s of Dutch took
2.2 s. Memory of the server, without the page cache:

| recordings | memory |
|---|---|
| short | 1190 MiB |
| one hour | 1400 MiB |
| each further hour | about 220 MiB more |

The chart's limit of 2560 MiB is enough for these. Count this in before you set
a lower limit, or send recordings of several hours.

**Raise `tmpSizeLimit` for recordings over an hour.** `--convert` writes a copy
to `/tmp` as 16 kHz, 16 bit, mono: about 110 MiB for an hour, beside the upload
itself. That is computed, not measured. Over the limit (128 MiB by default)
Kubernetes evicts the pod.
