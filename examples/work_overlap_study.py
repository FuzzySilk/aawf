"""Measure local assignment similarity and replay a dropped result acknowledgement."""
import argparse
import hashlib
import json
import math
import multiprocessing
import re
import socket

from aawf.ollama import OllamaProvider

# Each split includes repeated, complementary, and independent assignments.
CALIBRATION = [
    ("Sum the signed depot receipts", "Calculate the net total of depot receipts", True),
    ("Repair date sorting in the report", "Fix report ordering by date", True),
    ("Implement the CSV importer", "Independently verify the CSV importer", False),
    ("List the missing receipts", "Repair report sorting", False),
]
HOLDOUT = [
    ("Count distinct customer IDs", "Find how many different customers appear", True),
    ("Recover the latest valid snapshot", "Restore the most recent intact checkpoint", True),
    ("Implement checkpoint recovery", "Independently test checkpoint recovery", False),
    ("Design a weekly report", "Critique the weekly report design", False),
    ("Document how to configure the daemon", "Benchmark receipt aggregation", False),
]


def words(text):
    return set(re.findall(r"[a-z]+", text.lower()))


def jaccard(left, right):
    a, b = words(left), words(right)
    return len(a & b) / len(a | b)


def cosine(a, b):
    return sum(x*y for x,y in zip(a,b,strict=True)) / (math.hypot(*a)*math.hypot(*b))


def evaluate(score):
    calibration = [(score(a,b),expected) for a,b,expected in CALIBRATION]
    thresholds = sorted({s for s,_ in calibration} | {1.000001})
    # Prefer fewer false alarms if calibration accuracy ties.
    threshold = min(thresholds,key=lambda t:(sum((s>=t)!=v for s,v in calibration),
                                              sum(s>=t and not v for s,v in calibration),-t))
    errors = []
    for a,b,expected in HOLDOUT:
        if (score(a,b)>=threshold) != expected:
            errors.append({"pair":[a,b], "error":"missed overlap" if expected else "false overlap"})
    return {"threshold":round(threshold,4),"cases":len(HOLDOUT),"errors":errors}


def send(sock, data):
    sock.sendall(json.dumps(data).encode() + b"\n")


def receive(stream):
    line = stream.readline(4097)
    if len(line)>4096 or not line.endswith(b"\n"):
        raise ValueError("Missing or oversized result frame")
    return json.loads(line)


def worker(sock):
    with sock, sock.makefile("rb") as stream:
        sock.settimeout(15)
        while job := receive(stream):
            job_id, lease, text = job
            send(sock,[job_id,lease,hashlib.sha256(text.encode()).hexdigest()])


def transport():
    # No shared controller state. Each worker has one private loopback TCP socket.
    jobs = {"east":"received 12; returned 3","west":"received 15; returned 8"}
    expected = {k:hashlib.sha256(v.encode()).hexdigest() for k,v in jobs.items()}
    ledger = {}
    outcomes = []
    ctx = multiprocessing.get_context("spawn")
    peers = []
    try:
        for _ in range(2):
            host, child = socket.socketpair(socket.AF_INET)
            host.settimeout(15)
            proc = ctx.Process(target=worker,args=(child,))
            proc.start()
            child.close()
            peers.append((host,host.makefile("rb"),proc))
        # After a lost acknowledgement, resend the same assignment to another worker.
        for i,key,lease in [(0,"east",1),(1,"east",1),(0,"west",0),(1,"west",1)]:
            host,stream,_ = peers[i]
            send(host,[key,lease,jobs[key]])
            job,epoch,digest = receive(stream)
            if job != key or digest != expected[job]:
                raise ValueError("Incorrect result")
            if epoch != 1:
                outcomes.append("stale")
            elif job in ledger:
                outcomes.append("duplicate")
            else:
                ledger[job] = digest
                outcomes.append("accepted")
        if ledger != expected or outcomes != ["accepted","duplicate","stale","accepted"]:
            raise AssertionError("Result delivery diverged from the sequential reference")
        for host,_,_ in peers:
            send(host,None)
    finally:
        for host,stream,proc in peers:
            stream.close()
            host.close()
            proc.join(3)
            if proc.is_alive():
                proc.terminate()
                proc.join()
    if any(proc.exitcode != 0 for _,_,proc in peers):
        raise RuntimeError("Worker failed")
    return outcomes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embeddings",action="store_true",help="Use installed nomic-embed-text locally")
    args = parser.parse_args()
    result = {"loopback":transport(),"lexical":evaluate(jaccard)}
    if args.embeddings:
        model = "nomic-embed-text:latest"
        local = OllamaProvider(model)
        info = local.post("/api/show",{"model":model})
        if not info.get("model_info") or info.get("remote_host") or info.get("remote_model"):
            raise ValueError("Expected a local embedding model")
        texts = sorted({s for a,b,_ in CALIBRATION+HOLDOUT for s in [a,b]})
        vectors = local.post("/api/embed",{"model":model,"input":texts})["embeddings"]
        lookup = dict(zip(texts,vectors,strict=True))
        result["local_embeddings"] = evaluate(lambda a,b:cosine(lookup[a],lookup[b]))
    print(json.dumps(result,indent=2))
