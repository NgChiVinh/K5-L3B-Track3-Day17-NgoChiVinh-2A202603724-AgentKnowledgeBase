# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Ngô Chí Vĩnh · **MSSV:** 2A202603724 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gpt-5-nano`, `MODEL_FAST=gpt-5-nano`, `LLM_REASONING_EFFORT=minimal`

> Chọn model rẻ nhất: Gemini free tier bị HTTP 429 liên tục nên dùng `gpt-5-nano` (0,05 / 0,40 USD/1M token, giá thật) cho **cả hai tầng**, `reasoning_effort=minimal` (0 token suy nghĩ). Hệ quả: chênh lệch giữa hệ thống chỉ đến từ *ngữ cảnh*, và judge là chính model sinh câu trả lời. Sửa hạ tầng ngoài TODO: slug sai trên Windows (`crawl.read_page`), `encoding="utf-8"` cho I/O, mức sàn `max_tokens` + đếm đúng token suy nghĩ cho model reasoning, retry 429 dài hơn, không cache câu trả lời rỗng. Số liệu tái tạo được bằng các script trong `analysis/`.

## 0. Đọc repo

1. **Công bằng:** mọi hệ thống gọi cùng `llm.chat()` (cùng model, `max_tokens`) và cùng `generate()` + `ANSWER_SYSTEM`; chỉ ngữ cảnh khác. Cache theo hash `(provider:model, system, prompt, max_tokens)`, cache hit cộng lại latency gốc; benchmark `reset_usage()` mỗi câu và loại chi phí judge. **Token thread song song:** `llm.imap` cho mỗi worker một `Usage` thread-local rồi `_merge` (có lock) vào `Usage` của thread cha.
2. **Metadata:** `url, title, section, prev, next, links, symbols` (+ `slug`, `markdown`). `section` → `IN_SECTION`, lọc near-duplicate khác section (4b); `next`/`links` → `NEXT`/`LINKS_TO` (5a) và tool `follow_links` (3); `symbols` → node `sym:`, `MENTIONS`/`MEMBER_OF` (5a), từ đó `RELATED` (5c) và seed GraphRAG (6).
3. **Loại câu** (25): single_hop 13, multi_hop 4, cross_component 3, aggregation 2, unanswerable 2, conflict 1. Dự đoán flat thua ở conflict (q11), cross_component/multi_hop (cần 2–3 trang) và aggregation.

## 1. Khám phá corpus

110 trang, 443.612 ký tự. Số trang/section: timeline-js 24 · timeline-react 21 · examples 13 · features 12 · installing 10 · basics 8 · best-practices 7 · integrations 6 · about 5 · graph-nexus 3 · site 1. Dài nhất `graph-nexus-timeline-js-api` (41.246 ký tự), ngắn nhất `examples-teammessages` (105). **16 cặp gần trùng** (Jaccard shingle-5 ≥ 0,5, khác section), tất cả `timeline-react-*` ↔ `timeline-js-*` (0,52–0,98). Top symbol (số trang): `Chart.load` 12, `Chart.layout` 10, `Chart.foreground` 8, `Graph.neighbours`/`Chart.options`/`Chart.expand`/`Chart.merge` 6; 185/266 symbol chỉ có trên 1 trang; `graph-nexus-api` nhận 37 liên kết.

**Nhận xét:** (1) 16/45 trang Timeline là bản sao React/JS nên top-k dễ bị lấp bởi hai bản của cùng đoạn; (2) một tính năng (PDF, map mode) rải trên trang feature, API, security, upgrading; (3) có mâu thuẫn cố ý (PDF "không phụ thuộc" vs "dùng PDFKit"); (4) độ dài lệch 105 → 41K ký tự, chunk cố định cắt trang API dài thành mảnh mất ngữ cảnh.

## 2. Chunking, BM25, flat RAG

`fixed` 499 chunk (1.200 ký tự); `heading` 808 chunk (trung vị 386). BM25, 23 câu có gold (`analysis/part2_chunking.py`):

