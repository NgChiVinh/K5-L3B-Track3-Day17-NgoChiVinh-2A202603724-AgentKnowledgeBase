# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Ngô Chí Vĩnh · **MSSV:** 2A202603724 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gpt-5-nano`, `MODEL_FAST=gpt-5-nano`, `LLM_REASONING_EFFORT=minimal`

> Ghi chú cấu hình: mục tiêu là chi phí thấp nhất. Thử Gemini free tier trước (`gemini-3-flash-preview`, rồi `gemini-3.5-flash-lite`) nhưng bị HTTP 429 liên tục (~3–5 lời gọi/phút), nên chuyển sang OpenAI `gpt-5-nano` (0,05 / 0,40 USD mỗi 1M token vào / ra) với `reasoning_effort=minimal` (đo được 0 token suy nghĩ; ở mức `low` một lần trích triple tốn 1.728 token suy nghĩ). **Hai tầng dùng cùng một model**, nên phần so sánh strong/fast suy biến: mọi chênh lệch giữa các hệ thống đến từ *ngữ cảnh*, và judge cũng là chính model sinh câu trả lời.
>
> Sửa hạ tầng (không phải TODO): `crawl.read_page` lấy slug sai trên Windows (tách theo `/`); `llm._openai` thêm mức sàn `max_tokens` như nhánh Anthropic, tính token ra = `total − prompt` (Gemini không đưa token suy nghĩ vào `completion_tokens`), và tuỳ chọn `LLM_REASONING_EFFORT`; retry 429 chờ lâu hơn và latency chỉ đo lần gọi thành công; không cache câu trả lời rỗng; thêm `encoding="utf-8"` cho mọi I/O tệp.

## 0. Đọc repo (mục 0.1)

1. **Công bằng:** mọi hệ thống đi qua cùng một `llm.chat()` (cùng client, cùng model, cùng `max_tokens`), và cùng `flat_rag.generate()` + `ANSWER_SYSTEM` để sinh câu trả lời — chỉ *ngữ cảnh* khác nhau. Cache theo hash `(provider:model, system, prompt, max_tokens)`; cache hit vẫn cộng lại latency gốc nên chạy lại không làm hệ thống "nhanh" giả. Benchmark `reset_usage()` trước mỗi câu và loại chi phí judge ra khỏi số liệu hệ thống. **Token của thread song song:** `llm.imap` cho mỗi worker một `Usage` riêng (thread-local), khi xong thì `_merge` cộng vào `Usage` của thread cha (có lock) — nên chi phí index (`compile_wiki`, `graph_build`) chạy song song vẫn được tính đủ.
2. **Metadata** của một trang (`data/raw/*.md`, phần front-matter): `url`, `title`, `section`, `prev`, `next`, `links`, `symbols` (+ `slug` lấy từ tên tệp, `markdown` là thân trang). `section` → cạnh `IN_SECTION` và lọc near-duplicate khác section (Part 4b); `next` → cạnh `NEXT` (Part 5a) và tool `follow_links` (Part 3); `links` → cạnh `LINKS_TO` (Part 5a), `follow_links` (Part 3); `symbols` → node `sym:` + cạnh `MENTIONS`/`MEMBER_OF` (Part 5a), từ đó suy ra `RELATED` (5c) và seed GraphRAG (Part 6).
3. **Loại câu hỏi** (25): single_hop 13, multi_hop 4, cross_component 3, aggregation 2, unanswerable 2, conflict 1. Dự đoán trước khi chạy: flat RAG sẽ thua ở **conflict** (q11: top-k dễ chỉ chứa một phía), **cross_component / multi_hop** (thông tin nằm ở 2–3 trang, top-6 chunk có thể chỉ phủ một trang) và **aggregation** (cần gom nhiều trang).

## 1. Khám phá corpus

110 trang, 443.612 ký tự (~110K token).

| Section | Số trang | Độ dài TB (ký tự) |
|---|---|---|
| timeline-js | 24 | 4.095 |
| timeline-react | 21 | 4.047 |
| examples | 13 | 574 |
| features | 12 | 5.374 |
| installing | 10 | 3.906 |
| basics | 8 | 6.244 |
| best-practices | 7 | 3.965 |
| integrations | 6 | 3.240 |
| about | 5 | 2.660 |
| graph-nexus | 3 | 11.706 |
| site | 1 | 3.759 |

