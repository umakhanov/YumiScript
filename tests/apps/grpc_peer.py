"""The other side of tests/apps/test_grpc.py on grpcio (an independent implementation).  Run with a Python that has grpcio and grpcio-tools:
    grpc_peer.py server PROTO_DIR           prints http://127.0.0.1:PORT and serves shop.v1.Orders like tests/apps/yus/grpc_server.yus
    grpc_peer.py client PROTO_DIR ADDRESS [CA_FILE]     calls every method of a server and prints one JSON line per result
    grpc_peer.py parts PROTO_DIR ADDRESS    sends messages in several parts, whose meaning protobuf itself computes, and prints how many came back right"""
import json
import random
import sys
import tempfile
import time
from concurrent import futures

import grpc
from grpc_tools import protoc

mode, protos = sys.argv[1:3]
out = tempfile.mkdtemp(prefix="grpc_peer_")
assert protoc.main(["protoc", "-I" + protos, "-I" + protoc.__file__.rsplit("/", 1)[0] + "/_proto", "--python_out=" + out, "--grpc_python_out=" + out, "shop.proto", "parts/common.proto"]) == 0
sys.path.insert(0, out)
import shop_pb2 as pb  # noqa: E402
import shop_pb2_grpc as rpc  # noqa: E402

LIMIT = [("grpc.max_receive_message_length", 4194304), ("grpc.max_send_message_length", 8388608)]
CODES = {c.value[0]: c for c in grpc.StatusCode}


class Orders(rpc.OrdersServicer):
    def Echo(self, request, context):
        return request

    def Nothing(self, request, context):
        return request

    def Fail(self, request, context):
        if request.text == "throw":
            context.abort(grpc.StatusCode.UNKNOWN, "the handler failed")
        context.set_trailing_metadata((("x-reason-bin", bytes([0, 255, 7])),))
        context.abort(CODES[request.count], "status %d: é 100%% \n end" % request.count)

    def Slow(self, request, context):
        end = time.time() + request.count / 1000
        while time.time() < end and context.is_active():
            time.sleep(0.01)
        return pb.Total(sum=1, messages=int(context.time_remaining() is not None))

    def List(self, request, context):
        context.send_initial_metadata((("x-kind", "list"),))
        for i in range(request.count):
            yield pb.Item(name="item %d" % i, count=-i)
        context.set_trailing_metadata((("x-sent", str(request.count)),))

    def Collect(self, requests, context):
        numbers = [r.count for r in requests]
        return pb.Total(sum=sum(numbers), messages=len(numbers))

    def Chat(self, requests, context):
        for r in requests:
            if r.text == "stop":
                context.abort(grpc.StatusCode.ABORTED, "asked to stop")
            yield pb.Query(count=r.count * 2, text="re: " + r.text)


