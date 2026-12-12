import socket, sys, threading, time, json
log = open(sys.argv[1], "a")
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 18080)); s.listen(50)
def h(c):
    try:
        data = c.recv(4096).decode("latin1", "replace")
        line = data.split("\r\n", 1)[0]
        log.write(json.dumps({"t": time.time(), "request_line": line}) + "\n"); log.flush()
        c.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    finally:
        c.close()
while True:
    c, _ = s.accept(); threading.Thread(target=h, args=(c,), daemon=True).start()
