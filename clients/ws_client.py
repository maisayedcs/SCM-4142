"""Usage: TOKEN=... python clients/ws_client.py [resourceId] [ws://localhost:8000/ws]
Keeps one connection open and prints every message."""
import asyncio
import json
import os
import sys

from websockets.asyncio.client import connect


async def main():
    resource = sys.argv[1] if len(sys.argv) > 1 else "4142-R1"
    url = sys.argv[2] if len(sys.argv) > 2 else "ws://localhost:8000/ws"
    headers = {"Authorization": f"Bearer {os.environ['TOKEN']}"}
    async with connect(url, additional_headers=headers) as socket:
        await socket.send(json.dumps({"action": "subscribe", "resourceId": resource}))
        async for message in socket:
            print(message, flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
