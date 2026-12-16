"""Offline Tripoli geometry and a direct 15-second ridge forecast."""
import gzip
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

import numpy as np
import config
from congestion import CongestionAnalyzer


@lru_cache
def roads():
    net = Path(config.SUMO_CFG).with_name("osm.net.xml.gz")
    with gzip.open(net) as f:
        root = ET.parse(f)
    edges = []
    for edge in root.findall("edge"):
        if edge.get("function") == "internal":
            continue
        lane = edge.find("lane")
        if lane is None or not lane.get("shape"):
            continue
        points = [p.split(",") for p in lane.get("shape").split()]
        edges.append(dict(id=edge.get("id"), length=float(lane.get("length")),
                          lanes=len(edge.findall("lane")),
                          points=[[round(float(p[0]), 1), round(1318-float(p[1]), 1)]
                                  for p in points]))
    return edges


def forecast(rows):
    """Fit direct lagged count regression using only completed training pairs."""
    if len(rows) < 40:
        return None
    t = np.array([r["sec"] for r in rows[-300:]])
    gaps = np.where(np.diff(t) > 3)[0]
    start = gaps[-1]+1 if len(gaps) else 0
    if t[-1]-t[start] < 39:
        return None
    values = [r["count"] for r in rows[-300:]]
    y = np.interp(np.arange(int(t[start])+1, int(t[-1])+1), t, values)
    x = np.lib.stride_tricks.sliding_window_view(y, 6)
    train, target = x[:-15], y[20:]
    center = train.mean(axis=0)
    a = train-center
    w = np.linalg.solve(a.T @ a + 5*np.eye(6), a.T @ (target-target.mean()))
    n = max(0, round(float(target.mean() + (x[-1]-center) @ w)))
    level = CongestionAnalyzer()._classify(n, min(1, n/max(config.ROAD_CAPACITY, 1)))
    return dict(count=n, level=level)
