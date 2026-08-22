import Link from "next/link";
import { MessageSquare } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { getChats } from "@/lib/api";
import { requireSession } from "@/lib/session";

export const dynamic = "force-dynamic";

/**
 * Formats an ISO date as a readable string.
 *
 * Uses relative time for recent dates (today/yesterday) and locale
 * format for older dates — kept simple, no external libs.
 */
function formatDate(dateString: string | null): string {
  if (!dateString) return "—";

  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMinutes = Math.floor(diffMs / 60_000);
  const diffHours = Math.floor(diffMs / 3_600_000);

  // Relative time for recent dates
  if (diffMinutes < 1) return "now";
  if (diffMinutes < 60) return `${diffMinutes}min ago`;
  if (diffHours < 24) return `${diffHours}h ago`;

  // Locale format for older dates
  return date.toLocaleDateString("en-US", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Truncates long text, adding an ellipsis.
 */
function truncate(text: string, maxLength: number): string {
  if (text.length <= maxLength) return text;
  return text.slice(0, maxLength) + "...";
}

function formatPhone(phone: string): string {
  if (phone.length > 4) {
    return `***${phone.slice(-4)}`;
  }

  return phone;
}

/**
 * Conversation listing page.
 *
 * Server Component that fetches the chat list from the API and renders it as a table.
 * Each row is clickable and leads to the conversation's detail page.
 */
export default async function ChatsPage() {
  await requireSession();

  // Tries to fetch conversations — the API may not be running in dev
  let data = null;
  let error = null;

  try {
    data = await getChats();
  } catch (e) {
    error =
      e instanceof Error
        ? e.message
        : "Unknown error while fetching conversations";
  }

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center gap-2">
        <MessageSquare className="h-6 w-6" />
        <h1 className="text-2xl font-semibold">Conversations</h1>
        {data && (
          <Badge variant="secondary">{data.total}</Badge>
        )}
      </div>

      {/* Error state — API unavailable */}
      {error && (
        <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          <p className="font-medium">Could not load conversations</p>
          <p className="mt-1 text-destructive/80">{error}</p>
        </div>
      )}

      {/* Empty state — no conversation found */}
      {data && data.chats.length === 0 && (
        <div className="rounded-lg border border-dashed p-8 text-center text-muted-foreground">
          <MessageSquare className="mx-auto mb-2 h-8 w-8" />
          <p>No conversations found</p>
        </div>
      )}

      {/* Conversations table */}
      {data && data.chats.length > 0 && (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Phone</TableHead>
              <TableHead>Agent</TableHead>
              <TableHead className="hidden md:table-cell">Last message</TableHead>
              <TableHead className="text-center">Messages</TableHead>
              <TableHead className="text-right">Last activity</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.chats.map((chat) => (
              <TableRow key={chat.phone_number}>
                <TableCell>
                  <Link
                    href={`/chats/${encodeURIComponent(chat.phone_number)}`}
                    className="font-medium text-primary underline-offset-4 hover:underline"
                  >
                    {formatPhone(chat.phone_number)}
                  </Link>
                </TableCell>
                <TableCell>
                  <Badge variant="outline">{chat.agent_id}</Badge>
                </TableCell>
                <TableCell className="hidden md:table-cell text-muted-foreground">
                  {truncate(chat.last_message, 50)}
                </TableCell>
                <TableCell className="text-center">
                  {chat.message_count}
                </TableCell>
                <TableCell className="text-right text-muted-foreground">
                  {formatDate(chat.last_message_at)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
