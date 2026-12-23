#!/usr/bin/env python3
"""Post-process a pitch-replay export.

Expected input directory:
    frames.parquet
    match.json

The script smooths player coordinates per track and interpolates missing ball
coordinates across the retained frame range. It supports common column-name
variants; use the CLI overrides if your exporter uses different names.

Dependencies:
    pandas
    pyarrow (or another pandas Parquet engine)
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Optional

import pandas as pd


FRAME_CANDIDATES = ("frame", "frame_id", "frame_number")
X_CANDIDATES = ("x", "pitch_x")
Y_CANDIDATES = ("y", "pitch_y")
TRACK_CANDIDATES = ("track_id", "tracker_id", "id")
OBJECT_CANDIDATES = ("class_name", "class", "label", "object_type", "kind")


def choose_column(
    columns: list[str],
    requested: Optional[str],
    candidates: tuple[str, ...],
    description: str,
) -> str:
    if requested:
        if requested not in columns:
            raise ValueError(
                f"Requested {description} column '{requested}' was not found. "
                f"Available columns: {columns}"
            )
        return requested

    for candidate in candidates:
        if candidate in columns:
            return candidate

    raise ValueError(
        f"Could not identify the {description} column. "
        f"Tried {candidates}; available columns: {columns}. "
        f"Pass the correct name with the corresponding CLI option."
    )


def find_ball_mask(
    df: pd.DataFrame,
    track_col: str,
    object_col: Optional[str],
) -> pd.Series:
    """Identify ball rows using an object label when available.

    If there is no object-label column, track ID 0 is treated as the ball,
    matching the convention used by the original replay export.
    """
    if object_col:
        labels = df[object_col].astype(str).str.strip().str.lower()
        mask = labels.isin({"ball", "football"})
        if mask.any():
            return mask

    return pd.to_numeric(df[track_col], errors="coerce").eq(0)


def smooth_player_tracks(
    df: pd.DataFrame,
    frame_col: str,
    x_col: str,
    y_col: str,
    track_col: str,
    ball_mask: pd.Series,
    window: int,
) -> pd.DataFrame:
    result = df.copy()
    players = ~ball_mask

    # Stable ordering is important for a centred rolling window.
    player_rows = result.loc[players].sort_values([track_col, frame_col]).copy()

    for coordinate in (x_col, y_col):
        player_rows[coordinate] = (
            player_rows.groupby(track_col, dropna=False)[coordinate]
            .transform(
                lambda values: values.rolling(
                    window=window, center=True, min_periods=1
                ).mean()
            )
        )

    result.loc[player_rows.index, [x_col, y_col]] = player_rows[[x_col, y_col]]
    return result


def interpolate_ball(
    df: pd.DataFrame,
    frame_col: str,
    x_col: str,
    y_col: str,
    track_col: str,
    ball_mask: pd.Series,
    frames: list,
) -> pd.DataFrame:
    ball = df.loc[ball_mask, [frame_col, x_col, y_col]].copy()
    if ball.empty:
        print("Warning: no ball rows were identified; leaving ball data unchanged.")
        return df

    ball = (
        ball.sort_values(frame_col)
        .drop_duplicates(subset=[frame_col], keep="last")
        .set_index(frame_col)
    )

    # Reindexing adds a ball observation for every retained frame.
    ball = ball.reindex(frames)
    ball[x_col] = pd.to_numeric(ball[x_col], errors="coerce").interpolate(
        method="linear", limit_direction="both"
    )
    ball[y_col] = pd.to_numeric(ball[y_col], errors="coerce").interpolate(
        method="linear", limit_direction="both"
    )

    # Preserve the ball track ID convention used by the source export.
    existing_ids = pd.to_numeric(df.loc[ball_mask, track_col], errors="coerce")
    ball_track_id = existing_ids.dropna().iloc[0] if not existing_ids.dropna().empty else 0

    ball_rows = ball.reset_index().rename(columns={"index": frame_col})
    ball_rows[track_col] = ball_track_id

    # Keep the original non-coordinate columns where possible, filling them
    # with missing values for interpolated frames.
    output_columns = list(df.columns)
    for column in output_columns:
        if column not in ball_rows.columns:
            ball_rows[column] = pd.NA
    ball_rows = ball_rows[output_columns]

    non_ball = df.loc[~ball_mask].copy()
    combined = pd.concat([non_ball, ball_rows], ignore_index=True)
    return combined.sort_values([frame_col, track_col], kind="stable").reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Smooth player tracks and interpolate the ball in a pitch-replay export."
    )
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--frame-col")
    parser.add_argument("--x-col")
    parser.add_argument("--y-col")
    parser.add_argument("--track-col")
    parser.add_argument("--object-col")
    parser.add_argument("--window", type=int, default=5)
    parser.add_argument(
        "--max-frame",
        type=int,
        default=None,
        help="Optional inclusive final frame number to retain.",
    )
    args = parser.parse_args()

    if args.window < 1:
        parser.error("--window must be at least 1")

    input_parquet = args.input_dir / "frames.parquet"
    input_metadata = args.input_dir / "match.json"
    if not input_parquet.is_file():
        raise FileNotFoundError(f"Missing input file: {input_parquet}")
    if not input_metadata.is_file():
        raise FileNotFoundError(f"Missing metadata file: {input_metadata}")

    args.output_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(input_parquet)
    if df.empty:
        raise ValueError("frames.parquet contains no rows.")

    columns = list(df.columns)
    frame_col = choose_column(columns, args.frame_col, FRAME_CANDIDATES, "frame")
    x_col = choose_column(columns, args.x_col, X_CANDIDATES, "X coordinate")
    y_col = choose_column(columns, args.y_col, Y_CANDIDATES, "Y coordinate")
    track_col = choose_column(columns, args.track_col, TRACK_CANDIDATES, "track ID")
    object_col = args.object_col
    if object_col and object_col not in columns:
        raise ValueError(f"Object column '{object_col}' was not found. Available: {columns}")
    if object_col is None:
        object_col = next((name for name in OBJECT_CANDIDATES if name in columns), None)

    if args.max_frame is not None:
        df = df.loc[pd.to_numeric(df[frame_col], errors="coerce") <= args.max_frame].copy()
    if df.empty:
        raise ValueError("No rows remain after applying --max-frame.")

    df[frame_col] = pd.to_numeric(df[frame_col], errors="raise")
    df[x_col] = pd.to_numeric(df[x_col], errors="coerce")
    df[y_col] = pd.to_numeric(df[y_col], errors="coerce")

    ball_mask = find_ball_mask(df, track_col, object_col)
    frame_values = sorted(df[frame_col].dropna().unique().tolist())
    if not frame_values:
        raise ValueError("No valid frame numbers were found.")

    df = smooth_player_tracks(
        df, frame_col, x_col, y_col, track_col, ball_mask, args.window
    )
    # Recompute the mask after sorting/smoothing (the row count is unchanged).
    ball_mask = find_ball_mask(df, track_col, object_col)
    processed = interpolate_ball(
        df, frame_col, x_col, y_col, track_col, ball_mask, frame_values
    )

    output_parquet = args.output_dir / "frames.parquet"
    output_metadata = args.output_dir / "match.json"
    processed.to_parquet(output_parquet, index=False)
    shutil.copy2(input_metadata, output_metadata)

    print(f"Processed {len(processed):,} rows across {len(frame_values):,} frames.")
    print(f"Saved: {output_parquet}")
    print(f"Copied: {output_metadata}")


if __name__ == "__main__":
    main()
