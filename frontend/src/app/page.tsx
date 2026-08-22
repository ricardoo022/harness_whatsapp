import {
  LayoutDashboard,
  MessageSquare,
  AlertTriangle,
  Clock,
  ListOrdered,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { getMetrics } from "@/lib/api";
import { requireSession } from "@/lib/session";

export const dynamic = "force-dynamic";

/**
 * Main page of the admin panel.
 *
 * Server Component that fetches metrics from the API and displays them as cards.
 * If the API is unreachable, shows a friendly error message.
 */
export default async function DashboardPage() {
  await requireSession();

  // Tries to fetch metrics — the API may not be running in dev
  let metrics = null;
  let error = null;

  try {
    metrics = await getMetrics();
  } catch (e) {
    error =
      e instanceof Error
        ? e.message
        : "Unknown error while fetching metrics";
  }

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center gap-2">
        <LayoutDashboard className="h-6 w-6" />
        <h1 className="text-2xl font-semibold">Dashboard</h1>
      </div>

      {/* Error state — API unavailable */}
      {error && (
        <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          <p className="font-medium">Could not load metrics</p>
          <p className="mt-1 text-destructive/80">{error}</p>
        </div>
      )}

      {/* Metrics grid — 2 columns on mobile, 4 on desktop */}
      {metrics && (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {/* Total messages today */}
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle className="text-sm text-muted-foreground">
                  Messages today
                </CardTitle>
                <MessageSquare className="h-4 w-4 text-muted-foreground" />
              </div>
            </CardHeader>
            <CardContent>
              <p className="text-3xl font-bold">{metrics.total_today}</p>
            </CardContent>
          </Card>

          {/* Failures today — red highlight when there are failures */}
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle className="text-sm text-muted-foreground">
                  Failures today
                </CardTitle>
                <AlertTriangle
                  className={`h-4 w-4 ${
                    metrics.failures_today > 0
                      ? "text-destructive"
                      : "text-muted-foreground"
                  }`}
                />
              </div>
            </CardHeader>
            <CardContent>
              <p
                className={`text-3xl font-bold ${
                  metrics.failures_today > 0 ? "text-destructive" : ""
                }`}
              >
                {metrics.failures_today}
              </p>
            </CardContent>
          </Card>

          {/* Average processing time */}
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle className="text-sm text-muted-foreground">
                  Avg. time
                </CardTitle>
                <Clock className="h-4 w-4 text-muted-foreground" />
              </div>
            </CardHeader>
            <CardContent>
              <p className="text-3xl font-bold">
                {typeof metrics.avg_processing_time_seconds === "number"
                  ? `${metrics.avg_processing_time_seconds.toFixed(1)}s`
                  : "N/A"}
              </p>
            </CardContent>
          </Card>

          {/* Messages in the queue */}
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle className="text-sm text-muted-foreground">
                  In queue
                </CardTitle>
                <ListOrdered className="h-4 w-4 text-muted-foreground" />
              </div>
            </CardHeader>
            <CardContent>
              <p className="text-3xl font-bold">{metrics.queue_size}</p>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
