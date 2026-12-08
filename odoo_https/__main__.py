"""Read one JSON request from stdin, including credentials, and emit JSON."""
import json
import sys
from .client import Client

MAX_REQUEST = 1024 * 1024


def main():
    try:
        data = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(data) > MAX_REQUEST:
            raise ValueError("Request too large")
        request = json.loads(data)
        client = Client(request['url'], request['database'], request['allowlist'], request.get('timeout', 10))
        result = client.call(request['username'], request['password'], request['model'],
                             request['method'], request.get('args'), request.get('kwargs'))
        print(json.dumps(result, allow_nan=False))
        return 0
    except Exception:
        print('Request failed', file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
