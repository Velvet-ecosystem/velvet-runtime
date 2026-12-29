#!/bin/sh
set -eu
kit=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
runtime=$(cd "$1" && pwd)
export NAV_SRC=$(cd "$2/src" && pwd)
export NAV_PYTHON="${3:-$(command -v python3)}"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export PYTHONPATH="$runtime:$NAV_SRC"
(cd "$runtime" && python3 -m pytest -q tests/test_edge_runtime.py tests/test_token_replay_ledger.py tests/test_resource_coordinator.py)
(cd "$NAV_SRC/.." && python3 -m pytest -q tests/test_edge_store.py tests/test_world_store.py)
python3 -m pytest -q "$kit/recovery_cases.py"
python3 "$kit/bench_hive.py"
