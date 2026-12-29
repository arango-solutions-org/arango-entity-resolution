#!/usr/bin/env bash
# Measure ways of writing edges, on one server and on a sharded cluster, and write
# docs/benchmark_results_edge_loading.json. Needs Docker with about 10 GB free.
# Everything it starts is named aer-edge-bench* and is removed when it ends.
#
#   scripts/benchmarks/edge_loading/run.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
N=aer-edge-bench
OUT=docs/benchmark_results_edge_loading.json
IMAGE=arangodb:3.12

cleanup() {
    docker ps -aq --filter "name=^$N" | xargs docker rm -f -v >/dev/null 2>&1 || true
    docker network rm $N >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup
rm -f "$OUT"
docker network create $N >/dev/null
docker build -q -t $N-client -f scripts/benchmarks/edge_loading/Dockerfile . >/dev/null

# name, memory in MB, arangod options. Without a limit each server plans for all of
# Docker's memory, and a cluster on one machine then runs out of it.
server() {
    local name=$N-$1 memory=$2
    shift 2
    docker run -d --name "$name" --network $N --memory "${memory}m" --memory-swap "${memory}m" \
        -e ARANGODB_OVERRIDE_DETECTED_TOTAL_MEMORY=$((memory * 85 / 100))M --entrypoint arangod $IMAGE \
        --server.authentication=false --server.endpoint tcp://0.0.0.0:8529 \
        --database.directory /var/lib/arangodb3 "$@" >/dev/null
}
bench() {
    docker run --rm --name $N-client --network $N --memory 2g -v "$PWD:/repo" -w /repo \
        -e PYTHONPATH=/repo/src $N-client \
        python scripts/benchmarks/edge_loading/benchmark.py --output "$OUT" "$@"
}

server single 7680
bench --host $N-single --label single-server --edges 1000000 --repeats 3
bench --host $N-single --label single-server --edges 100000 --repeats 1 --group upsert
bench --host $N-single --label single-server --edges 1000000 --repeats 1 --group large_transactions
docker rm -f -v $N-single >/dev/null

AGENCY=tcp://$N-agent:8529
server agent 512 --agency.activate true --agency.size 1 --agency.supervision true \
    --agency.my-address "$AGENCY" --agency.endpoint "$AGENCY"
sleep 5
for i in 1 2 3; do
    server db$i 2560 --cluster.agency-endpoint "$AGENCY" --cluster.my-role DBSERVER \
        --cluster.my-address tcp://$N-db$i:8529
done
server coordinator 1536 --cluster.agency-endpoint "$AGENCY" --cluster.my-role COORDINATOR \
    --cluster.my-address tcp://$N-coordinator:8529
cluster=(--host $N-coordinator --label sharded-cluster --shards 3 --replication 2)
bench "${cluster[@]}" --edges 1000000 --repeats 3
bench "${cluster[@]}" --edges 100000 --repeats 1 --group upsert
bench "${cluster[@]}" --edges 1000000 --repeats 1 --group large_transactions
killed=$(docker inspect $N-db{1,2,3} --format '{{.State.OOMKilled}}' | grep -c true || true)
python3 - "$OUT" "$killed" <<'EOF'
import json, sys
results = json.load(open(sys.argv[1]))
results["runs"][-1]["db_servers_killed_for_lack_of_memory"] = int(sys.argv[2])
open(sys.argv[1], "w").write(json.dumps(results, indent=2) + "\n")
EOF
