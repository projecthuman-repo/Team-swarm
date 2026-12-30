"""Each service of the profile: it takes a write, and holds nothing of an earlier run.
Run twice (the full stage and the verify command), each time against new ones."""

import asyncio
import hashlib
import hmac
import os
import time

import asyncpg
import httpx
import nats
import valkey

ENV = os.environ


def test_postgres():
    async def run():
        db = await asyncpg.connect(ENV["DATABASE_URL"])
        left = await db.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")
        await db.execute("CREATE TABLE left_here (n int)")
        await db.execute("CREATE EXTENSION vector; CREATE EXTENSION age")
        names = await db.fetchval(
            "SELECT string_agg(extname, ' ' ORDER BY extname) FROM pg_extension"
        )
        version = await db.fetchval("SHOW server_version_num")
        await db.close()
        return left, names, int(version) // 10000

    assert asyncio.run(run()) == (0, "age plpgsql vector", 16)


def test_valkey():
    store = valkey.Valkey.from_url(ENV["VALKEY_URL"])
    assert store.dbsize() == 0
    assert store.set("left", "here") and store.get("left") == b"here"


def test_nats():
    async def run():
        nc = await nats.connect(ENV["NATS_URL"])
        js = nc.jetstream()
        before = (await js.account_info()).streams
        await js.add_stream(name="LEFT", subjects=["left.>"])
        ack = await js.publish("left.here", b"x")
        await nc.close()
        return before, ack.seq

    assert asyncio.run(run()) == (0, 1)


def s3(method: str, path: str, body: bytes = b"") -> httpx.Response:
    base, region = ENV["AWS_ENDPOINT_URL_S3"], ENV["AWS_REGION"]
    now = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    scope = f"{now[:8]}/{region}/s3/aws4_request"
    digest = hashlib.sha256(body).hexdigest()
    head = {"host": base.partition("://")[2], "x-amz-content-sha256": digest, "x-amz-date": now}
    lines = "".join(f"{k}:{v}\n" for k, v in head.items())
    asked = f"{method}\n{path}\n\n{lines}\n{';'.join(head)}\n{digest}"
    text = f"AWS4-HMAC-SHA256\n{now}\n{scope}\n{hashlib.sha256(asked.encode()).hexdigest()}"
    key = b"AWS4" + ENV["AWS_SECRET_ACCESS_KEY"].encode()
    for part in (*scope.split("/"), text):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    head["authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={ENV['AWS_ACCESS_KEY_ID']}/{scope}, "
        f"SignedHeaders=host;x-amz-content-sha256;x-amz-date, Signature={key.hex()}"
    )
    return httpx.request(method, base + path, content=body, headers=head, timeout=30)


def test_seaweedfs():
    assert b"<Name>left</Name>" not in s3("GET", "/").content
    assert s3("PUT", "/left").status_code == 200
    assert s3("PUT", "/left/here", b"x").status_code == 200
    assert s3("GET", "/left/here").content == b"x"
    unsigned = httpx.get(ENV["AWS_ENDPOINT_URL_S3"] + "/left/here")
    assert unsigned.status_code == 403


def test_apicurio():
    api = ENV["APICURIO_URL"] + "/apis/registry/v3"
    assert httpx.get(f"{api}/search/artifacts").json()["count"] == 0
    new = {
        "artifactId": "note",
        "artifactType": "PROTOBUF",
        "firstVersion": {
            "content": {
                "content": 'syntax = "proto3"; message Note { string body = 1; }',
                "contentType": "application/x-protobuf",
            }
        },
    }
    made = httpx.post(f"{api}/groups/left/artifacts", json=new, timeout=30)
    assert made.status_code == 200, made.text
    assert httpx.get(f"{api}/search/artifacts").json()["count"] == 1
    assert httpx.get(ENV["SCHEMA_REGISTRY_URL"] + "/subjects").status_code == 200


def test_openbao():
    head = {"X-Vault-Token": ENV["BAO_TOKEN"]}
    url = ENV["BAO_ADDR"] + "/v1/secret/data/left"
    assert httpx.get(url, headers=head).status_code == 404
    assert httpx.post(url, headers=head, json={"data": {"x": "here"}}).status_code == 200
    assert httpx.get(url, headers=head).json()["data"]["data"] == {"x": "here"}
    assert httpx.get(url).status_code == 403
