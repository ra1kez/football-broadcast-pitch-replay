# Workflow notes

This document records implementation details that are easy to lose when moving from a broadcast clip to a replay dataset.

## Export contract

The post-processing script expects an input folder containing:

- `frames.parquet`
- `match.json`

The Parquet file must include a frame index, X/Y pitch coordinates, and a track identifier. Common column names are detected automatically:

| Meaning | Recognised names |
|---|---|
| Frame | `frame`, `frame_id`, `frame_number` |
| X coordinate | `x`, `pitch_x` |
| Y coordinate | `y`, `pitch_y` |
| Track ID | `track_id`, `tracker_id`, `id` |
| Object label (optional) | `class_name`, `class`, `label`, `object_type`, `kind` |

If an object-label column identifies the ball as `ball` or `football`, that label is used. Otherwise, the script assumes the ball has track ID `0`. Confirm that this convention matches your export before relying on the result.

## Processing behaviour

### Player smoothing

Each player's X and Y coordinates are smoothed independently using a centred rolling mean. The default window is five observations. This is a simple jitter-reduction step, not a motion model; it can soften sharp turns and does not account for variable frame rates or missing detections.

### Ball interpolation

The script reindexes the observed ball track over the frames present in the retained dataset, then linearly interpolates missing X/Y values. Leading and trailing gaps are filled from the nearest available observation.

This is intended to make the replay visually continuous. It does **not** estimate the ball's true physical trajectory. Long gaps, camera cuts, and occlusions can produce implausible paths. Treat interpolated segments as visual continuity rather than verified tracking.

## Suggested commands

Install the required packages:

```bash
pip install pandas pyarrow
```

Run with the common schema:

```bash
python src/postprocess_replay.py --input-dir exports/raw --output-dir exports/processed
```

Override column names when needed:

```bash
python src/postprocess_replay.py \
  --input-dir exports/raw \
  --output-dir exports/processed \
  --frame-col frame_number \
  --x-col pitch_x \
  --y-col pitch_y \
  --track-col tracker_id
```

Change smoothing window or trim the clip:

```bash
python src/postprocess_replay.py \
  --input-dir exports/raw \
  --output-dir exports/processed \
  --window 7 \
  --max-frame 349
```

## Known failure modes

- A ball label column that exists but uses a different label (for example, `sports_ball`) will not be recognised automatically. In that case, adapt `find_ball_mask` or normalise the label before running.
- If track ID 0 is a player in your dataset and no recognised object label exists, the fallback convention will identify the wrong rows as the ball.
- Linear interpolation across long periods without detections can create unrealistic movement.
- A centred rolling mean may shift or soften fast player movement.
- This utility does not repair bad homographies, missed players, incorrect team labels, or camera-cut failures.

## Upstream workflow reminders

- Read keypoints from the first prediction object's `keypoints` field.
- Pair pitch landmarks using their class IDs, not array order.
- Convert the pitch configuration vertices into metres before calculating the homography.
- Re-evaluate the homography after camera pans, zooms, and cuts.
- Keep the coordinate convention consistent: centre-origin, X in `[-52.5, 52.5]` m and Y in `[-34, 34]` m.