Trang dài nhất / ngắn nhất: `graph-nexus-timeline-js-api` (41.246 ký tự) / `examples-teammessages` (105 ký tự). · Số cặp gần trùng (Jaccard shingle 5 từ ≥ 0,5, khác section): **16**, tất cả là `timeline-react-*` → `timeline-js-*` (Jaccard 0,52–0,98; `handling-time` 0,98, `time-zones` 0,97). · Top symbol (số trang): `Chart.load` 12, `Chart.layout` 10, `Chart.foreground` 8, `Graph.neighbours` / `Chart.options` / `Chart.expand` / `Chart.merge` / `Chart.setProperties` 6. 266 symbol, 185 symbol chỉ xuất hiện trên 1 trang. Trang được liên kết nhiều nhất: `graph-nexus-api` (37 liên kết đến).

Nhận xét: (1) **Trùng lặp lớn** — 16/45 trang Timeline là bản sao gần như nguyên văn giữa React và JS, nên top-k chunk dễ bị lấp bởi hai bản của cùng một đoạn, đẩy trang thứ hai cần thiết ra ngoài. (2) **Thông tin rải nhiều trang** — một tính năng (map mode, PDF export) được nhắc ở trang feature, trang API, trang security/upgrading; câu cross_component cần ≥ 2 trang. (3) **Mâu thuẫn có chủ đích** — trang PDF Export nói "không phụ thuộc", các trang Security/Third-party nói dùng PDFKit; retrieval theo chunk thường chỉ lấy một phía. (4) Độ dài lệch mạnh (105 → 41K ký tự) nên chunk cố định cắt trang API dài thành nhiều mảnh vô ngữ cảnh.

## 2. Chunking, BM25, flat RAG

`fixed` (cửa sổ 1.200 ký tự, chồng 200): 499 chunk, trung vị 1.200 ký tự. `heading`: 808 chunk, trung vị 386 ký tự (tối đa 3.578 do một khối code không được cắt). Đo trên **23 câu có gold** (BM25, k = 6; `analysis/part2_chunking.py`):

| Chỉ số | `fixed` | `heading` |
|---|---|---|
| recall@3 trang gold | 0,88 | 0,90 |
| recall@6 trang gold | 0,92 | 0,93 |
| MRR (hạng chunk gold đầu tiên) | 0,86 | **0,95** |

| Câu hỏi | Gold page | `fixed`: hạng gold đầu / recall@6 | `heading`: hạng gold đầu / recall@6 |
|---|---|---|---|
| q06 (multi_hop) | features-self-links, features-graph-centrality | 2 / 1,00 | 1 / 1,00 |
| q09 (cross_component) | basics-map-mode, basics-combos | 2 / 0,50 | 1 / 0,50 |
| q10 (cross_component) | features-3d-view, basics-map-mode | 3 / 0,50 | 1 / 0,50 |
| q11 (conflict) | features-pdf-export, about-security, integrations-third-party-libraries | 2 / 0,67 | 1 / **1,00** |
| q13 (single_hop) | timeline-js-migration | 2 / 1,00 | 1 / 1,00 |
| q18 (multi_hop) | about-deprecation-process, installing-upgrading | 2 / 0,50 | 4 / 0,50 |

`heading` đưa trang gold lên hạng 1 nhiều hơn (MRR 0,95 vs 0,86) và là chiến lược duy nhất lấy đủ cả 3 trang của q11; ở top-6 hai cách gần ngang nhau vì corpus nhỏ và câu hỏi gọi đích danh API. Ngoại lệ q18: chunk heading ngắn khiến trang deprecation tụt xuống hạng 4.

**Vì sao breadcrumb giúp BM25:** chunk heading mang `Title > H2 > H3` ở đầu, nên những từ khoá chỉ nằm ở tiêu đề (vd. "PDF Export > Dependencies") được tính vào tf của *mọi* chunk thuộc section đó — một đoạn "None. The writer is built in." vốn không có từ "PDF" hay "dependency" vẫn khớp truy vấn. Chunk ngắn hơn cũng làm chuẩn hoá độ dài (`b = 0,75`) thưởng cho đoạn tập trung. **Tokenizer tách `camelCase`/`dotted.names`:** câu hỏi viết "WebGL support" còn tài liệu viết `GraphNexus.webGLSupport()`; tách thành `graphnexus.webglsupport, graphnexus, webglsupport, web, gl, support` giúp khớp cả khi người hỏi gõ đúng tên API lẫn khi diễn đạt bằng lời.

