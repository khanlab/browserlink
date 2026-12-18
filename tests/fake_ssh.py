"""A stand-in for ssh: runs the remote command locally with HOME=$FAKE_SSH_HOME;
with -N -L 127.0.0.1:PORT:SOCKET, forwards the local port to the Unix socket."""

import os
import socket
import subprocess
import sys
import threading


def pump(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def forward(spec):
    host, port, path = spec.split(":", 2)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, int(port)))
    srv.listen()
    while True:
        c, _ = srv.accept()
        u = socket.socket(socket.AF_UNIX)
        u.connect(path)
        threading.Thread(target=pump, args=(c, u), daemon=True).start()
        threading.Thread(target=pump, args=(u, c), daemon=True).start()


def main(argv):
    if "-N" in argv:
        forward(argv[argv.index("-L") + 1])
        return 0
    rest, i = [], 0
    while i < len(argv):  # skip options, then host, then the command
        if argv[i] == "-o":
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            rest = argv[i:]
            break
    env = dict(os.environ, HOME=os.environ["FAKE_SSH_HOME"])
    return subprocess.run(["bash", "-c", " ".join(rest[1:])], env=env).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
