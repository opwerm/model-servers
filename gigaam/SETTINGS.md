# The settings, and where they come from

Those that change an answer are in the code, and the answer's `build` changes
with the code.

| setting | value | from |
|---|---|---|
| engine | transcribe.cpp 0.6.0, commit `fcdf11ce393741db1bf7a84c9d3b6d74c6684866`, processor only | built in the Dockerfile |
| model | GigaAM Multilingual v2 e2e RNNT, Q8_0, revision `900498822f139362454a97a487a9e9778ca57b01` | [`handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf`](https://huggingface.co/handy-computer/gigaam-multilingual-v2-e2e-rnnt-gguf); its card gives nearly the same word error rate for Q8_0 as for F16, at half the size |
| decoding | greedy, the engine's own | the engine |
| language | the model's, from the sound; a `language` field is passed on when the model has that code | the engine's gigaam code |
| voice detection | Silero VAD 6.2.0, threshold 0.5 (the default), silence of 300 ms ends a stretch, 200 ms kept around it | set here; not tuned on real recordings |
| longest piece | 24 s | the engine encodes at most 25 s in one window (`k_safe_audio_ms` in `src/arch/gigaam/model.cpp`); above that it would use overlapping windows of its own |
| stretches joined | when at most 1 s apart and together at most 24 s | set here, not tuned |
| detector's block | 600 s, the last 30 s looked at again | bounds the memory of a long recording |
| read again in parts | a piece longer than 4 s with fewer than 3 characters for each second; cut at the quietest 100 ms of its middle third; the reading of a part that is nothing but one word, 8 times or more, is dropped | set here; speech has far more characters; see below |
| order of the readings | every piece once, then the thin ones, the emptiest first; these stop 10 s (a tenth of the time, if less) before `--max-work-seconds` | set here |
| decoder | FFmpeg 8.1.4, one protocol (`file`), no lists, the reader chosen by the first bytes | as whisper-server's, plus MP4 and WebM |

`--threads` (4) sets how much of the processor is used; it is part of `build`.

The engine chooses its code for the processor it runs on. Another kind of
processor can give a slightly different answer, and then has another `build`.

## On CUDA (`gigaam-server-cuda`)

Everything above holds but for the engine: the same commit, built in
[`Dockerfile.cuda`](Dockerfile.cuda) with `TRANSCRIBE_CUDA=ON` for compute
capability 8.7, and with `TRANSCRIBE_GGML_BACKEND_DL=OFF`, so that without the
node's driver nothing loads (as a module, ggml would leave CUDA out in silence).
The encoder is on the graphics chip; the voice detector, the sound's features
and the decoder are on the processor.

**Not measured with this image yet.** A trial build with the same engine, on a
Jetson Orin NX, 2026-12-31: 4.4 s for one minute of speech, at most 1.6 GB for
the container, one processor core busy (only the encoder is on the graphics
chip). The memory limit is 2 GiB. Not measured: together with another model
loaded.

## Speech that the model does not give back

For some windows of 12 to 24 s of speech the model answers only "blank": no
text at all, or a part of it. Seen at the engine's pinned commit: the decoder
has no limit that stops it early and the features are not normalised over the
window; a cut of 0.1 s at the start, faint noise or another loudness can bring
all words back. So it is the model's, or the engine's reading of it. The guard
is the reading again in parts.

Measured, so that nobody searches again: the F16 weights fail on 4 of the same
6 windows as Q8_0; the thread count and the processor's code (AVX-512 or AVX2)
change nothing; the original PyTorch model was not compared.

2026-12-30, the machine below, speech made by espeak-ng without any pause,
words of the text found in the answer:

| recording | without the guard | with it |
|---|---|---|
| 549 s | 1414 of 1826 (77.4 %), 96 s | 1788 of 1826 (97.9 %), 122 s |
| 283 s (the smoke test's) | 707 of 937 (75.5 %), 47 s | 917 of 937 (97.9 %), 54 s |

### Read speech of people

2026-12-30, the same machine (busy with other work, so the times are rough),
4 processors: [FLEURS](https://huggingface.co/datasets/google/fleurs) by Google,
licence CC BY 4.0, revision `70bb2e84b976b7e960aa89f1c648e09c59f894dd`, the dev
split, one clip for each sentence, in the order of its table, joined until the
recording without pauses reaches 300 s. "As read" keeps the clips whole; "pauses
cut" takes out every stretch of 100 ms or more that is 35 dB under the loud
parts of its clip, but for 30 ms at each side. Words: letters only, lower case,
"ё" as "е", in the order of the text. The recordings are not kept here.

| recording | without the guard | with it |
|---|---|---|
| English, as read, 337 s | 548 of 728 (75.3 %), 26 s unread, 49 s | 600 (82.4 %), 0 s unread, 47 s |
| English, pauses cut, 314 s | 564 of 728 (77.5 %), 9 s unread, 41 s | 585 (80.4 %), 0 s unread, 46 s |
| German, as read, 356 s | 557 of 588 (94.7 %), 39 s | 557 (94.7 %), 38 s |
| German, pauses cut, 305 s | 559 of 588 (95.1 %), 38 s | 559 (95.1 %), 46 s |
| Russian, as read, 368 s | 576 of 597 (96.5 %), 45 s | 576 (96.5 %), 48 s |
| Russian, pauses cut, 306 s | 520 of 597 (87.1 %), 47 s | 520 (87.1 %), 45 s |

So it happens with people too (the English recording as read had 26 s with no
text), and the guard brings part of it back. It acts only on a piece that reads
thin: words that a piece of usual length leaves out are not seen. The Russian
loss with the pauses cut is of that kind, or the cutting itself harmed the
sound; this was not told apart.

Joining less was measured too (17 016 words of read speech: FLEURS, CC BY 4.0,
in five languages; speakers of VoxPopuli, CC0, and MLS, CC BY 4.0): joining
only up to 8 s gave +0.19 % of words right minus words added (+0.17 % with the
loudness of each piece levelled) and was worse for single speakers, so it stays
as it is.

## Measured, on one machine only

2026-12-30, AMD Ryzen 9 9955HX (amd64), the container limited to 4 processors,
`--threads 4`, speech made by espeak-ng with pauses. **Not measured on arm64 or
any other processor.**

| what | value |
|---|---|
| ready after start | under 3 s, with the files in the page cache |
| 120 s recording | 12 s |
| 1200 s recording | 130 to 150 s in two runs (8 to 9 times faster than the recording) |
| resident memory, largest | 970 MiB (the model's pages among them), the same order for 120 s and 1200 s |

At that speed the first reading of two hours, the longest recording by default,
takes about a quarter of an hour. Speech that needs second readings (see above)
can need 3 to 4 times as much; they use what is left of `--max-work-seconds`, so
in the worst case the answer comes after 30 minutes, with what was not reached
in `unread` or left thin. A slower processor reaches less.

The chart asks for 1.5 GiB and allows 2 GiB: the memory above, a request of up
to 32 MiB held while it is read, and room to spare.