| Câu hỏi | Gold page | `fixed`: hạng gold đầu / recall@6 | `heading`: hạng gold đầu / recall@6 |
|---|---|---|---|
| q06 multi_hop | features-self-links, features-graph-centrality | 2 / 1,00 | 1 / 1,00 |
| q09 cross_component | basics-map-mode, basics-combos | 2 / 0,50 | 1 / 0,50 |
| q10 cross_component | features-3d-view, basics-map-mode | 3 / 0,50 | 1 / 0,50 |
| q11 conflict | features-pdf-export, about-security, integrations-third-party-libraries | 2 / 0,67 | 1 / **1,00** |
| q13 single_hop | timeline-js-migration | 2 / 1,00 | 1 / 1,00 |
| q18 multi_hop | about-deprecation-process, installing-upgrading | 2 / 0,50 | 4 / 0,50 |
| **Trung bình 23 câu** | | recall@6 0,92 · MRR 0,86 | recall@6 0,93 · **MRR 0,95** |

`heading` đưa gold lên hạng 1 thường hơn và là cách duy nhất lấy đủ 3 trang q11; ngoại lệ q18 (chunk ngắn đẩy trang deprecation xuống hạng 4). **Breadcrumb** đặt `Title > H2 > H3` vào mọi chunk của section, nên đoạn "None. The writer is built in." vẫn khớp "PDF export dependencies" dù thân đoạn không có các từ đó. **Tokenizer** tách `GraphNexus.webGLSupport()` thành `graphnexus.webglsupport, graphnexus, webglsupport, web, gl, support`, nên khớp cả khi hỏi đúng tên API lẫn khi hỏi bằng lời ("WebGL support").

## 3. Agentic loop

| Câu | Bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| q01 | 1 | `search(question)` → `answer` | đủ |
| q09 (thay cho `follow_links`, xem dưới) | 3 | `search(question)` → `search("map mode open combos…")` → `open_page(graph-nexus-basics-map-mode)` → `answer` | đủ |
| q24 (unanswerable) | 2 | `search(question)` → `search("Nexus commercial license price…")` → lặp lại đúng query | kẹt → "The documentation does not cover this." (1,0) |

25 câu: dừng vì đủ 18, kẹt 6 (đều do lặp lại query cũ), judge chọn `answer` khi chưa đủ 1. **Không có trace `follow_links`:** thử thêm 5 câu (2 câu hỏi thẳng "trang X liên kết tới đâu?"), cả với `gpt-5-mini` làm controller và một biến thể prompt liệt kê số liên kết (đã hoàn tác) — không lần nào model chọn nó, vì `open_page` đã trả markdown chứa sẵn liên kết và `search` top-4 thường trúng trang đích. **Chi phí:** agentic 2,6 lời gọi, 2.740 token, 0,00022 USD, 3,76 s mỗi câu so với flat 1,0 / 1.082 / 0,00008 / 1,42 s; accuracy 74% vs 80% (CI chênh lệch [−6; +20], không ý nghĩa). q08 agentic 0 điểm vì judge trả nội dung không parse được, câu trả lời giống hệt flat (1,0).

## 4. Compiled wiki

