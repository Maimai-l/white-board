"""问白板服务一块白板上有几笔、有没有重复：python count.py <端口> <白板编号>。check.sh 用。"""

import asyncio
import json
import sys

import aiohttp


async def main(port, board):
    async with (
        aiohttp.ClientSession() as session,
        session.ws_connect(f"ws://127.0.0.1:{port}/ws", max_msg_size=0) as ws,
    ):
        hello = {"t": "hello", "v": 2, "client": "count", "space": "", "board": board, "readonly": True}
        await ws.send_json({**hello, "since": 0, "epoch": None, "device": "count", "follow": True})
        await ws.receive_json()
        await ws.send_json({"t": "open", "board": board, "since": 0, "epoch": None, "readonly": True})
        async for message in ws:
            answer = json.loads(message.data)
            if answer.get("board", {}) and answer["t"] in ("init", "switch") and answer["board"]["id"] == board:
                ids = [stroke["id"] for stroke in answer["strokes"]]
                print(f"{len(ids)} {len(set(ids))}")
                return
            if answer["t"] == "error":
                sys.exit(f"打不开 {board}：{answer}")


asyncio.run(asyncio.wait_for(main(int(sys.argv[1]), sys.argv[2]), 10))
