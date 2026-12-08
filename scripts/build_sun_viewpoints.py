"""Copernicus GLO-30 제주 타일에서 등록 오름의 방향별 지평선을 생성한다."""
from __future__ import annotations

import argparse
import json
import sys
from math import acos, cos, degrees, radians, sin
from pathlib import Path

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from oreum_mcp.data import every_oreum

EARTH_RADIUS_M = 6_371_008.8
EYE_HEIGHT_M = 1.7
AZIMUTH_STEP_DEG = 0.125
MAX_DISTANCE_M = 50_000
SAMPLE_STEP_M = 25


def build_profiles(dem_path: Path) -> dict:
    oreums = every_oreum()
    with rasterio.open(dem_path) as dem:
        if not dem.crs or dem.crs.to_epsg() != 4326:
            raise ValueError("WGS84 Copernicus GLO-30 제주 타일이 필요합니다.")
        inverse = ~dem.transform
        raster = dem.read(1, masked=True).astype("float32").filled(np.nan)
        origin_pixels = [dem.index(o["lon"], o["lat"]) for o in oreums]

    distances = np.arange(50, MAX_DISTANCE_M + 1, SAMPLE_STEP_M)
    angular_distance = distances / EARTH_RADIUS_M
    sin_distance = np.sin(angular_distance)
    cos_distance = np.cos(angular_distance)
    curvature_drop = distances ** 2 / (2 * EARTH_RADIUS_M)
    azimuths = np.deg2rad(np.arange(0, 360, AZIMUTH_STEP_DEG))[:, None]
    azimuth_north = np.cos(azimuths)
    azimuth_east = np.sin(azimuths)

    profiles = {}
    height, width = raster.shape
    for oreum, (row, col) in zip(oreums, origin_pixels, strict=True):
        if not (0 <= row < height and 0 <= col < width and np.isfinite(raster[row, col])):
            raise ValueError(f"{oreum['name']} 등록 좌표가 유효한 타일 셀 밖에 있습니다.")

        lat, lon = radians(oreum["lat"]), radians(oreum["lon"])
        surface_height = float(raster[row, col])
        eye = surface_height + EYE_HEIGHT_M
        sea_horizon = -degrees(acos(EARTH_RADIUS_M / (EARTH_RADIUS_M + max(eye, 0))))
        horizon = []
        for i in range(0, len(azimuths), 64):
            # 방향별 측지선 위의 표고를 샘플링한다. 제주 타일 밖은 해수면 지평선으로 처리한다.
            sin_lat = sin(lat) * cos_distance + cos(lat) * azimuth_north[i:i + 64] * sin_distance
            sample_lon = lon + np.arctan2(
                azimuth_east[i:i + 64] * sin_distance * cos(lat),
                cos_distance - sin(lat) * sin_lat,
            )
            sample_lat = np.arcsin(sin_lat)
            cols, rows = inverse * (np.rad2deg(sample_lon), np.rad2deg(sample_lat))
            cols = np.floor(cols).astype(np.intp)
            rows = np.floor(rows).astype(np.intp)
            in_tile = (rows >= 0) & (rows < height) & (cols >= 0) & (cols < width)
            elevations = np.full(rows.shape, -np.inf)
            values = raster[rows[in_tile], cols[in_tile]]
            elevations[in_tile] = np.where(np.isfinite(values), values, -np.inf)
            slopes = (elevations - eye - curvature_drop) / distances
            angles = np.rad2deg(np.arctan(slopes.max(axis=1)))
            horizon.extend(np.round(np.maximum(angles, sea_horizon), 3).tolist())

        profiles[oreum["id"]] = {
            "lat": oreum["lat"],
            "lon": oreum["lon"],
            "surface_elevation_m": round(surface_height, 1),
            "azimuth_step_deg": AZIMUTH_STEP_DEG,
            "horizon_deg": horizon,
        }
    return profiles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dem_path", type=Path, help="Copernicus GLO-30 제주 타일 GeoTIFF 파일")
    args = parser.parse_args()
    profiles = build_profiles(args.dem_path)
    path = ROOT / "data" / "sun_viewpoints.json"
    entries = (
        f"  {json.dumps(key)}: {json.dumps(profile, separators=(',', ':'), allow_nan=False)}"
        for key, profile in sorted(profiles.items())
    )
    path.write_text("{\n" + ",\n".join(entries) + "\n}\n", encoding="utf-8")
    print(f"{len(profiles)}곳 → {path.name}")


if __name__ == "__main__":
    main()
