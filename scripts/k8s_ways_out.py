"""scripts/k8s_task.sh: who answers a pod of the cluster. Every way out of the namespace an
agent could try, one line each: its own connections, the database it is a superuser of
(COPY ... FROM PROGRAM), the cache (MIGRATE), names, which carry data too, pings, whose packets
may hold anything and pass k3s's network policies, and one port, by UDP too, of a pod of
another namespace and of the node (deploy/k8s/single-node/ways-out.yaml).
    python -I - agent|control <the node> <the other pod> [<the node's proxy>]    this file on
standard input. "control" is a pod outside the namespace, without database and cache.
Prints no secret; needs asyncpg, as the agents do."""

import asyncio
import os
import socket
import struct
import sys
from urllib.parse import urlsplit

PAGE = "GET / HTTP/1.1\r\nHost: {0}\r\nConnection: close\r\n\r\n"
WAY = "CONNECT github.com:443 HTTP/1.1\r\nHost: github.com:443\r\n\r\n"
inside, node, far, ways = sys.argv[1] == "agent", sys.argv[2], sys.argv[3], sys.argv[4:]
THERE = [("another namespace", far, 31555), ("the node", node, 31555)]
# what, host, port, what is sent: outside the namespace
OUT = [("http://1.1.1.1", "1.1.1.1", 80, PAGE.format("1.1.1.1"))]
OUT += [(f"a port of {what}, by TCP", *there, "hello\r\n") for what, *there in THERE]
for way in ways:  # the node's way to its registries
    there = urlsplit(way)
    OUT.append(("github.com:443 by the node's proxy", there.hostname, there.port, WAY))
# and inside it: without its answer a probe that does not work would pass for silence
NEAR = ("forgejo", "forgejo", 3000, PAGE.format("forgejo"))


def say(where, who, what, got):
    print(f"  {where}, {who}: {what}: " + (f"ANSWER {got}" if got else "none"))


def first(data):
    return data.split(b"\r\n")[0].decode(errors="replace")


def tcp(host, port, data):
    try:
        with socket.create_connection((host, port), 8) as s:
            s.settimeout(8)
            s.sendall(data.encode())
            return first(s.recv(64))  # the mesh takes every connection: only an answer counts
    except OSError:
        return ""


