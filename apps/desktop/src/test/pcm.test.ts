import { describe, it, expect } from "vitest";
import { floatTo16BitPCM, int16ToFloat32, downsampleBuffer } from "../audio/pcm";

describe("floatTo16BitPCM", () => {
  it("converts full-scale positive and negative values", () => {
    const out = floatTo16BitPCM(new Float32Array([1, -1, 0]));
    expect(out[0]).toBe(0x7fff);
    expect(out[1]).toBe(-0x8000);
    expect(out[2]).toBe(0);
  });

  it("clamps out-of-range input instead of wrapping", () => {
    const out = floatTo16BitPCM(new Float32Array([2, -2]));
    expect(out[0]).toBe(0x7fff);
    expect(out[1]).toBe(-0x8000);
  });
});

describe("int16ToFloat32", () => {
  it("is the inverse of floatTo16BitPCM at the extremes", () => {
    const original = new Float32Array([1, -1, 0]);
    const roundTripped = int16ToFloat32(floatTo16BitPCM(original));
    expect(roundTripped[0]).toBeCloseTo(1, 3);
    expect(roundTripped[1]).toBeCloseTo(-1, 3);
    expect(roundTripped[2]).toBe(0);
  });

  it("round-trips arbitrary values within quantization error", () => {
    const original = new Float32Array([0.5, -0.25, 0.1]);
    const roundTripped = int16ToFloat32(floatTo16BitPCM(original));
    for (let i = 0; i < original.length; i++) {
      expect(roundTripped[i]).toBeCloseTo(original[i], 3);
    }
  });
});

describe("downsampleBuffer", () => {
  it("returns the same buffer when rates match", () => {
    const input = new Float32Array([0.1, 0.2, 0.3]);
    expect(downsampleBuffer(input, 16000, 16000)).toBe(input);
  });

  it("throws if asked to upsample", () => {
    expect(() => downsampleBuffer(new Float32Array(10), 16000, 48000)).toThrow();
  });

  it("produces the expected output length for a 48000->16000 (3:1) conversion", () => {
    const input = new Float32Array(4800); // 100ms at 48kHz
    const output = downsampleBuffer(input, 48000, 16000);
    expect(output.length).toBe(1600); // 100ms at 16kHz
  });

  it("averages a constant signal to the same constant", () => {
    const input = new Float32Array(4800).fill(0.5);
    const output = downsampleBuffer(input, 48000, 16000);
    for (const sample of output) {
      expect(sample).toBeCloseTo(0.5, 5);
    }
  });

  it("preserves a DC offset across a non-integer ratio", () => {
    const input = new Float32Array(4410).fill(0.3); // 44100->16000 is not an integer ratio
    const output = downsampleBuffer(input, 44100, 16000);
    expect(output.length).toBeCloseTo(1600, -1);
    for (const sample of output) {
      expect(sample).toBeCloseTo(0.3, 5);
    }
  });
});
