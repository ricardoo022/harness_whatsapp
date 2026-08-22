import Link from "next/link";
import { ArrowLeft, MessageSquare } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { getChatMessages } from "@/lib/api";
import { requireSession } from "@/lib/session";

export const dynamic = "force-dynamic";

/**
 * Maps each message status to a Badge variant.
 *
 * Keeps the JSX readable and avoids a large switch/if-else.
 */
const STATUS_VARIANT: Record<
  string,
  "default" | "secondary" | "destructive" | "outline"
> = {
  queued: "outline",
  processing: "secondary",
  done: "default",
  failed: "destructive",
};

/**
 * Display label for each status.
 */
const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  processing: "Processing",
  done: "Done",
  failed: "Failed",
};

/**
 * Formats an ISO date as a readable string.
 */
function formatDate(dateString: string | null): string {
  if (!dateString) return "—";

  const date = new Date(dateString);
  return date.toLocaleDateString("en-US", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Conversation detail page.
 *
 * Server Component that receives the phone number via dynamic params,
 * fetches the messages from the API and renders them as a sequential
 * (question/answer) layout.
 */
export default async function ChatDetailPage({
  params,
}: {
  params: Promise<{ phone: string }>;
}) {
  await requireSession();

  const { phone } = await params;
  // Next.js encodes the URL param — decode it before using it against the API
  const decodedPhone = decodeURIComponent(phone).trim();

  // Tries to fetch messages — the API may not be running in dev
  let data = null;
  let error = null;

  try {
    data = await getChatMessages(decodedPhone);
  } catch (e) {
    error =
      e instanceof Error
        ? e.message
        : "Unknown error while fetching messages";
  }

  return (
    <div className="space-y-6">
      {/* Header with back button and phone number */}
      <div className="flex items-center gap-3">
        <Link
          href="/chats"
          className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <MessageSquare className="h-6 w-6" />
        <h1 className="text-2xl font-semibold">{decodedPhone}</h1>
      </div>

      {/* Error state — API unavailable */}
      {error && (
        <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          <p className="font-medium">Could not load messages</p>
          <p className="mt-1 text-destructive/80">{error}</p>
        </div>
      )}

      {/* Empty state — no message found */}
      {data && data.messages.length === 0 && (
        <div className="rounded-lg border border-dashed p-8 text-center text-muted-foreground">
          <MessageSquare className="mx-auto mb-2 h-8 w-8" />
          <p>No messages found</p>
        </div>
      )}

      {/* Message list, sequential layout */}
      {data && data.messages.length > 0 && (
        <div className="space-y-4">
          {data.messages.map((message) => (
            <Card key={message.id}>
              <CardContent className="space-y-3">
                {/* Message header: status, media, date */}
                <div className="flex items-center gap-2 flex-wrap">
                  <Badge variant={STATUS_VARIANT[message.status] ?? "outline"}>
                    {STATUS_LABEL[message.status] ?? message.status}
                  </Badge>
                  {message.media_type && (
                    <Badge variant="secondary">{message.media_type}</Badge>
                  )}
                  <span className="ml-auto text-xs text-muted-foreground">
                    {formatDate(message.created_at)}
                  </span>
                </div>

                {/* User's message */}
                <div className="rounded-lg bg-muted p-3">
                  <p className="text-xs font-medium text-muted-foreground mb-1">
                    User
                  </p>
                  <p className="text-sm whitespace-pre-wrap">
                    {message.incoming_message}
                  </p>
                </div>

                {/* AI response — only shown if present */}
                {message.response && (
                  <div className="rounded-lg bg-primary/5 border border-primary/10 p-3">
                    <p className="text-xs font-medium text-muted-foreground mb-1">
                      Assistant
                    </p>
                    <p className="text-sm whitespace-pre-wrap">
                      {message.response}
                    </p>
                  </div>
                )}

                {/* Error — only shown when status is failed */}
                {message.status === "failed" && message.error && (
                  <div className="rounded-lg bg-destructive/10 border border-destructive/20 p-3">
                    <p className="text-xs font-medium text-destructive mb-1">
                      Error
                    </p>
                    <p className="text-sm text-destructive/80">
                      {message.error}
                    </p>
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
