import requests
from requests import post

# ruleid: request-without-timeout
requests.get("https://rates.example/today")

# ruleid: request-without-timeout
post("https://hooks.example/paid", json={"order": 7})

# ok: request-without-timeout
requests.get("https://rates.example/today", timeout=5)

# ok: request-without-timeout
requests.codes.get("ok")


def with_options(url, **options):
    # ok: request-without-timeout
    return requests.request("GET", url, **options)


def through_a_session(url):
    session = requests.Session()
    # ruleid: request-without-timeout
    session.put(url, data=b"")
    # ok: request-without-timeout
    session.put(url, data=b"", timeout=(3, 30))
    # ok: request-without-timeout
    session.close()
