"""CONNECT-only egress gate; fixed AliExpress domains and public destination IPs."""
import ipaddress
import select
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DOMAINS = ('aliexpress.com', 'alicdn.com', 'aliexpress-media.com')

def allowed_host(host):
    return any(host == d or host.endswith('.' + d) for d in DOMAINS)

def target(authority):
    host, port = authority.rsplit(':', 1)
    host = host.lower()
    if port != '443' or not allowed_host(host):
        raise ValueError('destination not permitted')
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    ips = [item[4][0] for item in addresses]
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError('non-public address refused')
    return ips[0], 443

class Handler(BaseHTTPRequestHandler):
    timeout = 15
    def do_CONNECT(self):
        try:
            dest = target(self.path)
            upstream = socket.create_connection(dest, timeout=10)
        except (ValueError, OSError):
            self.send_error(403, 'Destination refused or unavailable')
            return
        self.send_response(200, 'Connection established')
        self.end_headers()
        self.close_connection = True
        with upstream:
            sockets = [self.connection, upstream]
            deadline = time.monotonic() + 120
            try:
                while time.monotonic() < deadline:
                    ready, _, _ = select.select(sockets, [], [], 5)
                    for source in ready:
                        data = source.recv(65536)
                        if not data: return
                        (upstream if source is self.connection else self.connection).sendall(data)
            except OSError:
                return
    def log_message(self, fmt, *args):
        print(fmt % args, flush=True)

if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 3128), Handler).serve_forever()
