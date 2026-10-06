"""Remove acknowledged ASR backlog, preserving pending and unread entries.

Run inside the ASR worker container: python3 app/cleanup_asr_stream.py
"""
import time

import redis
from config import REDIS_HOST, REDIS_PORT, ASR_INPUT_STREAM_KEY

# Recompute the safe boundary atomically for every bounded trim. Keep the last
# delivered entry when no messages are pending; never trim an unread entry.
TRIM_ACKNOWLEDGED = """
local function before(a, b)
    local am, as = string.match(a, "^(%d+)%-(%d+)$")
    local bm, bs = string.match(b, "^(%d+)%-(%d+)$")
    if tonumber(am) ~= tonumber(bm) then return tonumber(am) < tonumber(bm) end
    return tonumber(as) < tonumber(bs)
end
if redis.call('EXISTS', KEYS[1]) == 0 then return 0 end
local groups = redis.call('XINFO', 'GROUPS', KEYS[1])
if #groups == 0 then return 0 end
local cutoff = nil
for _, group in ipairs(groups) do
    local name, delivered
    for i = 1, #group, 2 do
        if group[i] == 'name' then name = group[i + 1] end
        if group[i] == 'last-delivered-id' then delivered = group[i + 1] end
    end
    local pending = redis.call('XPENDING', KEYS[1], name)
    local boundary = delivered
    if pending[1] > 0 and before(pending[2], boundary) then boundary = pending[2] end
    if not cutoff or before(boundary, cutoff) then cutoff = boundary end
end
return redis.call('XTRIM', KEYS[1], 'MINID', '~', cutoff, 'LIMIT', 1000)
"""


def main():
    client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    trim = client.register_script(TRIM_ACKNOWLEDGED)
    total = 0
    while True:
        removed = trim(keys=[ASR_INPUT_STREAM_KEY])
        total += removed
        if not removed:
            break
        time.sleep(0.01)
    print(f"Removed {total} acknowledged input entries; pending and unread audio retained.")
    print("Approximate trimming may retain a small tail of acknowledged entries.")


if __name__ == "__main__":
    main()
