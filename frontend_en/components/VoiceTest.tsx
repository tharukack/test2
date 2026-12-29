"use client";

import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { formatTokenCount } from "@/lib/openai-cost";
import type { OpenAITokenUsageEntry } from "@/lib/types";

type ConversationLine = {
  id: string;
  speaker: "You" | "Bugsy";
  text: string;
  interrupted?: boolean;
};
type ToolCall = { id: string; name: string; status: string; elapsed: number };
type Session = {
  context: AudioContext;
  abort: AbortController;
  stream?: MediaStream;
  source?: MediaStreamAudioSourceNode;
  capture?: AudioWorkletNode;
  playback?: AudioWorkletNode;
  ws?: WebSocket;
  muted: boolean;
  timeout?: number;
  lastSpeechEnd?: number;
};
type ResponseUsage = OpenAITokenUsageEntry & { type: "response.usage"; response_id: string; turn: number };
type VoiceEvent =
  | ResponseUsage
  | { type: "session.ready"; output_sample_rate: number; thinker?: string; tts?: string }
  | { type: "user.speech.started" | "user.speech.ended" | "session.ended" }
  | { type: "user.text"; text: string }
  | { type: "reply.text"; rid: string; text: string }
  | { type: "audio.end" | "audio.done" | "audio.pause" | "audio.resume"; rid: string }
  | { type: "audio.cancel"; rid: string; text?: string }
  | { type: "tool.call"; id: string; name: string; arguments: Record<string, unknown> }
  | { type: "tool.executed"; id: string; name: string; status: string; elapsed: number }
  | { type: "error"; message: string };
type PlaybackEvent =
  | { type: "progress"; rid: string; samples: number; queueMs: number; underruns: number }
  | { type: "drained"; rid: string; samples: number }
  | { type: "started" }
  | { type: "fault"; message: string };

function send(session: Session, event: Record<string, unknown>) {
  if (session.ws?.readyState === WebSocket.OPEN) session.ws.send(JSON.stringify(event));
}

function release(session: Session) {
  session.abort.abort();
  window.clearTimeout(session.timeout);
  session.ws?.close();
  session.stream?.getTracks().forEach((track) => track.stop());
  session.source?.disconnect();
  session.capture?.disconnect();
  session.playback?.disconnect();
  void session.context.close().catch(() => {});
}

function dummyTool(name: string, args: Record<string, unknown>) {
  if (name === "device_status") {
    return { status: "completed", data: { deviceConnected: true, leadsConnected: true, bluetoothAvailable: true } };
  }
  if (name === "reconnect_reminder" && (args.cancel === true || typeof args.minutes === "number")) {
    return { status: "completed" };
  }
  if (name === "stop") return { status: "completed" };
  if (["manual_recording", "show_heart", "sticker_order", "contact_clinic", "emergency"].includes(name)) {
    return { status: "opened" };
  }
  return { status: "unavailable" };
}

