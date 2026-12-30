"""MODEL_SERVER=host: forward this container's port 11434 to the Ollama on the
machine (deploy/compose.ollama-host.yaml). One listening port, one fixed
destination from the environment; what a client sends never chooses where it
goes. It rewrites one thing, the Host header. Standard library only."""

import asyncio
import os

TARGET = (os.environ["MODEL_SERVER_HOST"], int(os.environ["MODEL_SERVER_PORT"]))


async def request_head(reader: asyncio.StreamReader) -> bytes:
    """The request's head as the machine's Ollama takes it. Listening on its
    loopback, it answers 403 to a Host that is not local, and clients here say
    `ollama:11434`. One request per connection, so that every head is seen."""
    head = await reader.readuntil(b"\r\n\r\n")
    lines = [
        line
        for line in head[:-4].split(b"\r\n")
        if not line.lower().startswith((b"host:", b"connection:"))
    ]
    return b"\r\n".join([*lines, b"Host: localhost", b"Connection: close", b"", b""])


async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()  # the other direction may still be answering


OPEN: set = set()  # asyncio keeps no strong reference to a connection's task


async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    OPEN.add(asyncio.current_task())
    upstream, up = None, None
    try:
        head = await request_head(reader)
        up_reader, upstream = await asyncio.open_connection(*TARGET)
        upstream.write(head)
        up = asyncio.create_task(copy(reader, upstream))
        await copy(up_reader, writer)
    except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as err:
        print(f"model_forward: {TARGET[0]}:{TARGET[1]}: {err!r}", flush=True)
    finally:
        if up is not None:
            up.cancel()
            await asyncio.gather(up, return_exceptions=True)
        for w in (writer, upstream):
            if w is not None:
                w.close()
        OPEN.discard(asyncio.current_task())


async def main() -> None:
    server = await asyncio.start_server(
        serve, "0.0.0.0", int(os.environ.get("LISTEN_PORT", "11434"))
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