def serve():
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=32), options=LIMIT)
    rpc.add_OrdersServicer_to_server(Orders(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    print("http://127.0.0.1:%d" % port, flush=True)
    server.wait_for_termination()


def say(name, f):
    try:
        print(json.dumps([name, f()]), flush=True)
    except grpc.RpcError as e:
        print(json.dumps([name, e.code().name, e.details()]), flush=True)


def order():
    o = pb.Order(id=-2**63, name="hé 世 \U0001F600", status=pb.Order.LOST, stock={"a": 1, "": -2}, cash=pb.Order.Cash(coins=5), discount=0, data=bytes([0, 255, 128]),
                 deltas=[0, -1, 1, 2**63 - 1, -2**63], prices=[1.5, -0.0, 1e300, 5e-324, float("inf")], weight=0.1, big=2**64 - 1, f32=2**32 - 1, sf64=-2**63, paid=True, tags=["", "x"],
                 history=[0, 1, 77, -1])
    o.items.add(name="tea", count=-3, s32=-5, f64=2**64 - 1, price=0.1, u=2**32 - 1)
    o.items.add()
    o.by_number[-7].name = "seven"
    o.at.seconds = 1700000000
    o.at.nanos = 5
    o.address.street = "Main"
    o.address.floor = 4
    o.address.kind = 0
    o.address.codes.extend([1, 300])
    o.previous.id = 1
    return o


def call(address, ca=None):
    target = address.split("//")[1]
    channel = grpc.secure_channel(target, grpc.ssl_channel_credentials(open(ca, "rb").read()), options=LIMIT) if ca else grpc.insecure_channel(target, options=LIMIT)
    stub = rpc.OrdersStub(channel)
    q = pb.Query
    say("echo", lambda: stub.Echo(order(), timeout=20) == order())
    say("empty", lambda: stub.Echo(pb.Order(), timeout=20) == pb.Order())
    say("nothing", lambda: str(stub.Nothing(pb.google_dot_protobuf_dot_empty__pb2.Empty(), timeout=20)))

    def listed(n):
        c = stub.List(q(count=n), timeout=60)
        names = [i.name for i in c]
        return [len(names), names[-1:], dict(c.initial_metadata()).get("x-kind"), dict(c.trailing_metadata()).get("x-sent")]
    say("list", lambda: listed(3))
    say("list_none", lambda: listed(0))
    say("list_many", lambda: listed(5000))
    say("collect", lambda: stub.Collect((pb.Item(count=i) for i in range(5000)), timeout=60).sum)
    say("chat", lambda: [[m.text, m.count] for m in stub.Chat(iter([q(count=3, text="one"), q(count=5, text="three")]), timeout=20)])
    say("chat_stop", lambda: [m.text for m in stub.Chat(iter([q(count=3, text="stop")]), timeout=20)])
    for code in (1, 3, 5, 7, 8, 16):
        say("fail_%d" % code, lambda: str(stub.Fail(q(count=code), timeout=20)))
    say("fail_throw", lambda: str(stub.Fail(q(text="throw"), timeout=20)))
    say("fail_bug", lambda: str(stub.Fail(q(text="bug"), timeout=20)))
    try:
        stub.Fail(q(count=5), timeout=20)
    except grpc.RpcError as e:
        print(json.dumps(["binary_trailer", list(dict(e.trailing_metadata())["x-reason-bin"])]))
    say("deadline", lambda: str(stub.Slow(q(count=3000), timeout=0.2)))
    say("in_time", lambda: stub.Slow(q(count=20), timeout=5).messages)
    say("unknown_method", lambda: str(channel.unary_unary("/shop.v1.Orders/None")(b"", timeout=20)))
    say("unknown_service", lambda: str(channel.unary_unary("/x.Y/Z")(b"", timeout=20)))
    say("bad_message", lambda: str(channel.unary_unary("/shop.v1.Orders/Echo")(b"\x0a\xff", timeout=20)))
    say("gzip", lambda: str(stub.Nothing(pb.google_dot_protobuf_dot_empty__pb2.Empty(), timeout=20, compression=grpc.Compression.Gzip)))
    begin = time.time()
    jobs = [stub.Slow.future(q(count=1000), timeout=20) for _ in range(20)]
    say("together", lambda: [sum(j.result().sum for j in jobs), time.time() - begin < 10.0])
    data = bytes(i % 251 for i in range(3000000))
    say("large", lambda: stub.Echo(pb.Order(data=data), timeout=60).data == data)
    say("too_large", lambda: len(stub.Echo(pb.Order(data=data + data), timeout=60).data))
    say("after", lambda: str(stub.Nothing(pb.google_dot_protobuf_dot_empty__pb2.Empty(), timeout=20)))


def some(r, depth=0):
    """a random part of an order"""
    o = pb.Order()
    for field in r.sample(["id", "name", "items", "status", "stock", "by_number", "card", "cash", "discount", "at", "data", "deltas", "prices", "weight", "address", "previous", "big", "tags", "paid", "history"], r.randrange(6)):
        if field in ("id", "discount"):
            setattr(o, field, r.randrange(-9, 9))
        elif field in ("name", "card"):
            setattr(o, field, r.choice(["", "é", "word"]))
        elif field == "items":
            o.items.add(name=r.choice("ab"), count=r.randrange(-3, 3))
        elif field == "status":
            o.status = r.choice([0, 1, -1])
        elif field == "stock":
            o.stock[r.choice("abc")] = r.randrange(5)
        elif field == "by_number":
            o.by_number[r.randrange(3)].count = r.randrange(5)
        elif field == "cash":
            o.cash.coins = r.randrange(3)
        elif field == "at":
            o.at.seconds = r.randrange(5)
        elif field == "data":
            o.data = bytes(r.randrange(256) for _ in range(r.randrange(4)))
        elif field in ("deltas", "history"):
            getattr(o, field).extend([r.randrange(3) for _ in range(r.randrange(4))])
        elif field == "prices":
            o.prices.append(r.random())
        elif field == "weight":
            o.weight = r.randrange(4) / 4
        elif field == "address":
            o.address.codes.append(r.randrange(400))
            if r.random() < .5:
                o.address.street = r.choice(["", "Main"])
            if r.random() < .5:
                o.address.floor = r.randrange(5)
        elif field == "previous" and depth < 4:
            o.previous.CopyFrom(some(r, depth + 1))
        elif field == "big":
            o.big = r.randrange(2**64)
        elif field == "tags":
            o.tags.append(r.choice(["", "x"]))
        elif field == "paid":
            o.paid = r.random() < .5
    return o


def told(o):
    """an optional field of proto2 with a default: YumiScript gives the default and sends it back, so only its value counts here, not whether it was there"""
    if o.HasField("address"):
        o.address.floor, o.address.kind = o.address.floor, o.address.kind
    if o.HasField("previous"):
        told(o.previous)
    return o


def parts(address):
    channel = grpc.insecure_channel(address.split("//")[1], options=LIMIT)
    echo = channel.unary_unary("/shop.v1.Orders/Echo")
    r, right = random.Random(20261224), 0
    for turn in range(400):
        sent = b"".join(some(r).SerializePartialToString() for _ in range(r.randrange(1, 9)))
        want, got = pb.Order(), pb.Order()
        want.ParseFromString(sent + b"\x7a\x02\x0a\x00") if b"\x7a" in sent else want.ParseFromString(sent)
        got.ParseFromString(echo(sent + b"\x7a\x02\x0a\x00" if b"\x7a" in sent else sent, timeout=20))
        if told(got) == told(want):
            right += 1
        else:
            print("sent", sent.hex(), "\nwant", want, "\ngot", got)
            break
    print(right, "right")


{"server": serve, "client": call, "parts": parts}[mode](*sys.argv[3:])