- **CONFLICT** (`_lint.md`, `dependencies-security`): *"PDF export is described as built-in with no external dependencies [graph-nexus-features-pdf-export] vs PDF export uses PDFKit and can also use SVG-to-PDFKit [graph-nexus-integrations-third-party-libraries]."* **Đúng trên trang gốc:** `features-pdf-export.md:20` "None. The PDF writer is built into Nexus…"; `integrations-third-party-libraries.md:25` "PDF export uses PDFKit…"; `about-security.md:27` "requires importing PDFKit…"; `installing-upgrading.md:74` "pdfkit.standalone.js … Required for PDF export".
- **Nhiễu:** 31 dòng CONFLICT / 14 chủ đề, chỉ 2 dòng là mâu thuẫn PDF thật (dòng `getting-started` còn trích sai nguồn). Còn lại là dương tính giả: hai vế giống nhau, dòng tự ghi "no direct conflict", gộp nhầm alpha (không dùng production) với beta (được dùng).
- **Lỗi đã sửa:** lần biên dịch đầu, 2 trang (`build-typescript`, `versions-upgrading`) rỗng do chạm `max_tokens` và chuỗi rỗng bị cache; đã tăng giới hạn, thử lại khi rỗng; mọi trang hiện có ≥ 12 trích dẫn `[slug]`.
- **Chi phí index:** 132 lời gọi (110 ghi chú + 22 biên dịch), 212.467 / 55.427 token, 415 s, **0,0328 USD**.

## 5. Knowledge graph

1.289 node, 4.113 cạnh (deterministic 1.242 · llm 962 · derived 1.909); bản `--no-llm` 398 / 1.398.

| Lớp | Node | Cạnh |
|---|---|---|
| deterministic | Page 110, Section 11, Symbol 266, Object 11 | MENTIONS 434, LINKS_TO 347, MEMBER_OF 256, IN_SECTION 110, NEXT 95 |
| llm | Value 260, Feature 256, Option 175, Method 63, Event 51, Library 49, Mode 19, Component 18 | REQUIRES 389, CONFIGURED_BY 190, DEFAULT_IS 142, PART_OF 142, ALTERNATIVE_TO 40, REPLACED_BY 39, INCOMPATIBLE_WITH 11, IGNORES 9 |
| derived | — | MENTIONED_IN 1.299, RELATED 610 |

- **Triple bị loại** (1.154 thô): sai ontology **1,1%**, sai evidence **12,9%** (phần lớn là bỏ trống evidence), hỏng 2,6%; giữ 83,4%. Chi phí: 110 lời gọi, 116.859 / 80.164 token, **0,0379 USD**.
- **Hữu ích:** `PDF Export -[REQUIRES]-> PDFKit` + `PDF Export -[DEFAULT_IS]-> PDF writer is built into Nexus` (hai vế q11 trên cùng một node); `HTML5 Canvas -[ALTERNATIVE_TO]-> WebGL`; `Foregrounding open combos -[REQUIRES]-> foregroundOpenCombos option`.
- **Sai lọt lưới:** `Obfuscation Requirements -[REQUIRES]-> path renaming`, evidence *"does not require obfuscation, bundle-size padding, path renaming"*: phủ định bị đảo. Lọt vì `evidence_ok` chỉ kiểm tra trích dẫn *có trên trang*, không kiểm tra nó *ủng hộ* quan hệ.

## 6. GraphRAG

- **q11:** seed `ent:pdf export` (+ nhiễu `ent:library`, `ent:nexus`, `ent:party`) + 3 trang BM25 → subgraph **218 node / 393 cạnh, 51 trang, đủ 3 trang gold**. Top-6 flat cũng có đủ 3 trang gold. Graph thêm fact `REQUIRES PDFKit` và `DEFAULT_IS built in` có nguồn, nhưng câu trả lời vẫn chọn một vế ("Yes… requires PDFKit", 0,5), giống flat.
- **Bỏ hub cut-off:** 417 node / 804 cạnh, **100/110 trang**, vì đi xuyên hub `page:graph-nexus-api`, `ent:chart`, `ent:timeline`. Ngữ cảnh vẫn ~2,65K token (bị chặn bởi `MAX_FACTS`/`MAX_PAGES`) nhưng lẫn trang không liên quan (`timeline-react-api`); câu trả lời nêu cả hai vế nhưng "hoà giải" thay vì gọi tên mâu thuẫn.
- **Lưu ý:** `pages` của graph gồm cả trang nguồn của fact LLM (15 trang/câu so với flat 3,6), nên recall graph/hybrid bị thổi phồng.