## 3. Agentic loop

Trace lấy bằng `analysis/part3_traces.py` (đọc lại từ cache của benchmark).

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| q01 (dừng ngay bước 1) | 1 | `search(question)` → judge: sufficient → `answer` | đủ ngữ cảnh |
| q09 (cần thêm trang; **không câu nào dùng `follow_links`**, xem dưới) | 3 | `search(question)` → `search("Graph Nexus map mode open combos …")` → `open_page(graph-nexus-basics-map-mode)` → `answer` | đủ ngữ cảnh |
| q24 (unanswerable) | 2 | `search(question)` → `search("Nexus commercial license price per developer")` → lặp lại đúng query đó | kẹt (không thêm bằng chứng mới) → "The documentation does not cover this." (điểm 1) |

Trên 25 câu: dừng vì đủ 18, kẹt 6, judge chọn `answer` khi chưa đủ 1; số bước 1/2/3 = 13/9/3. Cả 6 lần "kẹt" đều do judge lặp lại đúng query cũ dù prompt đã liệt kê lịch sử và dặn không lặp — điều kiện dừng "kẹt" là cần thiết để vòng lặp không đốt hết bước.

**Không có trace `follow_links`.** Tôi đã thử thêm 5 câu ngoài bộ benchmark (trong đó 2 câu hỏi thẳng "trang X liên kết tới những trang nào?") với controller `gpt-5-nano`, và lặp lại với `gpt-5-mini` làm controller, cộng một biến thể prompt judge có liệt kê số liên kết của mỗi trang trong evidence (đã hoàn tác vì không đổi được hành vi): **không lần nào model chọn `follow_links`**. Lý do nằm ở thiết kế tool: `open_page` trả về nguyên markdown (đã chứa sẵn các liên kết), còn `search` top-4 thường trúng ngay trang đích, nên `follow_links` (chỉ trả danh sách tiêu đề) không bao giờ là bước rẻ nhất trong mắt controller. Ví dụ với `gpt-5-mini`: *"Which documentation pages does the Map Mode page link to…?"* → `open_page(graph-nexus-basics-map-mode)` → `answer` (2 bước).

**Chi phí so với flat:** 2,6 lời gọi/câu vs 1,0; 2.740 token/câu vs 1.082 (×2,5); 0,00022 vs 0,00008 USD/câu; latency 3,76 s vs 1,42 s. Đổi lại accuracy **74% vs 80%** (bootstrap: flat − agentic = +6 điểm, CI 95% [−6; +20] → không khác biệt có ý nghĩa). Agentic thắng ở q18 (1,0 vs 0,5) và cross_component (100% vs 83%), thua ở q03/q12 (0,5 vs 1,0). q08 agentic bị 0 **không phải do trả lời sai**: câu trả lời giống hệt flat (1,0) nhưng judge trả nội dung không parse được JSON → fallback 0 (nếu chấm lại, agentic lên 78%).

## 4. Compiled wiki

- **Mâu thuẫn PDF được tìm thấy** (`data/wiki/_lint.md`, chủ đề `dependencies-security`, nguyên văn): *"CONFLICT: PDF export is described as built-in with no external dependencies [graph-nexus-features-pdf-export] vs PDF export uses PDFKit and can also use SVG-to-PDFKit [graph-nexus-integrations-third-party-libraries]."* **Kiểm tra trên trang gốc — đúng:** `graph-nexus-features-pdf-export.md` dòng 20: *"None. The PDF writer is built into Nexus, so there is nothing extra to install…"*; `graph-nexus-integrations-third-party-libraries.md` dòng 25: *"PDF export uses PDFKit and can also use SVG-to-PDFKit."*; `graph-nexus-about-security.md` dòng 27: *"Using PDF chart export requires importing PDFKit…"*; `graph-nexus-installing-upgrading.md` dòng 74: `pdfkit.standalone.js … Required for PDF export`.
- **Nhiễu:** 31 dòng `CONFLICT` trên 14 chủ đề, chỉ **2 dòng là mâu thuẫn PDF thật** (`dependencies-security`, `getting-started` — dòng sau trích sai nguồn `graph-nexus-features-graph-centrality` cho vế "no dependency"). Còn lại là dương tính giả của model nhỏ: hai vế giống nhau (`examples`: "PDF export needs no dependency" vs chính nó), dòng tự ghi "no direct conflict" (`3d-view`, `rendering-performance`), hoặc gộp nhầm alpha/beta (`versions-upgrading`: trang gốc nói rõ alpha không dùng production còn beta thì được — không mâu thuẫn). Precision ≈ 2/31.
- **Lỗi đã sửa:** ở lần biên dịch đầu, 2 trang (`build-typescript`, `versions-upgrading`, 55–70 facts) **rỗng**: model chạm `max_tokens=2000` (`finish_reason=length`) và trả chuỗi rỗng, chuỗi rỗng lại bị cache. Đã tăng lên 4.000 token + thử lại một lần khi rỗng + không cache câu trả lời rỗng; biên dịch lại, mọi trang đều có trích nguồn `[slug]` (ít nhất 12 trích dẫn/trang).
- **Near-duplicate:** 16 trang `timeline-react-*` → `timeline-js-*` bị loại khỏi tập facts.
- **Chi phí index wiki** (`out/index_costs.json`): **132 lời gọi** (110 ghi chú + 22 biên dịch), **212.467 token vào / 55.427 token ra**, 415,5 s LLM, **0,0328 USD**.

