// Shared FD21C wire framing primitives (CRC16-CCITT-FALSE, sync "FD").
// Used by both the CONTROL bootloader updater (serial.js) and native v1 link (fd21c.js).

export const SYNC = Object.freeze([0x46, 0x44]);
export const PROTOCOL_VERSION = 1;
export const MAX_PAYLOAD = 256;

export function crc16(bytes) {
  let crc = 0xffff;
  for (const byte of bytes) {
    crc ^= byte << 8;
    for (let bit = 0; bit < 8; bit += 1) {
      crc = ((crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0)) & 0xffff;
    }
  }
  return crc;
}

export function buildFrame({ kind = 0, sequence, command, status = 0, payload = new Uint8Array() }) {
  if (!Number.isInteger(sequence) || sequence < 0 || sequence > 0xffff) {
    throw new RangeError('sequence must be a 16-bit integer');
  }
  if (payload.length > MAX_PAYLOAD) throw new RangeError('payload too large');

  const frame = new Uint8Array(10 + payload.length + 2);
  frame[0] = SYNC[0];
  frame[1] = SYNC[1];
  frame[2] = PROTOCOL_VERSION;
  frame[3] = kind & 0xff;
  frame[4] = sequence & 0xff;
  frame[5] = (sequence >> 8) & 0xff;
  frame[6] = command & 0xff;
  frame[7] = status & 0xff;
  frame[8] = payload.length & 0xff;
  frame[9] = (payload.length >> 8) & 0xff;
  frame.set(payload, 10);

  const crc = crc16(frame.subarray(2, frame.length - 2));
  frame[frame.length - 2] = crc & 0xff;
  frame[frame.length - 1] = (crc >> 8) & 0xff;
  return frame;
}
