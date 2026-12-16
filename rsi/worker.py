"""Run one pure JavaScript helper. No host callbacks, filesystem or network API."""

import json
import sys
import quickjs

if __name__ == "__main__":
    req = json.load(sys.stdin)
    ctx = quickjs.Context()
    ctx.set_memory_limit(16 * 1024 * 1024)
    ctx.set_max_stack_size(256 * 1024)
    ctx.set_time_limit(0.25)
    try:
        fn = ctx.eval('(function(input,data){"use strict";\n' + req["code"] + "\n})")
        value = fn(ctx.parse_json(json.dumps(req["input"])), req["data"])
        print(
            value.json()
            if isinstance(value, quickjs.Object)
            else json.dumps(value, allow_nan=False)
        )
    except Exception as exc:
        sys.exit(str(exc)[:300])