## 5. Knowledge graph

Đồ thị đầy đủ: **1.289 node, 4.113 cạnh** (deterministic 1.242 · llm 962 · derived 1.909). Bản `--no-llm`: 398 node / 1.398 cạnh.

| Loại node / quan hệ | Số lượng | Lớp |
|---|---|---|
| Page / Section / Symbol / Object | 110 / 11 / 266 / 11 | deterministic |
| Feature / Value / Option / Method / Event / Library / Mode / Component | 256 / 260 / 175 / 63 / 51 / 49 / 19 / 18 | llm |
| MENTIONS / LINKS_TO / MEMBER_OF / IN_SECTION / NEXT | 434 / 347 / 256 / 110 / 95 | deterministic |
| REQUIRES / CONFIGURED_BY / DEFAULT_IS / PART_OF / ALTERNATIVE_TO / REPLACED_BY / INCOMPATIBLE_WITH / IGNORES | 389 / 190 / 142 / 142 / 40 / 39 / 11 / 9 | llm |
| MENTIONED_IN / RELATED | 1.299 / 610 | derived |

- **Tỉ lệ triple bị loại** (1.154 triple thô, đọc lại từ cache; `analysis/part5_graph_stats.py`): sai ontology **1,1%** (13), sai evidence **12,9%** (149 — phần lớn là model bỏ trống `evidence`), hỏng (head = tail hoặc thiếu trường) 2,6% (30); giữ 83,4% (962). Chi phí index graph: **110 lời gọi, 116.859 / 80.164 token, 504 s, 0,0379 USD**.
- **3 triple hữu ích nhất:** `PDF Export -[REQUIRES]-> PDFKit [integrations-third-party-libraries]` cùng `PDF Export -[DEFAULT_IS]-> PDF writer is built into Nexus [features-pdf-export]` — hai cạnh đặt hai vế mâu thuẫn q11 lên cùng một node; `HTML5 Canvas -[ALTERNATIVE_TO]-> WebGL [basics-architecture]` ("WebGL (default) and HTML5 Canvas"); `Foregrounding open combos -[REQUIRES]-> foregroundOpenCombos option [features-combos-concepts]`.
- **Triple sai lọt lưới:** `Obfuscation Requirements -[REQUIRES]-> path renaming` với evidence *"does not require obfuscation, bundle-size padding, path renaming"* — **đảo ngược phủ định**. Lọt vì `evidence_ok` chỉ kiểm tra trích dẫn *có trên trang*, không kiểm tra trích dẫn *có ủng hộ* quan hệ. Tương tự `Nexus -[REQUIRES]-> web server` từ "can be hosted on any web server".

## 6. GraphRAG

