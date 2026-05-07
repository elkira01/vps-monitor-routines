#!/usr/bin/env python3
"""
VPS Monitor Agent — run this on your Contabo VPS.
Exposes real-time metrics at http://<your-vps-ip>:9999/

Usage:
  python3 vps_monitor_agent.py            # default port 9999
  python3 vps_monitor_agent.py 8080       # custom port

Firewall: open the port with:
  ufw allow 9999/tcp
"""

import http.server, json, time, subprocess, sys, os

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 9999

# ── CPU ──────────────────────────────────────────────────────────────────────

_cpu_prev = None

def _read_stat():
    with open("/proc/stat") as f:
        line = f.readline()
    v = list(map(int, line.split()[1:8]))          # user nice sys idle iowait irq softirq
    idle  = v[3] + v[4]                             # idle + iowait
    total = sum(v)
    return idle, total

def cpu_percent():
    global _cpu_prev
    idle, total = _read_stat()
    if _cpu_prev is None:
        _cpu_prev = (idle, total)
        time.sleep(0.15)
        idle, total = _read_stat()
    di = idle  - _cpu_prev[0]
    dt = total - _cpu_prev[1]
    _cpu_prev = (idle, total)
    return round((1 - di / dt) * 100, 1) if dt else 0.0

# ── Memory ───────────────────────────────────────────────────────────────────

def memory():
    m = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":"); m[k.strip()] = int(v.split()[0])
    return {
        "total":      m["MemTotal"],
        "available":  m["MemAvailable"],
        "used":       m["MemTotal"] - m["MemAvailable"],
        "free":       m["MemFree"],
        "cached":     m.get("Cached", 0),
        "buffers":    m.get("Buffers", 0),
        "swap_total": m.get("SwapTotal", 0),
        "swap_free":  m.get("SwapFree", 0),
        "swap_used":  m.get("SwapTotal", 0) - m.get("SwapFree", 0),
    }

# ── Disk ─────────────────────────────────────────────────────────────────────

def disk():
    r = subprocess.run(["df", "-k", "/"], capture_output=True, text=True)
    p = r.stdout.strip().split("\n")[1].split()
    return {"total": int(p[1]), "used": int(p[2]), "free": int(p[3])}

# ── Network ──────────────────────────────────────────────────────────────────

_net_prev = None

def _read_net():
    stats = {}
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            p = line.split(); iface = p[0].rstrip(":")
            if iface != "lo":
                stats[iface] = (int(p[1]), int(p[9]))   # rx_bytes, tx_bytes
    return stats

def network():
    global _net_prev
    now   = time.time()
    stats = _read_net()
    result = {"interfaces": {}}
    if _net_prev:
        prev, pt = _net_prev
        dt = max(now - pt, 0.001)
        for iface, (rx, tx) in stats.items():
            if iface in prev:
                result["interfaces"][iface] = {
                    "rx_bytes": rx, "tx_bytes": tx,
                    "rx_rate":  max(0, round((rx - prev[iface][0]) / dt)),
                    "tx_rate":  max(0, round((tx - prev[iface][1]) / dt)),
                }
    else:
        for iface, (rx, tx) in stats.items():
            result["interfaces"][iface] = {"rx_bytes": rx, "tx_bytes": tx, "rx_rate": 0, "tx_rate": 0}
    _net_prev = (stats, now)
    return result

# ── Load / Uptime ─────────────────────────────────────────────────────────────

def load_avg():
    with open("/proc/loadavg") as f: p = f.read().split()
    return [float(p[0]), float(p[1]), float(p[2])]

def uptime():
    with open("/proc/uptime") as f: return float(f.read().split()[0])

def cpu_count():
    try:
        n = 0
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("processor"): n += 1
        return n
    except: return 1

def hostname():
    try:
        with open("/proc/sys/kernel/hostname") as f: return f.read().strip()
    except: return "unknown"

# ── HTTP handler ──────────────────────────────────────────────────────────────

_HOSTNAME  = hostname()
_CPU_COUNT = cpu_count()

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = {
            "cpu":      cpu_percent(),
            "memory":   memory(),
            "disk":     disk(),
            "network":  network(),
            "load":     load_avg(),
            "uptime":   uptime(),
            "cpus":     _CPU_COUNT,
            "hostname": _HOSTNAME,
            "ts":       time.time(),
        }
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type",  "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()

    def log_message(self, *_): pass     # silent

# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print(f"[VPS Monitor Agent]  host={_HOSTNAME}  cpus={_CPU_COUNT}  port={PORT}")
    print(f"Listening on  http://0.0.0.0:{PORT}/")
    print("Stop with Ctrl+C\n")
    with http.server.HTTPServer(("0.0.0.0", PORT), Handler) as srv:
        srv.serve_forever()
