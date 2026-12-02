import os
import socket
import uvicorn


def find_available_port(host: str = "127.0.0.1", start_port: int = 8000, max_tries: int = 20) -> int:
    for port in range(start_port, start_port + max_tries):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((host, port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    raise RuntimeError(f"No available port found in range {start_port}-{start_port + max_tries - 1}")


if __name__ == "__main__":
    host = os.environ.get("TRANSITOPS_HOST", "127.0.0.1")
    requested_port = int(os.environ.get("TRANSITOPS_PORT", "8000"))
    port = find_available_port(host, requested_port)
    if port != requested_port:
        print(f"Port {requested_port} is in use or restricted; starting TransitOps on http://{host}:{port}")
    else:
        print(f"Starting TransitOps on http://{host}:{port}")
    uvicorn.run("backend.main:app", host=host, port=port, reload=True)
