"""scripts/k8s_node.sh: hands the connections of the cluster's node on to the proxy that
listens on this machine's loopback, where a container cannot reach it. One listening
address (the node's own network), one fixed destination, callers of that network only:
    k8s_forward.py <listen address> <port> <network> <proxy host> <proxy port>
Standard library only."""

import asyncio
import ipaddress
import sys

HERE, PORT, NETWORK, HOST, TO = sys.argv[1:6]
CALLERS = ipaddress.ip_network(NETWORK)
OPEN: set = set()  # asyncio keeps no strong reference to a connection's task


async def copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()  # the other direction may still be answering


async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    OPEN.add(asyncio.current_task())
    upstream = None
    try:
        if ipaddress.ip_address(writer.get_extra_info("peername")[0]) not in CALLERS:
            return
        up_reader, upstream = await asyncio.open_connection(HOST, int(TO))
        await asyncio.gather(copy(reader, upstream), copy(up_reader, writer))
    except OSError as err:
        print(f"k8s_forward: {err!r}", flush=True)
    finally:
        for w in (writer, upstream):
            if w is not None:
                w.close()
        OPEN.discard(asyncio.current_task())


async def main() -> None:
    server = await asyncio.start_server(serve, HERE, int(PORT))
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
