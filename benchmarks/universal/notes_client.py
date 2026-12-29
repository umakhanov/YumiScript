# A client of the gRPC service of notes.proto.  Argument: its address.
import sys

import grpc
import notes_pb2 as pb
import notes_pb2_grpc as rpc

with grpc.insecure_channel(sys.argv[1].removeprefix("http://")) as channel:
    notes = rpc.NotesStub(channel)
    for text in ["tea", "milk"]:
        print(notes.Add(pb.Note(text=text, tags=["shop"]), timeout=5).id)
    for note in notes.List(pb.Query(tag="shop"), timeout=5):
        print(note.id, note.text)
    try:
        notes.Add(pb.Note(), timeout=5)
    except grpc.RpcError as problem:
        print(problem.code().name)
