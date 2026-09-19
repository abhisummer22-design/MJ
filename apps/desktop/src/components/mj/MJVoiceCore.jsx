// React wrapper for MJ Voice Core (React 18/19, Vite).
// Put mj-core.mjs next to this file.
//
//   <MJVoiceCore state={phase} inputStream={micStream} outputNode={ttsGain} options={{ controls: false }} />
//
// Changed for the MJ dashboard: a `dormant` prop (MJ is unavailable, so idle scatters into particles).
// See the note at the top of mj-core.mjs.
//
import { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef } from 'react';
import MJCore from './mj-core.mjs';

const MJVoiceCore = forwardRef(function MJVoiceCore(
  { state, dormant, inputStream, outputNode, config, options, onPhase, className, style },
  ref
) {
  const hostRef = useRef(null);
  const apiRef = useRef(null);
  const onPhaseRef = useRef(onPhase);
  onPhaseRef.current = onPhase;

  // Mount once. Options are read at mount time only.
  useLayoutEffect(() => {
    const api = MJCore.mount(hostRef.current, { ...options, dormant: !!dormant, config: config ?? options?.config });
    apiRef.current = api;
    const off = api.on('phase', (p) => onPhaseRef.current && onPhaseRef.current(p));
    return () => { off(); api.destroy(); apiRef.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Full imperative API via ref: ref.current.setOutputLevel(0.4), ref.current.openSettings(), ...
  useImperativeHandle(ref, () => new Proxy({}, { get: (_, key) => apiRef.current && apiRef.current[key] }), []);

  useEffect(() => { if (apiRef.current && state) apiRef.current.setState(state); }, [state]);
  useEffect(() => { if (apiRef.current) apiRef.current.setDormant(!!dormant); }, [dormant]);
  useEffect(() => { if (apiRef.current && inputStream) return apiRef.current.attachInput(inputStream); }, [inputStream]);
  useEffect(() => { if (apiRef.current && outputNode) return apiRef.current.attachOutput(outputNode); }, [outputNode]);
  useEffect(() => { if (apiRef.current && config) apiRef.current.setConfig(config); }, [config]);

  return <div ref={hostRef} className={className} style={{ width: '100%', height: '100%', ...style }} />;
});

export default MJVoiceCore;
