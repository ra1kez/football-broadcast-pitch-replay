# Football Broadcast Pitch Replay

A companion project to [football-tactical-tracking-hud](https://github.com/ra1kez/football-tactical-tracking-hud). This repository documents the workflow used to turn broadcast football footage into pitch-coordinate tracking data and replay it in a 2D tactical visualisation.

The focus here is the **broadcast-to-pitch bridge**: extracting pitch landmarks and player detections from real match footage, mapping image coordinates onto a metric pitch, exporting frame-level data, and preparing that data for the `pitch-replay` visualisation engine.

> **Scope:** this repository contains the workflow documentation, two rendered demonstration clips, and a replay-data post-processing utility. It does not bundle the original source match footage, model weights, the full detector/tracker pipeline, or the `pitch-replay` renderer.

## Demonstration replays

The repository now includes two rendered examples from Arsenal broadcast footage:

| Sequence | Match | Replay |
|---|---|---|
| Ramsey | Arsenal vs Fulham | [Watch Ramsey pitch replay](demos/ramsey_pitch_replay.mp4) |
| Aubameyang | Arsenal vs Leicester City | [Watch Aubameyang pitch replay](demos/auba_pitch_replay.mp4) |

The MP4s are demonstration outputs, not the original broadcast source clips. The source footage, detection outputs, and full rendering pipeline are not included.

## Pipeline at a glance

```text
Broadcast match clip
        |
        v
Pitch keypoint detection
  Roboflow football-field-detection-f07vi/14
        |
        v
Player / ball detection and tracking
  supervision + ByteTrack
        |
        v
Per-frame image-to-pitch homography
        |
        v
PitchReplayExporter
  frames.parquet + match.json
        |
        v
src/postprocess_replay.py
  track smoothing + ball interpolation
        |
        v
pitch-replay 2D tactical visualisation
```

## Repository structure

```text
football-broadcast-pitch-replay/
├── src/
│   └── postprocess_replay.py
├── demos/
│   ├── ramsey_pitch_replay.mp4
│   └── auba_pitch_replay.mp4
├── docs/
│   └── README.md
├── requirements.txt
├── .gitignore
└── README.md
```

## Coordinate system

The pitch is represented in metres, with the origin at the centre spot:

- X axis: `-52.5 m` to `+52.5 m`
- Y axis: `-34 m` to `+34 m`
- Nominal pitch dimensions: `105 m × 68 m`

The image-to-pitch mapping is estimated independently for each frame from detected pitch keypoints. This is useful when the broadcast camera pans, but it also means small keypoint errors can cause visible coordinate jitter.

## Implementation notes

### Pitch keypoints

The Roboflow model used during development was `football-field-detection-f07vi/14`. Its response stores keypoints under the first prediction object:

```python
keypoints = predictions[0]["keypoints"]
```

The keypoints were paired using their `class_id` values (0–31), rather than relying on response order.

The pitch configuration used by the visualisation workflow was defined in centimetres with dimensions of approximately 12000 × 7000. Those vertices must be scaled to the 105 × 68 metre coordinate system before calculating the homography.

### Tracking and export

Player tracking used `supervision` with `sv.ByteTrack`. The frame-level export was written through a `PitchReplayExporter` as:

- `frames.parquet` — per-frame player and ball observations in pitch coordinates.
- `match.json` — match metadata and pitch configuration.

The exact columns in a Parquet export can vary with the exporter version. The post-processing script therefore supports common frame and coordinate column names, with command-line overrides where necessary.

### Team classification and visual overlays

The jersey-colour classifier was tuned using a crop from the upper body rather than the full player bounding box. A useful crop region was approximately 14–40% of the box height and 25–75% of its width. A value-channel threshold around the 75th percentile (rejecting very bright samples above roughly 165 in the tested setup) helped reduce pitch/background contamination.

The visualisation experiments included:

- `S` — tracked player/ball state
- `T` — team classification
- `--trails` — recent movement trails
- `--shape` — team shape / convex-hull overlays
- Possession indication and pass counting

Goalkeepers and referees were filtered from some team-shape calculations to avoid distorting the outfield structure.

## Post-processing utility

`src/postprocess_replay.py` performs lightweight cleanup on an exported replay dataset:

1. Reads `frames.parquet` and `match.json`.
2. Applies a centred rolling-mean smoother to each non-ball player track.
3. Creates a continuous ball row for each frame in the retained frame range.
4. Linearly interpolates missing ball coordinates and fills any remaining leading/trailing gaps.
5. Writes the processed Parquet file and copies the metadata JSON.

Install the utility dependencies first:

```bash
python -m pip install -r requirements.txt
```

Example:

```bash
python src/postprocess_replay.py \
  --input-dir path/to/export \
  --output-dir path/to/processed
```

If your export uses non-standard column names:

```bash
python src/postprocess_replay.py \
  --input-dir path/to/export \
  --output-dir path/to/processed \
  --frame-col frame_number \
  --x-col pitch_x \
  --y-col pitch_y
```

See [docs/README.md](docs/README.md) for additional workflow notes and limitations.

## Observed results and limitations

In the Ramsey example, the export contained more than 5,279 player-track rows across a 350-frame clip. The ball was detected in 94 of the 350 frames (about 27%), so interpolation was used to create a visually continuous trajectory.

Important limitations observed during testing:

- **Ball interpolation can be misleading.** A straight-line interpolation may drift away from the actual ball or appear to move independently of the players.
- **Missed and off-screen players affect team shape.** Player counts and convex hulls are only as reliable as the detections in that frame.
- **Per-frame homographies can wobble.** A one- or two-pixel change in detected pitch landmarks can move mapped player coordinates noticeably.
- **Camera cuts and zooms are difficult.** Post-goal camera changes can invalidate the current keypoint correspondences and produce sudden trail streaks.
- **Broadcast footage is not a fixed tactical camera.** Occlusion, perspective, motion blur, and camera movement all affect detection quality.

## Next improvements

- Prefer wide-angle tactical footage when available.
- Smooth homography parameters over time (for example, with an exponential moving average) while detecting camera cuts.
- Use a physics-aware or nearest-player-anchored ball interpolation method instead of unconstrained linear interpolation.
- Add confidence-aware filtering for unstable pitch landmarks and player tracks.
- Evaluate tracking quality on longer clips and different camera angles.

## Reproducibility

This repository is a companion implementation record, not a self-contained reproduction package. The original broadcast source videos, Roboflow credentials, model weights, complete detection/tracking implementation, and `pitch-replay` renderer are not included. The post-processing script expects an export generated by the upstream workflow.

## Related project

- [Football Tactical Tracking HUD](https://github.com/ra1kez/football-tactical-tracking-hud) — the companion tactical tracking and visualisation project.

## License

No license has been added yet. Unless a license is added, the repository's contents are not granted an explicit open-source reuse license.