- **q11:** seed = `ent:pdf export` (+ nhiễu `ent:library`, `ent:nexus`, `ent:party` — nhãn chung chung khớp từ trong câu hỏi) + 3 trang BM25. Subgraph 2 bước: **218 node / 393 cạnh, chạm 51 trang, cả 3 trang gold** (`features-pdf-export`, `about-security`, `integrations-third-party-libraries`) đều vào ngữ cảnh. Top-6 của flat cũng chứa đủ 3 trang gold (recall 1,0). Graph đưa thêm cạnh `REQUIRES PDFKit` và `DEFAULT_IS built in` thành fact có nguồn, nhưng câu trả lời vẫn chọn một vế ("Yes. PDF export requires importing PDFKit…", 0,5) — giống flat (0,5).
- **Bỏ hub cut-off** (`HUB_DEGREE` = ∞): subgraph tăng gấp đôi lên **417 node / 804 cạnh, 100/110 trang** — gần như cả corpus, vì đi xuyên các hub `page:graph-nexus-api` (37 liên kết đến), `ent:chart`, `ent:timeline`. Ngữ cảnh vẫn ~2,65K token (bị chặn bởi `MAX_FACTS=40`, `MAX_PAGES=6`) nhưng thứ tự fact/trang đổi (thêm `timeline-react-api`, không liên quan); câu trả lời lần này nhắc cả hai vế nhưng lại "hoà giải" thay vì gọi tên mâu thuẫn. Hub cut-off giữ subgraph tập trung và rẻ khi duyệt.
- **Lưu ý đo lường:** `pages` của graph gồm trang của passage *và* trang nguồn của các fact lớp LLM → trung bình **15 trang/câu** (wiki 11,5; flat 3,6), nên gold-page recall của graph/hybrid/wiki bị thổi phồng so với flat.

## 7. Benchmark

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 42% | 0% | 2.23 | 1.0 | 51 / 119 | 0.0000 | 0 |
| flat | 80% | 93% | 1.42 | 1.0 | 999 / 83 | 0.0001 | 0 |
| agentic | 74% | 94% | 3.76 | 2.6 | 2498 / 243 | 0.0002 | 0 |
| wiki | 54% | 94% | 1.84 | 1.0 | 2432 / 87 | 0.0002 | 0 |
| graph | 78% | 92% | 1.51 | 1.0 | 2725 / 90 | 0.0002 | 0 |
| hybrid | 80% | 98% | 1.54 | 1.0 | 2797 / 87 | 0.0002 | 0 |

Accuracy theo loại (flat / agentic / wiki / graph / hybrid): single_hop (13) **85** / 73 / 58 / 81 / **85**; multi_hop (4) 62 / 62 / 25 / 62 / **75**; cross_component (3) 83 / **100** / 67 / **100** / 67; aggregation (2) **75** / 50 / 25 / 50 / **75**; conflict (1) 50 ở mọi hệ thống; unanswerable (2) 100 ở mọi hệ thống có retrieval (closed_book 50).

