#!/bin/bash
# Auto-restart wrapper for Takhedrology bot
# Restarts the bot if it crashes, with exponential backoff
# Uses PID file to prevent multiple instances
# Ensures verified restart by checking process liveness and startup logs

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

export PATH="/root/.local/bin:$PATH"
source .venv/bin/activate
set -a && source .env && set +a

PIDFILE="/tmp/takhedrology.pid"
MAX_RETRIES=10
RETRY_DELAY=5

cleanup() {
    echo "$(date) - Bot stopped by user (SIGINT/SIGTERM)" >> bot.log
    pkill -P $$ 2>/dev/null || true
    rm -f "$PIDFILE"
    exit 0
}
trap cleanup SIGINT SIGTERM EXIT

# Function to check if a process is alive (not zombie/dead)
is_process_alive() {
    local pid="$1"
    if ! kill -0 "$pid" 2>/dev/null; then
        return 1
    fi
    # Check if process is not a zombie
    local state
    state=$(cat "/proc/$pid/stat" 2>/dev/null | awk '{print $3}')
    [ "$state" != "Z" ]
}

# Function to stop a process gracefully
stop_process() {
    local pid="$1"
    echo "$(date) - Stopping process $pid..." >> bot.log
    kill -TERM "$pid" 2>/dev/null || true
    local timeout=10
    while [ $timeout -gt 0 ]; do
        if ! is_process_alive "$pid"; then
            return 0
        fi
        sleep 1
        timeout=$((timeout - 1))
    done
    # Force kill if still alive
    if is_process_alive "$pid"; then
        echo "$(date) - Force killing process $pid" >> bot.log
        kill -KILL "$pid" 2>/dev/null || true
        pkill -KILL -P "$pid" 2>/dev/null || true
    fi
    return 0
}

# Clean up any orphaned bot processes before starting fresh
pkill -f "$SCRIPT_DIR/main.py" 2>/dev/null || true

# Ensure only one instance is running
if [ -f "$PIDFILE" ]; then
    OLD_PID=$(cat "$PIDFILE" 2>/dev/null)
    if [ -n "$OLD_PID" ]; then
        if is_process_alive "$OLD_PID"; then
            echo "$(date) - Existing bot found (PID $OLD_PID). Attempting graceful stop." | tee -a bot.log
            stop_process "$OLD_PID"
            echo "$(date) - Old bot process stopped." | tee -a bot.log
        else
            echo "$(date) - Stale PID file found (PID $OLD_PID). Removing." >> bot.log
        fi
        rm -f "$PIDFILE"
    fi
fi

# Record our own PID for the new instance
echo $$ > "$PIDFILE"

retries=0
while [ $retries -lt $MAX_RETRIES ]; do
    echo "$(date) - Starting bot (attempt $((retries + 1))/$MAX_RETRIES)..." | tee -a bot.log

    # Only consider log lines produced by THIS attempt (ignore stale markers)
    LOG_OFFSET=$(stat -c "%s" bot.log 2>/dev/null || echo 0)

    # Run the bot in background so we can verify startup
    python main.py 2>&1 | tee -a bot.log &
    BOT_PID=$!

    # Poll up to 120s for startup markers (cold start can be slow on some devices)
    startup_ok=0
    for i in $(seq 1 120); do
        if ! is_process_alive "$BOT_PID"; then
            break
        fi
        if tail -c +"$((LOG_OFFSET + 1))" bot.log 2>/dev/null | grep -q "Bot started successfully"; then
            startup_ok=1
            break
        fi
        sleep 1
    done

    # Verify that the bot process is running
    if ! is_process_alive "$BOT_PID"; then
        echo "$(date) - Bot process failed to start." | tee -a bot.log
        exit_code=1
    # Verify that startup completed successfully by checking logs
    elif [ $startup_ok -eq 1 ]; then
        echo "$(date) - Bot startup verification succeeded." >> bot.log
        # Wait for the bot to exit (normal operation)
        wait "$BOT_PID"
        exit_code=$?
    else
        echo "$(date) - Bot startup verification failed. Recent log:" >> bot.log
        tail -n 20 bot.log >> bot.log
        # Terminate the bot to trigger a restart
        kill -TERM "$BOT_PID" 2>/dev/null || true
        sleep 2
        kill -KILL "$BOT_PID" 2>/dev/null || true
        echo "$(date) - Startup failed, cleaning up." | tee -a bot.log
        exit_code=1
    fi

    if [ $exit_code -eq 0 ]; then
        echo "$(date) - Bot exited cleanly (exit code 0)" >> bot.log
        break
    fi

    retries=$((retries + 1))
    echo "$(date) - Bot crashed (exit code $exit_code). Restarting in ${RETRY_DELAY}s..." | tee -a bot.log
    echo "$(date) - Bot crashed (exit code $exit_code). Retry $retries/$MAX_RETRIES" >> bot.log
    sleep $RETRY_DELAY

    # Exponential backoff, max 60s
    RETRY_DELAY=$((RETRY_DELAY * 2))
    if [ $RETRY_DELAY -gt 60 ]; then
        RETRY_DELAY=60
    fi
done

if [ $retries -ge $MAX_RETRIES ]; then
    echo "$(date) - Max retries reached. Giving up." | tee -a bot.log
    echo "$(date) - Max retries reached" >> bot.log
fi

rm -f "$PIDFILE"