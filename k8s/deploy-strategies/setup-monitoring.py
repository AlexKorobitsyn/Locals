import json
import subprocess
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent

def run(*args, data=None, capture=False):
    p = subprocess.run(args, cwd=REPO, input=data, text=True, capture_output=True, timeout=360)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip())
    if capture:
        return p.stdout
    print(p.stdout.strip(), flush=True)

def main():
    releases = json.loads(run("helm", "list", "-n", "monitoring", "-o", "json", capture=True))
    releases = {r["name"]: r for r in releases}
    if not {"grafana", "vmsingle"} <= releases.keys():
        raise RuntimeError("Нужны существующие установки grafana и vmsingle в monitoring")
    values = json.loads(run("helm", "get", "values", "grafana", "-n", "monitoring", "-o", "json", capture=True)) or {}
    providers = values.get("dashboardProviders", {})
    config = providers.setdefault("dashboardproviders.yaml", {"apiVersion": 1, "providers": []})
    entries = config.setdefault("providers", [])
    provider = {"name": "deploy-strategies", "orgId": 1, "folder": "Locals", "type": "file", "disableDeletion": True, "editable": False, "options": {"path": "/var/lib/grafana/dashboards/deploy-strategies"}}
    entries[:] = [p for p in entries if p.get("name") != provider["name"]] + [provider]
    maps = values.get("dashboardsConfigMaps", {})
    maps["deploy-strategies"] = "locals-deploy-strategies-dashboard"
    overrides = ROOT / "monitoring/grafana-values.yaml"
    overrides.write_text(yaml.safe_dump({"dashboardProviders": providers, "dashboardsConfigMaps": maps}, sort_keys=False), encoding="utf-8")
    cm = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "locals-deploy-strategies-dashboard", "namespace": "monitoring"}, "data": {"deploy-strategies.json": (ROOT / "monitoring/grafana-dashboard.json").read_text(encoding="utf-8")}}
    run("kubectl", "apply", "-f", "-", data=json.dumps(cm))
    vm_version = releases["vmsingle"]["chart"].removeprefix("victoria-metrics-single-")
    grafana_version = releases["grafana"]["chart"].removeprefix("grafana-")
    run("helm", "upgrade", "vmsingle", "victoria-metrics-single", "--repo", "https://victoriametrics.github.io/helm-charts/", "--version", vm_version, "-n", "monitoring", "--reuse-values", "-f", str(REPO / "guide-vmsingle-values.yaml"), "--wait", "--timeout", "5m")
    deadline = time.monotonic() + 150
    while time.monotonic() < deadline:
        config_text = run("kubectl", "-n", "monitoring", "exec", "statefulset/vmsingle-victoria-metrics-single-server", "--", "cat", "/scrapeconfig/scrape.yml", capture=True)
        if "__meta_kubernetes_pod_label_version" in config_text:
            break
        time.sleep(2)
    else:
        raise RuntimeError("Обновлённая конфигурация сбора не появилась в поде VictoriaMetrics")
    run("kubectl", "-n", "locals", "exec", "deployment/app", "-c", "backend", "--", "python", "-c", 'import urllib.request; print("VictoriaMetrics reload:", urllib.request.urlopen("http://vmsingle-victoria-metrics-single-server.monitoring.svc.cluster.local:8428/-/reload", timeout=10).status)')
    current = json.loads(run("kubectl", "-n", "monitoring", "get", "configmap", "grafana", "-o", "json", capture=True))
    datasources = {name: yaml.safe_load(body) for name, body in current.get("data", {}).items() if name.endswith(".yaml") and "datasources" in (yaml.safe_load(body) or {})}
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", encoding="utf-8") as preserved:
        yaml.safe_dump({"datasources": datasources}, preserved)
        preserved.flush()
        run("helm", "upgrade", "grafana", "grafana", "--repo", "https://grafana-community.github.io/helm-charts", "--version", grafana_version, "-n", "monitoring", "--reuse-values", "-f", str(overrides), "-f", preserved.name, "--server-side=false", "--wait", "--timeout", "5m")
    print("Дашборд: http://localhost:3001/d/locals-deploy-strategies", flush=True)

if __name__ == "__main__":
    main()
