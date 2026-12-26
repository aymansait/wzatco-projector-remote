package com.projremote;

import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.concurrent.atomic.AtomicInteger;

public class AdbClient {
    private static final int A_CNXN = 0x4e584e43;
    private static final int A_AUTH  = 0x48545541;
    private static final int A_OPEN  = 0x4e45504f;
    private static final int A_OKAY  = 0x59414b4f;
    private static final int A_CLSE  = 0x45534c43;
    private static final int A_WRTE  = 0x45545257;

    private Socket socket;
    private DataInputStream in;
    private DataOutputStream out;
    private final AtomicInteger localId = new AtomicInteger(100);
    private int maxData = 256 * 1024;

    public synchronized void connect(String host, int port) throws Exception {
        disconnect();
        socket = new Socket();
        socket.connect(new InetSocketAddress(host, port), 8000);
        socket.setSoTimeout(15000);
        in = new DataInputStream(new BufferedInputStream(socket.getInputStream()));
        out = new DataOutputStream(new BufferedOutputStream(socket.getOutputStream()));
        // CNXN
        byte[] payload = "host::\0".getBytes("UTF-8");
        sendPacket(A_CNXN, 0x01000000, maxData, payload);
        // read response
        while (true) {
            Header h = readHeader();
            byte[] data = readData(h.dataLen);
            if (h.command == A_CNXN) {
                // ok
                return;
            } else if (h.command == A_AUTH) {
                throw new Exception("Device requires authentication (RSA). This app does not support pairing yet.");
            } else if (h.command == A_CLSE) {
                throw new Exception("Connection closed by device");
            } else {
                // skip
            }
        }
    }

    public synchronized String shell(String cmd) throws Exception {
        if (socket == null) throw new Exception("Not connected");
        int lid = localId.incrementAndGet();
        byte[] payload = ("shell:" + cmd + "\0").getBytes("UTF-8");
        sendPacket(A_OPEN, lid, 0, payload);
        // handshake
        boolean opened = false;
        StringBuilder outBuf = new StringBuilder();
        long deadline = System.currentTimeMillis() + 15000;
        while (System.currentTimeMillis() < deadline) {
            Header h = readHeader();
            byte[] data = readData(h.dataLen);
            if (h.command == A_OKAY) {
                if (!opened) {
                    opened = true;
                    // channel opened; no extra ack needed
                }
            } else if (h.command == A_WRTE) {
                if (data.length > 0) outBuf.append(new String(data, "UTF-8"));
                // ack: arg0 = our local id (h.arg1), arg1 = device id (h.arg0)
                sendPacket(A_OKAY, h.arg1, h.arg0, new byte[0]);
            } else if (h.command == A_CLSE) {
                // acknowledge close
                try { sendPacket(A_CLSE, h.arg1, h.arg0, new byte[0]); } catch (Exception ignore) {}
                break;
            }
        }
        return outBuf.toString();
    }

    public synchronized void disconnect() {
        try { if (socket != null) socket.close(); } catch (Exception e) {}
        socket = null; in = null; out = null;
    }

    public boolean isConnected() { return socket != null && socket.isConnected() && !socket.isClosed(); }

    private void sendPacket(int cmd, int arg0, int arg1, byte[] data) throws IOException {
        ByteBuffer b = ByteBuffer.allocate(24 + data.length).order(ByteOrder.LITTLE_ENDIAN);
        b.putInt(cmd);
        b.putInt(arg0);
        b.putInt(arg1);
        b.putInt(data.length);
        b.putInt(crc32(data));
        b.putInt(cmd ^ 0xffffffff);
        b.put(data);
        out.write(b.array());
        out.flush();
    }

    private Header readHeader() throws IOException {
        Header h = new Header();
        h.command = in.readInt();
        h.arg0 = in.readInt();
        h.arg1 = in.readInt();
        h.dataLen = in.readInt();
        h.dataCrc = in.readInt();
        h.magic = in.readInt();
        return h;
    }

    private byte[] readData(int len) throws IOException {
        byte[] data = new byte[len];
        if (len > 0) in.readFully(data);
        return data;
    }

    private int crc32(byte[] data) {
        java.util.zip.CRC32 c = new java.util.zip.CRC32();
        c.update(data);
        return (int) c.getValue();
    }

    private static class Header {
        int command, arg0, arg1, dataLen, dataCrc, magic;
    }
}
