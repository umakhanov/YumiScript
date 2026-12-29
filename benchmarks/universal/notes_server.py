# A gRPC service: adds notes, streams those with a tag.  Prints its address.  (notes_pb2*.py: python -m grpc_tools.protoc ... notes.proto)
from concurrent import futures

import grpc
import notes_pb2_grpc as rpc

notes = []


class Notes(rpc.NotesServicer):
    def Add(self, note, context):
        if not note.text:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "the text is empty")
        note.id = len(notes) + 1
        notes.append(note)
        return note

    def List(self, query, context):
        for note in notes:
            if not query.tag or query.tag in note.tags:
                yield note


server = grpc.server(futures.ThreadPoolExecutor())
rpc.add_NotesServicer_to_server(Notes(), server)
port = server.add_insecure_port("127.0.0.1:0")
server.start()
print("http://127.0.0.1:%d" % port, flush=True)
server.wait_for_termination()