1. **Thắng theo loại.** *single_hop:* flat = hybrid (85%) — câu hỏi gọi đích danh API nên BM25 + breadcrumb đã đủ. *multi_hop:* hybrid 75%, nhờ q18 (1,0 vs flat 0,5) — cần cả `about-deprecation-process` lẫn `installing-upgrading`, flat chỉ có 1/2 trang gold. *cross_component:* agentic và graph 100% — q10: graph nối `3D view` với trang map mode, trả lời "map mode is always 2D and view3d is ignored" (1,0); q09: agentic `open_page(graph-nexus-basics-map-mode)` lấy được đoạn "open combos are closed…". *conflict (q11):* không hệ thống nào nêu được mâu thuẫn ở lần chạy cuối (đều 0,5) dù flat và graph đều có đủ 3 trang gold. *Wiki thua rõ nhất* (54%): biên dịch 10 facts/trang làm rơi tên API — q01/q02 wiki trả lời chung chung "a capability check occurs… the exact API knob is not detailed" (0) trong khi trang gốc ghi rõ `GraphNexus.webGLSupport()` và `GraphNexus.mode("canvas")`.
2. **Recall không giải thích được accuracy.** Recall 92–98% nhưng accuracy 54–80%. Recall = 1 mà vẫn < 1 điểm: flat 7 câu, graph 9, **wiki 15** (wiki recall 94% — ngang agentic — nhưng accuracy thấp nhất, vì "trang" của wiki là slug được trích trong bài tổng hợp, không phải văn bản gốc). Ví dụ khác: q11 (flat/graph có đủ 3 trang gold nhưng chọn một vế → 0,5), q19 (mọi hệ thống 0,5 dù có trang gold).
3. **Điểm hoà vốn.** Chi phí/câu: flat 0,00008 USD, wiki 0,00016, graph 0,00017, hybrid 0,00018, agentic 0,00022. Wiki/graph đưa ngữ cảnh *lớn hơn* flat (2,5–2,9K vs 1,1K token) nên **không bao giờ hoà vốn so với flat** (tiết kiệm/câu âm). So với agentic: wiki hoà vốn sau 0,0328 / (0,00022 − 0,00016) ≈ **494 câu**, graph sau 0,0379 / (0,00022 − 0,00017) ≈ **752 câu**. Với giá `gpt-5-nano`, tổng chi phí index (0,07 USD) quá nhỏ để quyết định; lý do chọn wiki/graph phải là chất lượng, không phải tiền.
4. **Kiểm tra tay 5 câu** (`out/judge_spotcheck.md`): đồng ý **3/5**. Đồng ý: q06-wiki (0), q12-graph (0,5 — thiếu ý "export SVG"), q16-wiki (1). Không đồng ý: q14-graph judge 1, đúng ra 0,5 (kết luận đúng nhưng tự mâu thuẫn và trích slug không tồn tại `graph-nexus-timeline-timeline-basics`); q13-flat judge 0, đúng ra **1** (câu trả lời có đủ lens, expand event, expandedRowId, expand option và cả 4 giá trị targetType). Dấu hiệu thiếu nhất quán khác: q18 flat và agentic gần như cùng nội dung nhưng 0,5 vs 1,0; 2/150 lần judge trả nội dung không parse được (agentic q08, wiki q02 → 0). Thiên lệch có thể có khi judge cùng model với generator: tự ưu tiên văn phong của chính mình (Panickssery et al. 2024), ưu tiên câu dài/nhiều trích dẫn (Zheng et al. 2023 — q14 dài và trích dày được 1); với model nhỏ, nhiễu chấm còn lớn hơn thiên lệch.
5. **Ý nghĩa thống kê** (bootstrap ghép cặp, 1.000 lần lấy mẫu lại 25 câu; `analysis/part7_stats.py`): CI 95% không chứa 0 chỉ ở: mọi hệ thống > closed_book; flat > wiki (+26, [+12; +42]); agentic > wiki (+20, [+6; +34]); graph > wiki (+24, [+8; +40]); hybrid > wiki (+26, [+8; +44]). **flat vs graph (+2, [−10; +12]), flat vs hybrid (0, [−8; +8]), flat vs agentic (+6, [−6; +20]) không phân biệt được** — với 25 câu cần chênh ≳ 15 điểm. Nhóm bonus multi_hop + cross_component + conflict (8 câu): graph 75%, agentic 75%, flat 69%, hybrid 69%, wiki 44% — graph chỉ hơn flat 6 điểm (< 15), không đạt bonus.

**Giới hạn:** 25 câu, một lần chạy cho mỗi hệ thống; output không tất định — **biên dịch wiki hai lần cho 64% rồi 54%, 11/25 câu đổi điểm**, nên chênh lệch ≤ 10 điểm giữa các hệ thống không đáng tin. Generator, judge và controller đều là `gpt-5-nano` (`reasoning_effort=minimal`): lỗi chấm (2/5 câu kiểm tra tay) cùng cỡ với chênh lệch giữa hệ thống. Giá là giá niêm yết thật của OpenAI (0,05 / 0,40 USD/1M token) tại ngày chạy; tổng chi phí cả bài ≈ 0,1 USD (index 0,07 + hệ thống 0,02 + judge và thử nghiệm phụ).

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **flat RAG trên heading chunks (BM25 + breadcrumb)** làm mặc định, và chạy **biên dịch wiki định kỳ chỉ như một công cụ lint mâu thuẫn** cho người viết tài liệu."*

Trên corpus này flat đạt 80% với 1 lời gọi, 1,1K token và 0,00008 USD/câu — rẻ nhất trong các hệ thống có retrieval — và không hệ thống nào hơn nó có ý nghĩa thống kê (graph −2, hybrid 0, agentic −6 điểm, CI đều chứa 0). Graph/hybrid chỉ nhỉnh ở multi_hop/cross_component (q10, q18) nhưng tốn ~2,5 lần token mỗi câu và không bao giờ hoà vốn so với flat. Wiki không nên làm nguồn trả lời (54%, mất tên API, kết quả dao động mạnh giữa các lần biên dịch), nhưng bước biên dịch **cả hai lần đều bắt được mâu thuẫn PDF** — giá trị thật của nó là phát hiện tài liệu tự mâu thuẫn để sửa tận gốc. Nếu corpus lớn hơn hẳn hoặc dùng model mạnh hơn, tôi sẽ đo lại hybrid và agentic (nhiều câu hơn, nhiều lần chạy) trước khi đổi lựa chọn.