## 7. Benchmark

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 42% | 0% | 2.23 | 1.0 | 51 / 119 | 0.0000 | 0 |
| flat | 80% | 93% | 1.42 | 1.0 | 999 / 83 | 0.0001 | 0 |
| agentic | 74% | 94% | 3.76 | 2.6 | 2498 / 243 | 0.0002 | 0 |
| wiki | 54% | 94% | 1.84 | 1.0 | 2432 / 87 | 0.0002 | 0 |
| graph | 78% | 92% | 1.51 | 1.0 | 2725 / 90 | 0.0002 | 0 |
| hybrid | 80% | 98% | 1.54 | 1.0 | 2797 / 87 | 0.0002 | 0 |
| global (bonus) | 36% | 68% | 27.95 | 20.0 | 22055 / 1536 | 0.0017 | 0 |

| type | flat | agentic | wiki | graph | hybrid | global |
|---|---|---|---|---|---|---|
| single_hop (13) | **85%** | 73% | 58% | 81% | **85%** | 31% |
| multi_hop (4) | 62% | 62% | 25% | 62% | **75%** | 25% |
| cross_component (3) | 83% | **100%** | 67% | **100%** | 67% | 33% |
| aggregation (2) | **75%** | 50% | 25% | 50% | **75%** | 50% |
| conflict (1) / unanswerable (2) | 50% / 100% | 50% / 100% | 50% / 100% | 50% / 100% | 50% / 100% | 50% / 75% |

1. **Thắng theo loại.** single_hop: flat = hybrid, vì câu hỏi gọi đích danh API nên BM25 + breadcrumb đủ. multi_hop: hybrid, nhờ q18 (1,0 vs flat 0,5; cần cả `about-deprecation-process` lẫn `installing-upgrading`, flat chỉ có 1/2). cross_component: agentic và graph — q10 graph nối 3D view với trang map mode ("map mode is always 2D…", 1,0); q09 agentic `open_page(map-mode)` lấy được "open combos are closed…". conflict: không hệ thống nào gọi tên mâu thuẫn q11. Wiki thấp nhất trong 6 hệ thống chính (54%): biên dịch làm rơi tên API — q01/q02 trả lời "the exact API knob is not detailed" trong khi gốc ghi `GraphNexus.webGLSupport()` / `GraphNexus.mode("canvas")`.
2. **Recall không giải thích được accuracy.** Recall 92–98% nhưng accuracy 54–80%; recall = 1 mà < 1 điểm: flat 7 câu, graph 9, wiki 15 (wiki recall 94% nhưng accuracy thấp nhất vì "trang" là slug trích trong bài tổng hợp). q11: flat/graph có đủ 3 trang gold vẫn chọn một vế.
3. **Hoà vốn.** Chi phí/câu: flat 0,00008, wiki 0,00016, graph 0,00017, hybrid 0,00018, agentic 0,00022 USD. Wiki/graph có ngữ cảnh lớn hơn flat (2,5–2,9K vs 1,1K token) nên **không bao giờ hoà vốn so với flat**. So với agentic: wiki sau 0,0328 / (0,00022 − 0,00016) ≈ **494 câu**, graph sau 0,0379 / (0,00022 − 0,00017) ≈ **752 câu**.
4. **Kiểm tra tay 5 câu** (`out/judge_spotcheck.md`): đồng ý **3/5** — q06-wiki (0), q12-graph (0,5), q16-wiki (1). Sai: q14-graph judge 1, đúng ra 0,5 (tự mâu thuẫn, trích slug không tồn tại); q13-flat judge 0, đúng ra 1 (đủ mọi ý). Thêm: q18 flat/agentic cùng nội dung nhưng 0,5 vs 1,0; global q21 trả lời "does not cover" vẫn được 1. Thiên lệch khi judge cùng model: tự ưu tiên văn phong của mình (Panickssery 2024), ưu tiên câu dài, nhiều trích dẫn (Zheng 2023); với model nhỏ, nhiễu chấm lớn hơn cả thiên lệch.
5. **Bootstrap** (1.000 lần, ghép cặp): có ý nghĩa — mọi hệ thống > closed_book; flat/agentic/graph/hybrid > wiki (+20…+26 điểm); flat > global (+44, [+28; +60]). **Không ý nghĩa:** flat vs graph (+2, [−10; +12]), flat vs hybrid (0, [−8; +8]), flat vs agentic (+6, [−6; +20]). Nhóm multi_hop + cross_component + conflict: graph 75% vs flat 69% (+6 < 15, không đạt bonus "graph thắng").

