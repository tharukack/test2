import { redirect } from "next/navigation";

export default async function ConversationDetailRedirect({
  params,
}: {
  params: Promise<{ sessionId: string }>;
}) {
  const { sessionId } = await params;
  redirect(`/chats?selectedSessionId=${encodeURIComponent(sessionId)}`);
}
