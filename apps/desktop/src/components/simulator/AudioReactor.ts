export interface AudioData {
  bass: number;       // 0 to 1
  mid: number;        // 0 to 1
  treble: number;     // 0 to 1
  overall: number;    // 0 to 1
}

export class AudioReactor {
  private audioCtx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private microphoneStream: MediaStream | null = null;
  private dataArray: Uint8Array | null = null;
  public isListening = false;
  private synthPhase = 0;

  public async startMicrophone(): Promise<boolean> {
    try {
      if (typeof window === 'undefined' || !navigator?.mediaDevices?.getUserMedia) {
        this.isListening = false;
        return false;
      }

      if (this.audioCtx && this.audioCtx.state === 'suspended') {
        await this.audioCtx.resume();
      }

      if (!this.audioCtx) {
        const AudioContextClass =
          window.AudioContext ||
          (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        if (!AudioContextClass) {
          this.isListening = false;
          return false;
        }
        this.audioCtx = new AudioContextClass();
      }

      this.microphoneStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const source = this.audioCtx.createMediaStreamSource(this.microphoneStream);
      this.analyser = this.audioCtx.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.smoothingTimeConstant = 0.8;

      source.connect(this.analyser);
      this.dataArray = new Uint8Array(this.analyser.frequencyBinCount);
      this.isListening = true;
      return true;
    } catch {
      this.isListening = false;
      return false;
    }
  }

  public stopMicrophone(): void {
    if (this.microphoneStream) {
      this.microphoneStream.getTracks().forEach((track) => track.stop());
      this.microphoneStream = null;
    }
    if (this.audioCtx && this.audioCtx.state !== 'closed') {
      try {
        this.audioCtx.close().catch(() => {});
      } catch {
        // Ignore audio close failures
      }
      this.audioCtx = null;
    }
    this.analyser = null;
    this.dataArray = null;
    this.isListening = false;
  }

  public dispose(): void {
    this.stopMicrophone();
  }

  public getAudioData(time: number): AudioData {
    if (this.isListening && this.analyser && this.dataArray) {
      this.analyser.getByteFrequencyData(this.dataArray as unknown as Uint8Array<ArrayBuffer>);
      const binCount = this.analyser.frequencyBinCount;

      // Bass: lower 15%
      let bassSum = 0;
      const bassBins = Math.max(1, Math.floor(binCount * 0.15));
      for (let i = 0; i < bassBins; i++) {
        bassSum += this.dataArray[i];
      }
      const bass = (bassSum / bassBins) / 255;

      // Mid: middle 40%
      let midSum = 0;
      const midStart = bassBins;
      const midBins = Math.max(1, Math.floor(binCount * 0.4));
      for (let i = midStart; i < midStart + midBins; i++) {
        midSum += this.dataArray[i];
      }
      const mid = (midSum / midBins) / 255;

      // Treble: upper 45%
      let trebleSum = 0;
      const trebleStart = midStart + midBins;
      const trebleBins = Math.max(1, binCount - trebleStart);
      for (let i = trebleStart; i < binCount; i++) {
        trebleSum += this.dataArray[i];
      }
      const treble = (trebleSum / trebleBins) / 255;

      const overall = bass * 0.5 + mid * 0.3 + treble * 0.2;
      return { bass, mid, treble, overall };
    }

    // Synthetic rhythmic pulse beat (simulating heartbeat / atmospheric rhythm)
    this.synthPhase = time * 2.5;
    const beat = Math.pow(Math.max(0, Math.sin(this.synthPhase)), 6);
    const subBeat = Math.pow(Math.max(0, Math.sin(this.synthPhase * 2 + 1.0)), 4) * 0.4;
    const wave = (Math.sin(time * 1.2) + 1) * 0.15;

    const synthBass = Math.min(1, beat + subBeat + wave * 0.5);
    const synthMid = (Math.sin(time * 3.4) + 1) * 0.35 + synthBass * 0.3;
    const synthTreble = (Math.cos(time * 5.1) + 1) * 0.3 + synthBass * 0.2;

    return {
      bass: synthBass,
      mid: synthMid,
      treble: synthTreble,
      overall: synthBass * 0.6 + synthMid * 0.4,
    };
  }
}