**Giới hạn:** 25 câu, một lần chạy; output không tất định — biên dịch wiki hai lần cho 64% rồi 54% (11/25 câu đổi điểm), nên chênh ≤ 10 điểm không đáng tin. Judge yếu (sai 2/5 câu kiểm tra tay, 2/175 lần không parse được). Tổng chi phí thực tế cả bài < 0,2 USD (1.342 lời gọi trong cache, gồm index, benchmark, judge và các thử nghiệm phụ).

## Bonus — Global summaries (community reports)

`kb/global_rag.py`: Louvain (`resolution=1.5`, `seed=17`) trên đồ thị ngữ nghĩa (page + entity; cạnh llm, MENTIONS, MENTIONED_IN, RELATED, LINKS_TO) → **19 cộng đồng** (21…1 trang); mỗi cộng đồng một báo cáo (tiêu đề, tổng quan, ≤ 15 phát hiện có `[slug]`). Truy vấn kiểu Global search của Microsoft GraphRAG: *map* mỗi báo cáo → điểm hữu ích 0–100 + các ý; *reduce* các ý điểm cao nhất (≤ 9K ký tự) → cùng `generate()`. Index: 19 lời gọi, 32.820 / 18.681 token, **0,0091 USD**.

**Trên 2 câu aggregation:** global 50% (flat, hybrid 75%). q07: trả đúng betweenness (dùng hướng) và eigencentrality (bỏ qua hướng) nhưng thiếu PageRank, vì báo cáo cộng đồng `c04` không giữ PageRank (judge cho 0, đúng ra 0,5). q21: "The documentation does not cover this.", vì danh sách ngôn ngữ WebGL đã bị bỏ ngay từ bước ghi chú trang (0 lần "Bengali" trong `page_notes.json`) (judge cho 1, đúng ra 0). Trên cả 25 câu: 36%, từ chối trả lời 11/25, 20 lời gọi và ~22K token mỗi câu (gấp 21 lần flat). **Kết luận:** trên corpus 110 trang với câu hỏi "aggregation" thực chất là liệt kê trong 1–2 trang, chuỗi nén ghi chú → báo cáo cộng đồng làm mất đúng các danh sách cần trả lời. Global search hợp với câu hỏi chủ đề/xu hướng toàn corpus, không hợp với liệt kê chính xác.

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **flat RAG trên heading chunks (BM25 + breadcrumb)** làm mặc định, và chạy **biên dịch wiki định kỳ chỉ để lint mâu thuẫn** cho người viết tài liệu."*

Flat đạt 80% với 1 lời gọi, 1,1K token, 0,00008 USD/câu, và không hệ thống nào hơn nó có ý nghĩa thống kê (graph −2, hybrid 0, agentic −6 điểm). Graph/hybrid chỉ nhỉnh ở multi_hop/cross_component (q10, q18) nhưng tốn ~2,5 lần token và không bao giờ hoà vốn so với flat. Wiki và global summaries nén mất chi tiết (tên API, danh sách) nên kém làm nguồn trả lời. Tuy vậy, bước biên dịch wiki cả hai lần đều bắt được mâu thuẫn PDF, nên giá trị của nó là sửa tài liệu tận gốc. Nếu corpus lớn hơn hoặc dùng model mạnh hơn, tôi sẽ đo lại hybrid (nhiều câu, nhiều lần chạy) trước khi đổi.
