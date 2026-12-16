"""Print one line per session from Edition 1 or 2 CSV logs."""
import argparse
import csv
from statistics import mean


def sessions(rows):
    current = []
    for row in rows:
        if current and any(float(row[k]) < float(current[-1][k])
                           for k in ("elapsed_s", "count_in", "count_out")):
            yield current
            current = []
        current.append(row)
    if current:
        yield current


def average(rows, key):
    values = [float(row[key]) for row in rows if row.get(key)]
    return f"{mean(values):.2f}" if values else "-"


def report(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        for number, rows in enumerate(sessions(csv.DictReader(stream)), 1):
            last = rows[-1]
            high = sum(row["level"] == "HIGH" for row in rows)
            print(f"{path} #{number} | {last['elapsed_s']}s | "
                  f"IN {last['count_in']} OUT {last['count_out']} | "
                  f"peak {max(int(row['vehicle_count']) for row in rows)} | "
                  f"HIGH {high/len(rows):.1%} | FPS {average(rows, 'fps')} | "
                  f"SUMO veh/km {average(rows, 'sumo_edge_veh_km')} | "
                  f"m/s {average(rows, 'sumo_edge_speed_mps')} | "
                  f"wait s {average(rows, 'sumo_edge_wait_s')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+")
    for path in parser.parse_args().logs:
        report(path)
