#!/bin/bash
#
# Runs the python client tests against a local node that uses the AMS code in the working tree
#
#   Started by `make local-test`, which passes its settings in the environment:
#       LOG_DIR         directory the logs of the AMS server and the node are written to
#       ARGS            passed on to pytest (make python-test)
#       RUN_VIA_DOCKER  if set, run the node with Docker Compose instead of make run
#
#   Starts the local AMS server and the node (make run) in the background, waits for both to be
#   ready, runs the tests against the node, and stops both however the script ends. The node must
#   already be built (make) unless run with Docker, and nothing else may be listening on the ports
#   of either.
#

set -u
cd "$(dirname "$0")/.." # targets/slideruleearth, where the makefile is

NODE_PORT=9081 # app_port of the node
STARTUP_TIMEOUT=300 # seconds

NODE_URL="http://localhost:${NODE_PORT}"

mkdir -p "$LOG_DIR"

# ###############################
# Process Management
# ###############################

pids=()
docker_node_started=false

# start a command in the background, in its own process group so that all of it can be stopped
start() {
    local log=$1; shift
    setsid "$@" > "$log" 2>&1 < /dev/null &
    pids+=($!)
}

# stop every process group that was started, forcibly if it does not exit in time
stop() {
    local pid
    if [[ "$docker_node_started" == true ]]; then
        docker compose stop sliderule >> "$LOG_DIR/node.log" 2>&1 || echo "Failed to stop the Docker node; see $LOG_DIR/node.log" >&2
    fi
    for pid in "${pids[@]}"; do kill -TERM -- "-$pid" 2>/dev/null; done
    for _ in $(seq 1 20); do
        local running=0
        for pid in "${pids[@]}"; do kill -0 -- "-$pid" 2>/dev/null && running=1; done
        [ $running -eq 0 ] && return
        sleep 0.5
    done
    for pid in "${pids[@]}"; do kill -KILL -- "-$pid" 2>/dev/null; done
}

trap stop EXIT
trap 'exit 130' INT TERM

# ###############################
# Readiness
# ###############################

ams_ready() {
    curl -s -o /dev/null "$AMS_LAMBDA_ENDPOINT/" # any http response means the server is listening
}

node_ready() {
    curl -sf -o /dev/null -X GET -d "{}" "$NODE_URL/source/health"
}

# wait for a service to be ready, failing if its process exits or it takes too long
wait_for() {
    local name=$1 check=$2 pid=$3 log=$4
    local start_time=$SECONDS
    until $check; do
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "$name exited before it was ready; last lines of $log:" >&2
            tail -20 "$log" >&2
            exit 1
        fi
        if (( SECONDS - start_time > STARTUP_TIMEOUT )); then
            echo "$name was not ready after ${STARTUP_TIMEOUT}s; see $log" >&2
            exit 1
        fi
        sleep 1
    done
    echo "$name is ready ($(( SECONDS - start_time ))s)"
}

# ###############################
# Main
# ###############################

if [[ -n "${RUN_VIA_DOCKER:-}" ]]; then
    running_node=$(docker compose ps --status running --status paused --status restarting -q sliderule) || exit 1
    if [[ -n "$running_node" ]]; then
        echo "The Docker Compose sliderule service is already running" >&2
        exit 1
    fi
fi

eval "$(aws configure export-credentials --format env)"

echo "Starting the local AMS server; log in $LOG_DIR/ams-local.log"
start "$LOG_DIR/ams-local.log" make --no-print-directory ams-local
wait_for "local AMS server" ams_ready "${pids[-1]}" "$LOG_DIR/ams-local.log"

echo "Starting the node; log in $LOG_DIR/node.log"
if [[ -n "${RUN_VIA_DOCKER:-}" ]]; then
    docker_node_started=true
    if ! docker compose up -d sliderule > "$LOG_DIR/node.log" 2>&1; then
        echo "Failed to start the Docker node; last lines of $LOG_DIR/node.log:" >&2
        tail -20 "$LOG_DIR/node.log" >&2
        exit 1
    fi
    start "$LOG_DIR/node.log" docker compose logs --follow sliderule
else
    start "$LOG_DIR/node.log" make --no-print-directory run AMS_LAMBDA_ENDPOINT="$AMS_LAMBDA_ENDPOINT"
fi
wait_for "node" node_ready "${pids[-1]}" "$LOG_DIR/node.log"

make --no-print-directory python-test DOMAIN="localhost:$NODE_PORT" CLUSTER=None ARGS="$ARGS"
