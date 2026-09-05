/**
 * Pure PCM conversion helpers for the voice pipeline. Kept dependency-free and free of any
 * Web Audio API calls so they can run in a plain unit test - the parts of this feature that
 * are actually possible to verify without a real microphone and speakers.
 */

/** Float32 samples in [-1, 1] -> 16-bit signed PCM, clamped. */
export function floatTo16BitPCM(input: Float32Array): Int16Array {
  const output = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = Math.max(-1, Math.min(1, input[i]));
    output[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return output;
}

/** 16-bit signed PCM -> Float32 samples in [-1, 1]. Inverse of floatTo16BitPCM. */
export function int16ToFloat32(input: Int16Array): Float32Array {
  const output = new Float32Array(input.length);
  for (let i = 0; i < input.length; i++) {
    output[i] = input[i] / (input[i] < 0 ? 0x8000 : 0x7fff);
  }
  return output;
}

/**
 * Downsample by averaging input samples into each output sample's window. A microphone's
 * native rate (typically 48000Hz) needs converting to the 16000Hz Live's input expects -
 * simple block-averaging rather than a full FIR filter, which is what browser PCM-capture
 * examples commonly use for this exact case and is enough at this rate ratio (3:1).
 */
export function downsampleBuffer(buffer: Float32Array, inputSampleRate: number, outputSampleRate: number): Float32Array {
  if (outputSampleRate === inputSampleRate) {
    return buffer;
  }
  if (outputSampleRate > inputSampleRate) {
    throw new Error("downsampleBuffer: output rate must not exceed input rate");
  }

  const ratio = inputSampleRate / outputSampleRate;
  const newLength = Math.round(buffer.length / ratio);
  const result = new Float32Array(newLength);

  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < newLength) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accumulator = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i++) {
      accumulator += buffer[i];
      count++;
    }
    result[offsetResult] = count > 0 ? accumulator / count : 0;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}