export function VoiceTest({ enabled }: { enabled: boolean }) {
  const active = useRef<Session | null>(null);
  const nextLine = useRef(0);
  const [status, setStatus] = useState<"Idle" | "Connecting" | "Listening">("Idle");
  const [notice, setNotice] = useState("");
  const [muted, setMuted] = useState(false);
  const [userSpeaking, setUserSpeaking] = useState(false);
  const [lines, setLines] = useState<ConversationLine[]>([]);
  const [calls, setCalls] = useState<ToolCall[]>([]);
  const [usage, setUsage] = useState<ResponseUsage[]>([]);
  const [model, setModel] = useState("");
  const [firstAudioMs, setFirstAudioMs] = useState<number>();
  const [buffer, setBuffer] = useState({ queueMs: 0, underruns: 0 });

  useEffect(() => () => {
    const session = active.current;
    active.current = null;
    if (session) release(session);
  }, []);

  function finish(session: Session, message = "", notify = false) {
    if (active.current !== session) return;
    active.current = null;
    if (notify) send(session, { type: "session.end" });
    release(session);
    setStatus("Idle");
    setMuted(false);
    setUserSpeaking(false);
    setNotice(message);
  }

  function receive(session: Session, data: string | ArrayBuffer) {
    if (typeof data !== "string") {
      if (!session.playback || data.byteLength < 14 || data.byteLength % 2 !== 0) return;
      const view = new DataView(data);
      const rid = view.getBigUint64(0).toString();
      const offset = view.getUint32(8);
      const pcm = new Int16Array((data.byteLength - 12) / 2);
      for (let i = 0; i < pcm.length; i++) pcm[i] = view.getInt16(12 + i * 2, true);
      session.playback.port.postMessage({ type: "audio", rid, offset, pcm }, [pcm.buffer]);
      return;
    }

    const event = JSON.parse(data) as VoiceEvent;
    switch (event.type) {
      case "session.ready": {
        window.clearTimeout(session.timeout);
        setModel([event.thinker, event.tts].filter(Boolean).join(" · "));
        const playback = new AudioWorkletNode(session.context, "bugsy-playback", {
          outputChannelCount: [1],
          processorOptions: { rate: event.output_sample_rate },
        });
        session.playback = playback;
        playback.port.onmessage = ({ data: signal }: MessageEvent<PlaybackEvent>) => {
          if (active.current !== session) return;
          if (signal.type === "progress" || signal.type === "drained") {
            send(session, { type: "audio.played", rid: signal.rid, samples: signal.samples });
          }
          if (signal.type === "progress") setBuffer({ queueMs: signal.queueMs, underruns: signal.underruns });
          if (signal.type === "drained") setBuffer((current) => ({ ...current, queueMs: 0 }));
          if (signal.type === "started" && session.lastSpeechEnd !== undefined) {
            setFirstAudioMs(Math.round(performance.now() - session.lastSpeechEnd));
          }
          if (signal.type === "fault") finish(session, signal.message, true);
        };
        playback.connect(session.context.destination);
        if (session.source && session.capture) {
          session.source.connect(session.capture).connect(session.context.destination);
        }
        setStatus("Listening");
        break;
      }
      case "user.speech.started":
        setUserSpeaking(true);
        session.lastSpeechEnd = undefined;
        break;
      case "user.speech.ended":
        setUserSpeaking(false);
        session.lastSpeechEnd = performance.now();
        break;
      case "user.text": {
        const id = "user-" + ++nextLine.current;
        setLines((current) => [...current, { id, speaker: "You", text: event.text }]);
        break;
      }
      case "reply.text":
        setLines((current) => {
          const id = "reply-" + event.rid;
          return current.some((line) => line.id === id)
            ? current.map((line) => line.id === id ? { ...line, text: event.text } : line)
            : [...current, { id, speaker: "Bugsy", text: event.text }];
        });
        break;
      case "audio.pause":
      case "audio.resume":
        session.playback?.port.postMessage({
          type: event.type === "audio.pause" ? "pause" : "resume", rid: event.rid,
        });
        break;
      case "audio.end":
        session.playback?.port.postMessage({ type: "end", rid: event.rid });
        break;
      case "audio.done":
        setBuffer((current) => ({ ...current, queueMs: 0 }));
        break;
      case "audio.cancel": {
        session.playback?.port.postMessage({ type: "cancel", through: event.rid });
        setBuffer((current) => ({ ...current, queueMs: 0 }));
        const id = "reply-" + event.rid;
        setLines((current) => {
          if (event.text === "") return current.filter((line) => line.id !== id);
          return current.map((line) =>
            line.id === id ? { ...line, text: event.text ?? line.text, interrupted: true } : line);
        });
        break;
      }
      case "tool.call": {
        const started = performance.now();
        const result = dummyTool(event.name, event.arguments);
        send(session, { type: "tool.result", id: event.id, ...result });
        const elapsed = Math.round(performance.now() - started);
        setCalls((current) => [...current, { id: event.id, name: event.name, status: result.status, elapsed }]);
        break;
      }
      case "tool.executed":
        setCalls((current) => [...current, {
          id: event.id, name: event.name, status: event.status, elapsed: event.elapsed,
        }]);
        break;
      case "response.usage":
        setUsage((current) => current.some((entry) => entry.response_id === event.response_id)
          ? current
          : [...current, event]);
        break;
      case "session.ended":
        finish(session);
        break;
      case "error":
        finish(session, event.message);
        break;
    }
  }

  async function start() {
    if (active.current || !enabled) return;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
      setNotice("Open the dashboard over HTTPS or localhost to use the microphone.");
      return;
    }

    let context: AudioContext;
    try {
      context = new AudioContext({ latencyHint: "interactive" });
    } catch {
      setNotice("The browser could not start audio playback.");
      return;
    }
    const session: Session = { context, abort: new AbortController(), muted: false };
    active.current = session;
    setStatus("Connecting");
    setNotice("");
    setLines([]);
    setCalls([]);
    setUsage([]);
    setModel("");
    setFirstAudioMs(undefined);
    setBuffer({ queueMs: 0, underruns: 0 });
    try {
      await context.resume();
      if (active.current !== session) return;
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
      });
      if (active.current !== session) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      session.stream = stream;
      await context.audioWorklet.addModule("/voice-test/audio-worklets.js");
      if (active.current !== session) return;
      session.source = context.createMediaStreamSource(stream);
      const capture = new AudioWorkletNode(context, "bugsy-capture", { outputChannelCount: [1] });
      session.capture = capture;
      capture.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
        if (active.current !== session || session.ws?.readyState !== WebSocket.OPEN) return;
        if (session.ws.bufferedAmount > 12800) {
          finish(session, "The connection could not keep up with microphone audio.", true);
          return;
        }
        session.ws.send(data);
      };

      const response = await fetch("/api/voice-test/session", { method: "POST", signal: session.abort.signal });
      const config = await response.json();
      if (!response.ok) throw new Error(config.error ?? "Could not start the voice test.");
      if (active.current !== session) return;
      const ws = new WebSocket(config.websocketUrl, "bugsy-dashboard-test.v1");
      session.ws = ws;
      ws.binaryType = "arraybuffer";
      session.timeout = window.setTimeout(() => finish(session, "Bugsy did not connect in time."), 15000);
      ws.onopen = () => send(session, { type: "session.start", version: 2, ticket: config.ticket, pauseBargeIn: true });
      ws.onmessage = ({ data }) => {
        if (active.current !== session) return;
        try {
          receive(session, data);
        } catch {
          finish(session, "Bugsy returned an invalid voice event.", true);
        }
      };
      ws.onerror = () => finish(session, "Could not reach the Bugsy voice endpoint.");
      ws.onclose = (event) => finish(session, event.code === 4403
        ? "Bugsy rejected the test ticket. Check the dashboard and voice server configuration."
        : "The voice connection closed.");
    } catch (error) {
      const message = error instanceof DOMException && error.name === "NotAllowedError"
        ? "Allow microphone access in your browser and try again."
        : error instanceof Error ? error.message : "Could not start the voice test.";
      finish(session, message);
    }
  }

  function toggleMute() {
    const session = active.current;
    if (!session?.capture) return;
    session.muted = !session.muted;
    session.capture.port.postMessage({ muted: session.muted });
    setMuted(session.muted);
  }

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Voice test</h1>
        <p className="text-sm text-muted-foreground">Talk to Bugsy and try app actions with a simulated HeartBug device.</p>
      </div>

      <section className="space-y-3 rounded-lg border bg-card p-4" aria-label="Voice controls">
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => void start()} disabled={status !== "Idle" || !enabled}>Start conversation</Button>
          <Button variant="outline" onClick={toggleMute} disabled={status !== "Listening"} aria-pressed={muted}>
            {muted ? "Unmute microphone" : "Mute microphone"}
          </Button>
          <Button variant="outline" onClick={() => active.current && finish(active.current, "", true)} disabled={status === "Idle"}>Stop</Button>
          <Button variant="ghost" onClick={() => { setLines([]); setCalls([]); setUsage([]); }} disabled={!lines.length && !calls.length && !usage.length}>Clear conversation</Button>
          <span role="status" className="ml-auto text-sm text-muted-foreground">{userSpeaking ? "Speaking" : status}</span>
        </div>
        {model && <p className="text-xs text-muted-foreground">{model}</p>}
        {!enabled && <p className="text-sm text-muted-foreground">Voice test configuration is missing.</p>}
        {notice && <p role="alert" className="text-sm text-destructive">{notice}</p>}
      </section>

      <div className="grid gap-4 md:grid-cols-[1fr_18rem]">
        <section className="min-h-72 rounded-lg border bg-card p-4" aria-label="Conversation">
          <h2 className="mb-3 text-sm font-semibold">Conversation</h2>
          <div role="log" className="max-h-[28rem] space-y-3 overflow-y-auto">
            {lines.length === 0 && <p className="text-sm text-muted-foreground">Try “Is my HeartBug connected?” or “Show my heart trace.”</p>}
            {lines.map((line) => (
              <div key={line.id}>
                <p className="text-xs font-semibold text-muted-foreground">{line.speaker}{line.interrupted ? " · Interrupted" : ""}</p>
                <p className="text-sm">{line.text}</p>
              </div>
            ))}
          </div>
        </section>
        <div className="space-y-4">
          <section className="rounded-lg border bg-card p-4" aria-label="Tool calls">
            <h2 className="mb-2 text-sm font-semibold">Tool calls</h2>
            {calls.length === 0 && <p className="text-sm text-muted-foreground">No tool calls yet.</p>}
            <ul className="max-h-48 space-y-2 overflow-y-auto text-sm">
              {calls.map((call) => (
                <li key={call.id}>
                  <p className="font-medium">{call.name.replaceAll("_", " ")}</p>
                  <p className="text-xs text-muted-foreground">{call.status} · {call.elapsed} ms</p>
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-lg border bg-card p-4" aria-label="Token usage">
            <h2 className="mb-2 text-sm font-semibold">Token usage</h2>
            {usage.length === 0 && <p className="text-sm text-muted-foreground">No model responses yet.</p>}
            <ul className="max-h-52 space-y-2 overflow-y-auto text-sm">
              {usage.map((entry) => (
                <li key={entry.response_id}>
                  <p className="font-medium">
                    Turn {entry.turn} · {entry.phase === "realtime_tool_call" ? "Tool call" : "Reply"}
                    {entry.status && entry.status !== "completed" ? ` · ${entry.status}` : ""}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {formatTokenCount(entry.prompt_tokens)} input ({formatTokenCount(entry.cached_prompt_tokens)} cached,{" "}
                    {formatTokenCount(entry.uncached_prompt_tokens)} uncached),{" "}
                    {formatTokenCount(entry.completion_tokens)} output, {formatTokenCount(entry.total_tokens)} total
                    {entry.reasoning_tokens > 0 ? ` · ${formatTokenCount(entry.reasoning_tokens)} reasoning` : ""}
                  </p>
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-lg border bg-card p-4" aria-label="Playback metrics">
            <h2 className="mb-2 text-sm font-semibold">Playback</h2>
            <dl className="space-y-1 text-sm">
              <div className="flex justify-between gap-2"><dt>Speech end to playback</dt><dd>{firstAudioMs === undefined ? "—" : firstAudioMs + " ms"}</dd></div>
              <div className="flex justify-between gap-2"><dt>Queued audio</dt><dd>{Math.round(buffer.queueMs)} ms</dd></div>
              <div className="flex justify-between gap-2"><dt>Underruns</dt><dd>{buffer.underruns}</dd></div>
            </dl>
          </section>
        </div>
      </div>
    </div>
  );
}
