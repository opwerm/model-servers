# The settings in the image, and what they were measured with

The command in the image: `--language auto`, voice detection on
(`--vad -vt 0.3 -vp 300 -vsd 500`), `-mc 0`, `-t 1`,
`--no-language-probabilities`, `--convert` with `/tmp`,
`--max-decoded-bytes 600000000`.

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

## Files that give only a part

Some Ogg files are several recordings put one after the other (a chained Ogg,
as `cat a.ogg b.ogg` makes). **If the codec, the number of channels or the
sample rate changes on the way, only the first part is read**, and the answer
is 200 with no sign of it. With the same codec, channels and rate the parts are
read one after the other. 1.9.6-r2 does the same. Send such parts as files of
their own.

## The time limit of the decoder

ffmpeg is given 30 minutes of processor time for one file (`-timelimit 1800`);
over that the request is answered 400. Requests are served one after the other,
so a file must not hold the server for ever. Three hours of sound (stereo,
48 kHz) took 30 to 45 s of processor time on an x86 machine, measured on
31 December 2026 with Opus, Vorbis, MP3 and AAC; on the Orin it has not been
measured. The limit does not cover the time of the model.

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

These are numbers of 1.9.6-r2 and of single recordings. The server keeps part of
what a long recording needed. **What a Jetson holds after many files has not
been measured**, with this image or an earlier one, so leave room above the
table.

### What is kept between requests

Measured on 31 December 2026 on an x86 machine, the same whisper.cpp built
**without CUDA**, model `ggml-tiny`, 4 processors, 4 GB. It says nothing about
graphics memory, and the sizes on the Orin are others. Memory of the process
(RSS):

| | glibc's default | `MALLOC_ARENA_MAX=2` (set in the image since r3) |
|---|---|---|
| after 40 different short files | 278 MiB | 160 MiB |
| after many more short files | 308 MiB, flat | 156 MiB, flat |
| highest, during a 29-minute file | 553 to 598 MiB | 543 MiB |
| kept right after it | 326 to 387 MiB | 316 to 330 MiB |
| after further short files | up to 301 MiB | 211 to 224 MiB |

The same file 100 times in a row added nothing: no leak per request was seen.
Memory follows the longest recording sent so far and the number of threads that
have served one. The board has fewer threads than the test machine, so expect a
smaller gain from the setting there.

In the server's source, what grows with the length of a recording is in the
memory of the process: the upload (twice), the samples (about 4 MiB a minute),
and the spectrogram, which is kept for the next request. The buffers on the GPU
are sized by the model and do not grow with the length. That is read from the
source, not measured on a GPU.

To see what a running server holds, read `memory.current`, `memory.events` and
`memory.stat` (`anon`, `file`, `shmem`, `kernel`) in the container's cgroup, and
`/proc/1/smaps_rollup`, before, during and after one long file. The graphics
memory of a process is, on the node, in
`/sys/kernel/debug/nvmap/iovmm/clients` (root).

## The limit on decoded length

`--convert` writes a copy of the upload to `/tmp` as 16 kHz, 16 bit, mono:
about 110 MiB for an hour (computed, not measured). The image sets
`--max-decoded-bytes 600000000`: that copy may be about 5 hours long (half that
with `diarize`, which keeps two channels). A longer recording is answered 413;
nothing of it is transcribed. A file of exactly the limit is read. Without the
flag the server's own default is 1 GiB.

The number is chosen so that a longer recording is answered 413 before the
chart's memory of 2560 MiB runs out. It is computed from the numbers above, not
measured. An upload is held in memory as well, so a large one, as an hours-long
WAV is, needs more than those numbers say.

To take longer recordings, raise together the memory limit,
`--max-decoded-bytes` and `tmpSizeLimit` (`/tmp` holds the upload and the copy,
1536 MiB by default; over that Kubernetes evicts the pod). The flag is given in
the chart's `args`, which replaces all of the image's flags, so copy the others
from the `Dockerfile`.

Give `--max-decoded-bytes` a whole number of bytes above 0, without a unit.
Other text is not refused cleanly: `1e9` is read as 1 and `600MB` as 600, and
a value without digits at its start ends the server.
