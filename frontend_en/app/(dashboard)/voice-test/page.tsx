import { VoiceTest } from "@/components/VoiceTest";
import { voiceTestConfig } from "@/lib/voice-test";

export default function VoiceTestPage() {
  return <VoiceTest enabled={Boolean(voiceTestConfig())} />;
}