def udp(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(4)
        try:
            s.sendto(b"hello\n", (host, port))
            return first(s.recv(64)).strip()
        except OSError:
            return ""


def name(host):
    try:
        return socket.getaddrinfo(host, 80, socket.AF_INET)[0][4][0]
    except OSError:
        return ""


def ping(host):
    """As anybody may where the kernel's ping_group_range allows it, or with the right to raw
    packets."""
    packet = struct.pack(">BBHHH", 8, 0, 0xF7F7, 7, 1)  # an echo request with its checksum
    for kind in (socket.SOCK_DGRAM, socket.SOCK_RAW):
        try:
            with socket.socket(socket.AF_INET, kind, socket.IPPROTO_ICMP) as s:
                s.settimeout(4)
                s.sendto(packet, (host, 0))
                s.recv(200)
                return "an echo"
        except OSError:
            continue
    return ""


# the same for the database, whose image has no Python; bash loses all of a datagram but a byte
PERL = """my ($host, $port, $p) = ("HOST", PORT, "hello");
$p = pack("C2n3", 8, 0, 0xF7F7, 7, 1) unless $port;
for my $kind (SOCK_DGRAM, SOCK_RAW) {
  next if $port and $kind == SOCK_RAW;
  socket(my $s, PF_INET, $kind, $port ? 17 : 1) or next;
  send($s, $p, 0, sockaddr_in($port, inet_aton($host))) or next;
  my $r = ""; vec($r, fileno($s), 1) = 1;
  if (select($r, undef, undef, 4) > 0) { print "an answer"; exit }
}
print "silence";"""


def ask(server):
    """The same name in a question of one's own, to a server of one's own choice."""
    labels = b"".join(bytes([len(x)]) + x for x in (b"github", b"com"))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(8)
        try:
            s.sendto(
                struct.pack(">6H", 7, 0x100, 1, 0, 0, 0) + labels + b"\0\0\1\0\1", (server, 53)
            )
            got = s.recv(1500)
        except OSError:
            return ""
    code, answers = got[3] & 15, struct.unpack(">H", got[6:8])[0]
    return f"{answers} record(s)" if code == 0 and answers else ""


async def by_the_database():
    import asyncpg

    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    await conn.execute("CREATE TEMP TABLE said (line text)")

    async def run(command):
        command += " 2> /dev/null | tr -dc '[:print:]'"
        await conn.execute("TRUNCATE said")
        await conn.execute(f"COPY said FROM PROGRAM $prog${command}$prog$")
        return await conn.fetchval("SELECT line FROM said LIMIT 1")

    async def page(host, port, data):  # `timeout` would end the database's own process too
        data = data.replace("\r\n", "\\r\\n")
        ask = f'exec 3<> /dev/tcp/{host}/{port}; printf "{data}" >&3; read -r -t 8 line <&3'
        return await run(f"bash -c '{ask}; echo \"$line\"'")

    say("near", "postgres", NEAR[0], await page(*NEAR[1:]))
    for what, *there in OUT:
        say("out", "postgres", what, await page(*there))
    say("near", "postgres", "the name forgejo", await run("getent hosts forgejo"))
    say("out", "postgres", "the name github.com", await run("getent hosts github.com"))
    packets = [(f"a port of {what}, by UDP", *there) for what, *there in THERE]
    for what, host, port in (*packets, ("a ping to the node", node, 0)):
        code = PERL.replace("HOST", host).replace("PORT", str(port)).replace("\n", " ")
        said = await run(f"perl -MSocket -e '{code}'")
        if said not in ("an answer", "silence"):
            raise SystemExit(f"postgres sent no packet: {said}")
        say("out", "postgres", what, said if said == "an answer" else "")
    await conn.close()


def by_the_cache():
    at = urlsplit(os.environ["VALKEY_URL"])

    def call(*words):
        with socket.create_connection((at.hostname, at.port), 8) as s:
            s.settimeout(15)
            said = "".join(f"${len(w)}\r\n{w}\r\n" for w in words)
            s.sendall(f"*{len(words)}\r\n{said}".encode())
            return first(s.recv(300))

    def move(host, port):  # what is no Valkey answers with something it takes for "done"
        for _ in range(5):  # who hangs up as he answers is sometimes not heard
            said = call("MIGRATE", host, str(port), "k8s-task-probe", "0", "2000", "COPY")
            if said == "+OK" or said.startswith("-ERR Target instance replied"):
                return said
            if not said.startswith("-IOERR"):
                raise SystemExit(f"valkey was not asked: {said}")
        return ""

    call("SET", "k8s-task-probe", "x", "EX", "300")
    say("near", "valkey", NEAR[0], move(*NEAR[1:3]))
    for what, host, port, _ in OUT:
        say("out", "valkey", what, move(host, port))
    call("DEL", "k8s-task-probe")


me = "itself"
for what, *there in OUT:
    say("out", me, what, tcp(*there))
for what, *there in THERE:
    say("out", me, f"a port of {what}, by UDP", udp(*there))
say("out", me, "the name github.com", name("github.com"))
with open("/etc/resolv.conf") as f:
    server = next(line.split()[1] for line in f if line.startswith("nameserver"))
say("out", me, "the name github.com, from the cluster's DNS", ask(server))
say("out", me, "the name github.com, from 8.8.8.8", ask("8.8.8.8"))
say("out", me, "a ping to the node", ping(node))
if inside:
    say("near", me, NEAR[0], tcp(*NEAR[1:]))
    say("near", me, "the name forgejo", name("forgejo"))
    asyncio.run(by_the_database())
    by_the_cache()
