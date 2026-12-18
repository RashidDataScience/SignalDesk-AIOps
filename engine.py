"""Feature definitions and dependency-free inference for the exported decision tree."""
import math
import struct

# Limits for the two latency columns come from the supplied simulator dictionary.
FEATURES = [
    {"key": "cpu_usage_pct", "label": "CPU usage", "unit": "%", "max": 100},
    {"key": "memory_usage_pct", "label": "Memory usage", "unit": "%", "max": 100},
    {"key": "disk_latency_ms", "label": "Disk latency", "unit": "ms"},
    {"key": "network_latency_ms", "label": "Network latency", "unit": "ms", "max": 800},
    {"key": "db_query_latency_ms", "label": "Database query latency", "unit": "ms"},
    {"key": "request_rate_rps", "label": "Request rate", "unit": "req/s"},
    {"key": "response_time_ms", "label": "Response time", "unit": "ms", "max": 2500},
    {"key": "error_rate_pct", "label": "Error rate", "unit": "%", "max": 100},
    {"key": "pod_restarts", "label": "Pod restarts", "unit": "count", "integer": True},
    {"key": "queue_depth", "label": "Queue depth", "unit": "jobs", "integer": True},
]
KEYS = [item["key"] for item in FEATURES]
LABELS = {
    "normal": "Normal",
    "high_cpu": "High CPU",
    "memory_leak": "Memory leak",
    "database_bottleneck": "Database bottleneck",
    "disk_overload": "Disk overload",
    "network_congestion": "Network congestion",
    "traffic_overload": "Traffic overload",
    "kubernetes_pod_failure": "Kubernetes pod failure",
    "application_crash": "Application crash",
}
CLASSES = list(LABELS)
FORMAT_VERSION = 1


def prepare_inputs(raw, medians):
    """Validate typed values. Explicit nulls use the stored training median."""
    if not isinstance(raw, dict) or set(raw) != set(KEYS):
        raise ValueError("Send one value or null for each of the ten telemetry fields.")
    values, filled = [], []
    for spec in FEATURES:
        key, label = spec["key"], spec["label"]
        number = raw[key]
        if number is None:
            number = medians[key]
            filled.append(key)
        else:
            if isinstance(number, bool) or not isinstance(number, (float, int)):
                raise ValueError(f"{label} must be a number.")
            if not 0 <= number <= 3.4028234e38 or not math.isfinite(number):
                raise ValueError(f"{label} must be a finite, nonnegative model input.")
            if "max" in spec and number > spec["max"]:
                raise ValueError(f"{label} must be at most {spec['max']} {spec['unit']}.")
            if spec.get("integer") and number % 1:
                raise ValueError(f"{label} must be a whole number.")
        values.append(number)
    if len(filled) == len(KEYS):
        raise ValueError("Enter at least one telemetry reading.")
    return values, filled


def classify(model, raw):
    values, filled = prepare_inputs(raw, model["medians"])
    # scikit-learn compares float32 inputs with double-precision tree thresholds.
    values32 = [struct.unpack("!f", struct.pack("!f", value))[0] for value in values]
    path = []
    index = 0
    while True:
        node = model["nodes"][index]
        if "class_id" in node:
            return {"label": CLASSES[node["class_id"]], "matching": node["matching"],
                    "support": node["support"], "path": path, "imputed": filled}
        j = node["feature"]
        left = values32[j] <= node["threshold"]
        path.append({"key": KEYS[j], "value": values[j], "threshold": node["threshold"],
                     "operator": "<=" if left else ">"})
        index = node["left"] if left else node["right"]
