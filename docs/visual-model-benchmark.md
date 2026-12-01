# Visual review model benchmark

On December 1, 2026, we selected `gpt-6.1-terra` for the bot's paid review. It confirmed the human count on all three original recordings that needed review, including the clip where the athlete repeatedly disappears below the frame. Seven other originals received a confirmed local count before the API step.

## Original recordings

The ten private clips have independently entered human counts. We matched clips by content hash and scored the final number the bot would credit, including labelled estimates. An unresolved clip earns no credit and misses its human count. Luna and Terra used the same bot pipeline and pinned engine. The Astra column reuses the earlier run on the same recordings. The Decisions columns show experimental outputs, with the seven local results retained for the full-set comparison.

| Route | Original 07 (19) | Original 09 (25) | Original 10 (30) | Exact credits, all ten | Standard USD, all ten¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local only | 19 (estimate) | Unresolved | Unresolved | 8/10 | 0 |
| Responses · Luna | 19 (estimate) | Unresolved | Unresolved | 8/10 | 0.02547 |
| Responses · Terra | 19 | 25 | 30 | 10/10 | 0.12388 |
| Responses · Astra | 19 | 25 | 30 | 10/10 | 0.86773 |
| Decisions · Luna, count by interval | 11 | 18 | 6 | 7/10 | 0.00656 |
| Decisions · Luna, choose a candidate | Abstained | Abstained | Abstained | 7/10² | 0.00182 |

¹ The comparison values metered input and output at Standard rates before cache adjustments. Historic Astra logs only retain aggregate input and output. Applying cache reads and writes to the new Responses runs gives $0.02810 for Luna and $0.14255 for Terra. Terra made ten requests across the three paid clips, at $0.04462, $0.04812 and $0.04982 respectively after cache adjustments. The seven locally confirmed clips used zero API tokens. See [OpenAI pricing](https://developers.openai.com/api/docs/pricing).

² This column measures a direct replacement without escalation. The arbiter made no decision on the three disputed cases. An additional local-estimate fallback could still credit 19 on original 07. The arbiter cost $0.00224 after cache writes. The interval run had no cache reads or writes.

## What the models saw

The Responses pipeline analyzes pose and motion on the host first. When local evidence is inconclusive, it sends sampled frames to specialized visual judges. Each recording can trigger multiple requests, including checks for activity, occlusion and completed cycles. Local resampling can still supply an estimate when a usable review is unavailable.

We tested two separate [Decisions API](https://developers.openai.com/api/docs/guides/decisions) prompts with Luna. One counted completed repetitions in three-second windows using eight frames per second and neighboring frames for context. The other inspected time-space images sampled at 16 fps and chose among local candidates, nearby counts, zero and abstention. Both protocols omitted human counts from the prompts. The interval method counted two repetitions on an ambiguous cropped control and correctly returned zero on a static plank. The candidate method abstained on both controls, even though zero was available.

## Additional checks

| Recording | Reference | Luna Responses | Terra Responses |
| --- | --- | --- | --- |
| Unidentified silhouette that returns five times | Abstain | Unresolved | Unresolved |
| Cropped view with visible arm and five identifiable repetitions | 5 | 5 confirmed | 5 confirmed |
| Separate 52-second submission | No independent human count | 42 estimated, $0.01011 | 42 confirmed, $0.07140 |

On the 52-second submission, the pose detector counted 44 and motion counted 42. Terra agreed with motion. The earlier Astra run also confirmed 42 and cost $0.42244 before cache adjustments. The two fresh costs in the table include reported cache reads and writes. The additional recordings are excluded from the ten-original accuracy and cost totals.

These ten originals are a small, known benchmark. Only three of them discriminate between paid models. Treat the observed request counts, accuracy and cost per clip as measurements on this set.

## Exercise recognition benchmark

The private exercise manifest adds a separate 38.3-second Telegram video note labelled by its sender as 20 squats to the ten human-labelled push-up originals. An exact match requires both the exercise and the repetition count. The manifest identifies each recording by a SHA-256 digest. Keep media and manifests outside Git.

From the bot checkout, run `python -m benchmarks.exercises .local/exercise-benchmark/manifest.json` in the project environment with `PUSHUP_POSE_MODEL` pointing to the pose model. Pass `--case squat-01` to test the squat recording alone. The default backend runs locally. Pass `--backend api` to include configured paid visual review.

Additional squat controls include [a weighted squat demonstration](https://commons.wikimedia.org/wiki/File:Squat_-_exercise_demonstration_video.webm) (2), [a barbell back squat](https://commons.wikimedia.org/wiki/File:Barbell_back_squat_exercise_demonstration.webm) (4) and [a squat with a frontal raise](https://commons.wikimedia.org/wiki/File:Squat_and_Frontal_Raise.webm) (6). A separate [deadlift clip](https://github.com/gkuarenas/squat-and-deadlift-counter/blob/main/videos/deadlift.mp4) checks for false credit.

The production x86 Linux image returned a pose-based estimate of 20 on the squat recording without calling OpenAI. The macOS run estimated 19 from the same bytes. This recording was used during development and does not measure accuracy on unseen Telegram squats.

### Spatial-crop regression controls

Generate private crop controls with `python -m benchmarks.crops .local/exercise-benchmark/manifest.json .local/crop-benchmark --case squat-01`. Repeat `--case` to select more source recordings. The generator verifies each source hash before processing, removes audio, preserves the full timeline and records the source hash and crop rectangle in a derived manifest. Its seven variants retain the top or bottom 75%, top or bottom 60%, left or right 75%, or central 75% of each frame. Crops use even pixel boundaries and H.264 CRF 18 encoding.

Run the resulting manifest with `python -m benchmarks.exercises .local/crop-benchmark/manifest.json`. The benchmark emits one JSON record per case, including exercise, credited count, status, reason, classification source when supplied and elapsed seconds, and exits nonzero if any case misses its reference exercise or count. `--case` is repeatable here too.

Crop references inherit the source exercise and full-duration count. They are stress controls derived from known development footage, not independently labelled new recordings. A crop can remove the evidence needed to determine its count; review visibility separately before treating abstention as an accuracy defect. Include original and cropped push-ups and non-squat movement when evaluating squat recall, so improved recall does not conceal false squat credit. Keep all source videos, derived clips, manifests and raw benchmark output outside Git.

On December 1, 2026, the revised production analysis path returned a labelled estimate of 20 squats for each of four severe controls: the top 60% and bottom 60% of each of the two sender-labelled 20-squat recordings. These runs used the API backend with `gpt-6.1-terra` to classify the activity; local motion and repeated-image evidence supplied the estimated counts. Both uncropped squat recordings also returned 20 locally, and original push-up 01 retained its confirmed local count of 26. The four severe views inherit two source labels and do not constitute four independent recordings or evidence on unseen footage.

The local-only run on the 21 spatial crops of the three public demonstrations returned 13 exact exercise/count matches, six unresolved results and two inaccurate estimates: 3 instead of 2 on the bottom-60% weighted squat view, and 10 instead of 6 on the top-75% frontal-raise view. Both inaccurate estimates also occurred with the unchanged baseline analysis. This broader crop set remains a limitation; the four successful API controls above do not establish universal crop support.
