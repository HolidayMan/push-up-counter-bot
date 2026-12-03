## Decisions

Reuse the engine pose counter on the original video. Replace the pose vote, retain the original motion evidence, and rerun the existing quorum and visibility checks. Only a positive confirmed decision can change the result. Preserve the original abstention on model failure or disagreement.

## Trade-offs

The image adds about 29 MiB of model weights. Reprocessing qualifying clips increases tail latency. The optional PUSHUP_HEAVY_POSE_MODEL path enables the pass outside Docker.
