import Link from "next/link";
import { Bot, MessageSquare } from "lucide-react";
import {
  Card,
  CardContent,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { getAgents } from "@/lib/api";
import { requireSession } from "@/lib/session";

export const dynamic = "force-dynamic";

/**
 * Configured-agents listing page.
 *
 * Server Component that fetches the registered agents via the API
 * and renders each one as a card linking to its conversations.
 */
export default async function AgentsPage() {
  await requireSession();

  // Tries to fetch agents — the API may not be running in dev
  let agents: string[] = [];
  let error: string | null = null;

  try {
    const data = await getAgents();
    agents = data.agents;
  } catch (e) {
    error =
      e instanceof Error
        ? e.message
        : "Unknown error while fetching agents";
  }

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center gap-2">
        <Bot className="h-6 w-6" />
        <h1 className="text-2xl font-semibold">Agents</h1>
      </div>

      {/* Error state — API unavailable */}
      {error && (
        <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          <p className="font-medium">Could not load agents</p>
          <p className="mt-1 text-destructive/80">{error}</p>
        </div>
      )}

      {/* Empty state — no agent configured */}
      {!error && agents.length === 0 && (
        <div className="rounded-lg border border-dashed p-8 text-center text-muted-foreground">
          <Bot className="mx-auto h-10 w-10 mb-3 opacity-50" />
          <p className="font-medium">No agent configured</p>
          <p className="mt-1 text-sm">
            Register agents in langgraph.json to see them here.
          </p>
        </div>
      )}

      {/* Agent grid — 1 column on mobile, 2 on tablet, 3 on desktop */}
      {agents.length > 0 && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {agents.map((agentId) => (
            <Card key={agentId}>
              <CardHeader>
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary/10">
                    <Bot className="h-5 w-5 text-primary" />
                  </div>
                  <div className="min-w-0">
                    <CardTitle className="truncate">{agentId}</CardTitle>
                    <Badge variant="secondary" className="mt-1">
                      LangGraph
                    </Badge>
                  </div>
                </div>
              </CardHeader>

              <CardContent>
                <p className="text-sm text-muted-foreground">
                  Agent registered in langgraph.json
                </p>
              </CardContent>

              {/* Link to view conversations filtered by this agent */}
              <CardFooter>
                <Link
                  href={`/chats?agent=${encodeURIComponent(agentId)}`}
                  className="inline-flex items-center gap-1.5 text-sm text-primary hover:underline"
                >
                  <MessageSquare className="h-4 w-4" />
                  View conversations
                </Link>
              </CardFooter>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
