import socket
import struct
import time


class MQTTException(Exception):
    pass


def _to_bytes(s):
    if s is None:
        return None
    if isinstance(s, str):
        return s.encode("utf-8")
    return s


def _str_field(s):
    s = _to_bytes(s)
    return struct.pack("!H", len(s)) + s


class MQTTClient:

    def __init__(self, client_id, server, port=0, user=None, password=None,
                 keepalive=0, ssl=False, ssl_params=None):
        if port == 0:
            port = 8883 if ssl else 1883
        self.client_id = _to_bytes(client_id)
        self.sock = None
        self.server = server
        self.port = port
        self.ssl = ssl
        self.ssl_params = ssl_params if ssl_params is not None else {}
        self.pid = 0
        self.cb = None
        self.user = _to_bytes(user)
        self.pswd = _to_bytes(password)
        self.keepalive = keepalive
        self.lw_topic = None
        self.lw_msg = None
        self.lw_qos = 0
        self.lw_retain = False

    def _recv_len(self):
        n = 0
        sh = 0
        while True:
            b = self.sock.read(1)[0]
            n |= (b & 0x7F) << sh
            if not (b & 0x80):
                return n
            sh += 7

    # Some TLS frontends (e.g. HiveMQ Cloud) drop connections when an MQTT
    # packet is split across many small TLS records, so each MQTT control
    # packet must go to the wire in a single sock.write() call.
    def _write_packet(self, header_first_byte, remaining):
        sz = len(remaining)
        assert sz < 268435456
        out = bytearray([header_first_byte])
        while sz > 0x7F:
            out.append((sz & 0x7F) | 0x80)
            sz >>= 7
        out.append(sz)
        out.extend(remaining)
        self._write_all(out)

    def _write_all(self, data, chunk=512, limit_ms=6000, gap_ms=60):
        """Write every byte. A TLS socket on the Pico may take only part of a
        large write (or stall while lwIP's buffer is full); the old single
        write() silently dropped the rest, which desynced the MQTT stream.
        Small chunks also keep each TLS record small. CONNECT (< 512 bytes)
        still goes out in one write, which HiveMQ needs.
        The short pause between chunks stops lwIP from merging them into
        full-size 1460-byte segments: some home networks silently drop those
        (MTU black hole) while smaller packets get through."""
        mv = memoryview(data)
        n = 0
        t0 = time.ticks_ms()
        while n < len(mv):
            w = self.sock.write(mv[n:n + chunk])
            if not w:
                if time.ticks_diff(time.ticks_ms(), t0) > limit_ms:
                    raise OSError(110)
                time.sleep_ms(5)
                continue
            n += w
            if n < len(mv):
                time.sleep_ms(gap_ms)

    def set_callback(self, f):
        self.cb = f

    def set_last_will(self, topic, msg, retain=False, qos=0):
        assert 0 <= qos <= 2
        assert topic
        self.lw_topic = _to_bytes(topic)
        self.lw_msg = _to_bytes(msg)
        self.lw_qos = qos
        self.lw_retain = retain

    def connect(self, clean_session=True):
        self.last_rx = time.ticks_ms()
        self.sock = socket.socket()
        self._raw = self.sock
        # Bound the TCP connect + TLS handshake + CONNACK so a broker that never
        # answers raises OSError(ETIMEDOUT) instead of hanging forever.
        try:
            self.sock.settimeout(15)
        except Exception:
            pass
        addr = socket.getaddrinfo(self.server, self.port)[0][-1]
        self.sock.connect(addr)
        try:
            # send each chunk as its own (small) segment, if this MicroPython allows it
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        if self.ssl:
            import ssl
            # HiveMQ Cloud (and other multi-tenant TLS frontends) use SNI to
            # route to the correct cluster. Without server_hostname the
            # connection lands on a default backend that returns CONNACK=5.
            params = dict(self.ssl_params)
            params.setdefault("server_hostname", self.server)
            self.sock = ssl.wrap_socket(self.sock, **params)

        flags = (1 << 1) if clean_session else 0
        if self.user is not None:
            flags |= 0xC0
        if self.lw_topic:
            flags |= 0x04 | ((self.lw_qos & 0x03) << 3)
            if self.lw_retain:
                flags |= 0x20
        assert self.keepalive < 65536

        # Variable header: protocol name length (2) + "MQTT" + level + flags + keepalive
        var_header = (
            bytes([0x00, 0x04])
            + bytes([ord("M"), ord("Q"), ord("T"), ord("T")])
            + bytes([0x04, flags & 0xFF,
                     (self.keepalive >> 8) & 0xFF,
                     self.keepalive & 0xFF])
        )
        payload = _str_field(self.client_id)
        if self.lw_topic:
            payload += _str_field(self.lw_topic) + _str_field(self.lw_msg)
        if self.user is not None:
            payload += _str_field(self.user) + _str_field(self.pswd)

        self._write_packet(0x10, var_header + payload)

        resp = self.sock.read(4)
        if not resp or len(resp) < 4:
            raise MQTTException("short CONNACK: %r" % (resp,))
        assert resp[0] == 0x20 and resp[1] == 0x02
        if resp[3] != 0:
            raise MQTTException(resp[3])
        self._blocking()               # back to blocking mode, with a time limit
        return resp[2] & 1

    def _blocking(self):
        # Blocking mode, but bounded: if the link stalls, a read or write raises
        # OSError(ETIMEDOUT) after 4 s and the caller reconnects, instead of
        # hanging until the 8 s watchdog resets the board.
        self.sock.setblocking(True)
        try:
            self._raw.settimeout(4)
        except Exception:
            pass

    def disconnect(self):
        self.sock.write(bytes([0xE0, 0x00]))
        self.sock.close()

    def ping(self):
        self.sock.write(bytes([0xC0, 0x00]))

    def publish(self, topic, msg, retain=False, qos=0):
        topic = _to_bytes(topic)
        msg = _to_bytes(msg)
        first = 0x30 | (qos << 1) | (1 if retain else 0)
        body = _str_field(topic)
        if qos > 0:
            self.pid += 1
            pid = self.pid
            body += struct.pack("!H", pid)
        body += msg
        self._write_packet(first, body)
        if qos == 1:
            while True:
                op = self.wait_msg()
                if op == 0x40:
                    sz_buf = self.sock.read(1)
                    assert sz_buf[0] == 0x02
                    rcv_pid = self.sock.read(2)
                    rcv_pid = (rcv_pid[0] << 8) | rcv_pid[1]
                    if pid == rcv_pid:
                        return
        elif qos == 2:
            assert 0

    def subscribe(self, topic, qos=0):
        assert self.cb is not None, "Subscribe callback is not set"
        topic = _to_bytes(topic)
        self.pid += 1
        body = struct.pack("!H", self.pid) + _str_field(topic) + bytes([qos])
        self._write_packet(0x82, body)
        while True:
            op = self.wait_msg()
            if op == 0x90:
                resp = self.sock.read(4)
                rcv_pid = (resp[1] << 8) | resp[2]
                assert rcv_pid == self.pid
                if resp[3] == 0x80:
                    raise MQTTException(resp[3])
                return

    # Wait for a single incoming MQTT message and process it.
    # Subscribed messages are delivered to a callback previously
    # set by .set_callback() method. Other (internal) MQTT
    # messages processed internally.
    def wait_msg(self):
        res = self.sock.read(1)
        self._blocking()
        if res is None:
            return None
        if res == bytes():
            raise OSError(-1)
        self.last_rx = time.ticks_ms()   # anything from the broker (incl. PINGRESP) = alive
        if res[0] == 0xD0:  # PINGRESP
            sz = self.sock.read(1)[0]
            assert sz == 0
            return None
        op = res[0]
        if (op & 0xF0) != 0x30:
            return op
        sz = self._recv_len()
        topic_len = self.sock.read(2)
        topic_len = (topic_len[0] << 8) | topic_len[1]
        topic = self.sock.read(topic_len)
        sz -= topic_len + 2
        pid = 0
        if op & 0x06:
            pid_buf = self.sock.read(2)
            pid = (pid_buf[0] << 8) | pid_buf[1]
            sz -= 2
        msg = self.sock.read(sz)
        self.cb(topic, msg)
        if (op & 0x06) == 0x02:
            ack = bytearray([0x40, 0x02, 0x00, 0x00])
            struct.pack_into("!H", ack, 2, pid)
            self.sock.write(bytes(ack))
        elif (op & 0x06) == 0x04:
            assert 0

    # Checks whether a pending message from server is available.
    # If not, returns immediately with None. Otherwise, does
    # the same processing as wait_msg.
    def check_msg(self):
        self.sock.setblocking(False)
        return self.wait_msg()
