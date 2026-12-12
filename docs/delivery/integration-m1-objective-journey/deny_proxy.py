"""Records every proxied request (host) and refuses it with 403. Evidence that nothing left loopback."""
import socketserver, sys, json, time
LOG = sys.argv[2]
class H(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline(4096).decode("latin-1").strip()
        with open(LOG, "a") as f:
            f.write(json.dumps({"t": time.time(), "request": line.split(" ")[:2]}) + "\n")
        self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
class S(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
S(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
