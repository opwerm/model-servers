# The settings, and where they come from

They are in the code (`pieces.py`), not in flags: another value gives another
answer, and the answer's `build` changes with the code.

| setting | value | from |
|---|---|---|
| model | PP-DocLayoutV4, ONNX, revision `beb3488e0d7f3a3610d5dc9c2277de8fbdf40d1c` | [`PaddlePaddle/PP-DocLayoutV4_onnx`](https://huggingface.co/PaddlePaddle/PP-DocLayoutV4_onnx) |
| input | turned by EXIF, RGB, 800 x 800 bicubic, values / 255 | the model's `inference.yml` |
| score threshold | 0.3 | PaddleX 3.8.0, `configs/pipelines/PaddleOCR-VL-1.8.yaml` |
| non-maximum suppression | on; overlap 0.6 within a class, 0.98 across | that file; PaddleX's code |
| a box inside another | dropped inside chart, display_formula, doc_title, inline_formula, paragraph_title; otherwise both stay | that file (`layout_merge_bboxes_mode`) |
| overlapping boxes | `filter_boxes` of PaddleX | PaddleX 3.8.0 |
| smallest box | more than 2 pixels each way | PaddleX's pipeline |
| grouping | `merge_blocks`, shape `rect`; never grouped: image, header_image, footer_image, chart, seal, table | PaddleX 3.8.0, `paddleocr_vl` |

`--threads` (4) and `--places` (1) set how much of the processor is used, not
what is answered. `--read-timeout` (30 s) is how long a whole request may take
to arrive. The limits are 32 MiB and 52,000,000 pixels.
