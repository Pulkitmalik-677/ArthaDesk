#!/usr/bin/env python
"""Time the local app's views from several simulated clients on this PC. Standard library only.

`--mode warm` uses a server that is already running, warms it up, then lets the clients make their rounds together.
`--mode cold` starts and stops its own server (the port must be free) and times the first loads after each start.
The app allows 120 data requests a minute from one address, so the data requests are released in groups, one per
client at the same moment, at a pace under that limit. The waiting between groups is not part of any timing.
"""
import argparse
import ctypes
import json
import math
import os
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

APP = Path(__file__).resolve().parents[1]
FIVE = ["RELIANCE.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS", "TCS.NS"]
TEN = FIVE + ["SBIN.NS", "^NSEI", "^NSEBANK", "BHARTIARTL.NS", "ITC.NS"]
LIMIT_PER_MINUTE = 115  # under the app's 120


def get(base, path, timeout=180):
    """(seconds, status, response bytes) for one GET, reading the whole body."""
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(base + path, timeout=timeout) as response:
            body, status = response.read(), response.status
    except urllib.error.HTTPError as error:
        body, status = error.read(), error.code
    except (urllib.error.URLError, OSError):
        body, status = b"", 0
    return time.perf_counter() - started, status, body


def percentile(values, share):
    """Nearest rank."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def machine():
    info = {"windows": platform.platform(), "python": platform.python_version(), "logical_processors": os.cpu_count(),
            "local_time": datetime.now().astimezone().isoformat(timespec="seconds")}
    if sys.platform != "win32":
        return info
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        info["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()

    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(name, ctypes.c_ulonglong) for name in
                    ("total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended")]

    class Power(ctypes.Structure):
        _fields_ = [("ac_line", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_byte), ("lifetime", ctypes.c_ulong), ("full_lifetime", ctypes.c_ulong)]

    memory = Memory(length=ctypes.sizeof(Memory))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory))
    power = Power()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power))
    info.update(ram_gb=round(memory.total / 2**30, 1), memory_in_use_percent=memory.load,
                power={0: "on battery", 1: "plugged in"}.get(power.ac_line, "unknown"), battery_percent=power.percent)
    scheme = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True).stdout
    found = re.search(r"\(([^)]*)\)", scheme)
    info["power_plan"] = found.group(1) if found else "unknown"
    return info


def page_assets(base):
    page = get(base, "/")[2].decode("utf-8", "replace")
    return ["/"] + re.findall(r'(?:src|href)="(/assets/[^"]+)"', page)


def groups(base):
    """name -> (paths each client requests in one round, whether the app's request limit counts them)."""
    return {
        "Stock analysis, 2-year daily, 5 instruments": ([f"/api/chart/{quote(s)}?period=2y&interval=1d" for s in FIVE], True),
        "News summary, 5 instruments": ([f"/api/news/stock/{quote(s)}" for s in FIVE], True),
        "Watchlist summary, 10 symbols": (["/api/watchlist/summary?symbols=" + quote(",".join(TEN), safe="")], True),
        "Learning Centre data": (["/assets/investor-learning-data.js", "/api/patterns"], False),
        "Main page and its assets": (page_assets(base), False),
    }


class Pace:
    """Releases all clients together, no faster than the request limit allows."""

    def __init__(self, clients):
        self.gap = 60.0 * clients / LIMIT_PER_MINUTE
        self.next = 0.0
        self.counted = False
        self.barrier = threading.Barrier(clients, action=self._wait)

    def _wait(self):
        if self.counted:
            time.sleep(max(0.0, self.next - time.monotonic()))
            self.next = time.monotonic() + self.gap


def warm(base, clients, rounds):
    plan = groups(base)
    warmup, last = {}, 0.0
    for name, (paths, counted) in plan.items():
        for path in paths:
            if counted:
                time.sleep(max(0.0, last + 60 / LIMIT_PER_MINUTE - time.monotonic()))
                last = time.monotonic()
            seconds, status, body = get(base, path)
            warmup.setdefault(name, []).append((round(seconds, 3), status, len(body)))
    time.sleep(61)  # a fresh request window for the measured part
    results = {name: [] for name in plan}
    failures = {name: {} for name in plan}
    sizes = {name: 0 for name in plan}
    pace = Pace(clients)

    def client(number):
        for round_number in range(rounds):
            for name, (paths, counted) in plan.items():
                for step in range(len(paths)):
                    # Clients start at different instruments, as five people would not all open the same stock.
                    path = paths[(step + number) % len(paths)]
                    if number == 0:
                        pace.counted = counted
                    pace.barrier.wait()
                    seconds, status, body = get(base, path)
                    results[name].append(seconds)
                    sizes[name] = max(sizes[name], len(body))
                    if status != 200:
                        failures[name][status] = failures[name].get(status, 0) + 1
            if number == 0:
                print(f"round {round_number + 1}/{rounds} done", flush=True)

    threads = [threading.Thread(target=client, args=(n,)) for n in range(clients)]
    started = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    table = {name: {"requests": len(values), "p50_s": round(percentile(values, .50), 3), "p95_s": round(percentile(values, .95), 3),
                    "slowest_s": round(max(values), 3), "largest_response_kb": round(sizes[name] / 1024),
                    "not_200": failures[name]} for name, values in results.items()}
    return {"clients": clients, "rounds": rounds, "minutes": round((time.monotonic() - started) / 60, 1),
            "warmup_first_requests": warmup, "results": table}


def start_server(port):
    env = {**os.environ, "PYTHONPATH": str(APP / "src")}
    return subprocess.Popen([sys.executable, "-m", "pattern_intelligence.cli", "serve", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=APP, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop_server(process):
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        process.terminate()
    process.wait(timeout=30)


def first_loads(base, port, symbol):
    if get(base, "/health", timeout=2)[1]:
        raise SystemExit(f"A server is already answering on port {port}. Stop it first.")
    process = start_server(port)
    started = time.monotonic()
    try:
        while get(base, "/health", timeout=2)[1] != 200:
            if process.poll() is not None or time.monotonic() - started > 120:
                raise SystemExit("The server did not start.")
            time.sleep(0.1)
        ready = time.monotonic() - started
        chart_s, chart_status, chart_body = get(base, f"/api/chart/{quote(symbol)}?period=2y&interval=1d")
        news_started = time.monotonic()
        news_s, news_status, news_body = get(base, f"/api/news/stock/{quote(symbol)}")
        state = "unreadable"
        while True:
            data = json.loads(news_body) if news_status == 200 else None
            if data is None:
                break
            state = data["model"]["state"]
            waiting = any(s["stock_sentiment"].get("scoring_state") == "scoring" for s in data["stories"])
            if state != "loading" and not waiting:
                break
            if time.monotonic() - news_started > 300:
                break
            time.sleep(0.5)
            _, news_status, news_body = get(base, f"/api/news/stock/{quote(symbol)}")
        reading_s = time.monotonic() - news_started
        from_start = time.monotonic() - started
        watch_s, watch_status, watch_body = get(base, "/api/watchlist/summary?symbols=" + quote(",".join(TEN), safe=""))
        return {"server_ready_s": round(ready, 2),
                "first_chart_s": round(chart_s, 2), "first_chart_status": chart_status, "chart_response_kb": round(len(chart_body) / 1024),
                "first_news_response_s": round(news_s, 2), "news_finished_reading_s": round(reading_s, 2),
                "news_reading_after_server_start_s": round(from_start, 2), "model_state": state,
                "first_watchlist_s": round(watch_s, 2), "first_watchlist_status": watch_status}
    finally:
        stop_server(process)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["warm", "cold"], required=True)
    parser.add_argument("--port", type=int, default=8037)
    parser.add_argument("--clients", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--restarts", type=int, default=3)
    parser.add_argument("--symbol", default="RELIANCE.NS")
    parser.add_argument("--out", type=Path, default=APP / "artifacts" / "responsiveness")
    args = parser.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    report = {"mode": args.mode, "machine": machine(), "note": "Simulated local clients on one PC."}
    if args.mode == "warm":
        if get(base, "/health", timeout=5)[1] != 200:
            raise SystemExit(f"Start the server on port {args.port} first.")
        report.update(warm(base, args.clients, args.rounds))
    else:
        report["restarts"] = [first_loads(base, args.port, args.symbol) for _ in range(args.restarts)]
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{args.mode}_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "warmup_first_requests"}, indent=2))
    print("saved", path)


if __name__ == "__main__":
    main()
