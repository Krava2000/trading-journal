"use client";
import { useState } from "react";
import { MessageCircle, Clock, Send, ArrowLeft, User, Shield, ChevronDown, Mail, CheckCircle2 } from "lucide-react";
import { getErrorMessage } from "@/lib/errors";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useAdminTickets, useAdminTicketDetail, useAdminReplyTicket, useAdminUpdateTicketStatus } from "@/lib/queries";
import api from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  open: "bg-blue-500/20 text-blue-400",
  in_progress: "bg-yellow-500/20 text-yellow-400",
  resolved: "bg-green-500/20 text-green-400",
  closed: "bg-muted text-muted-foreground",
};

const STATUSES = ["open", "in_progress", "resolved", "closed"] as const;

function TicketDetailView({ ticketId, onBack }: { ticketId: number; onBack: () => void }) {
  const [reply, setReply] = useState("");
  const { data: detail, isLoading } = useAdminTicketDetail(ticketId);
  const replyMut = useAdminReplyTicket();
  const statusMut = useAdminUpdateTicketStatus();
  // Two UI states for the notify-user button: loading (in flight) and a
  // green "sent" flash for a couple of seconds after success so the admin
  // has visible confirmation without a toast system.
  const [notifyLoading, setNotifyLoading] = useState(false);
  const [notifySent, setNotifySent] = useState(false);
  const [notifyError, setNotifyError] = useState("");
  // Admin picks the language for the notification email. Default Russian
  // because most of our users are RU-speakers; admin flips to EN for the
  // handful of English tickets.
  const [notifyLang, setNotifyLang] = useState<"ru" | "en">("ru");

  const handleReply = async () => {
    if (!reply.trim()) return;
    await replyMut.mutateAsync({ ticketId, body: reply.trim() });
    setReply("");
  };

  const handleNotify = async () => {
    setNotifyLoading(true);
    setNotifyError("");
    try {
      await api.post(`/admin/tickets/${ticketId}/notify-user?lang=${notifyLang}`);
      setNotifySent(true);
      setTimeout(() => setNotifySent(false), 3500);
    } catch (e) {
      setNotifyError(getErrorMessage(e, "Failed to notify"));
    } finally {
      setNotifyLoading(false);
    }
  };

  const handleStatusChange = async (status: string) => {
    await statusMut.mutateAsync({ ticketId, status });
  };

  if (isLoading || !detail) {
    return <div className="p-6 text-center text-muted-foreground">Loading...</div>;
  }

  return (
    <div className="p-3 sm:p-6 max-w-4xl mx-auto space-y-4">
      <div className="flex items-start gap-3">
        <Button variant="ghost" size="sm" onClick={onBack} className="shrink-0 mt-0.5">
          <ArrowLeft size={16} />
        </Button>
        <div className="flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-lg font-bold">{detail.subject}</h2>
            <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${STATUS_COLORS[detail.status] || STATUS_COLORS.open}`}>
              {detail.status.replace("_", " ").toUpperCase()}
            </span>
          </div>
          <p className="text-xs text-muted-foreground">
            #{detail.id} &middot; @{detail.username} &middot; {detail.created_at ? new Date(detail.created_at).toLocaleString() : ""}
          </p>
        </div>
        <div className="relative">
          <select
            value={detail.status}
            onChange={(e) => handleStatusChange(e.target.value)}
            className="appearance-none bg-background border border-border rounded-lg px-3 py-1.5 pr-8 text-sm cursor-pointer focus:outline-none focus:ring-2 focus:ring-primary"
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>{s.replace("_", " ").toUpperCase()}</option>
            ))}
          </select>
          <ChevronDown size={14} className="absolute right-2 top-1/2 -translate-y-1/2 pointer-events-none text-muted-foreground" />
        </div>
      </div>

      <div className="space-y-3">
        {detail.messages.map((msg) => {
          const isUser = msg.sender === "user";
          return (
            <div key={msg.id} className={`flex ${isUser ? "justify-start" : "justify-end"}`}>
              <div className="max-w-[80%]">
                <div className={`rounded-xl px-4 py-3 text-sm ${
                  isUser ? "bg-muted" : "bg-primary text-primary-foreground"
                }`}>
                  <p className="whitespace-pre-wrap break-words">{msg.body}</p>
                </div>
                <div className={`flex items-center gap-1.5 mt-1 text-[10px] text-muted-foreground ${isUser ? "" : "justify-end"}`}>
                  {isUser ? <User size={10} /> : <Shield size={10} />}
                  <span>{msg.sender_name || (isUser ? "User" : "Admin")}</span>
                  {msg.created_at && (
                    <>
                      <span>&middot;</span>
                      <span>{new Date(msg.created_at).toLocaleString()}</span>
                    </>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="flex gap-2 items-end">
        <textarea
          value={reply}
          onChange={(e) => setReply(e.target.value)}
          placeholder="Reply to user..."
          rows={2}
          className="flex-1 px-3 py-2 rounded-lg border border-border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary resize-none"
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              handleReply();
            }
          }}
        />
        <Button onClick={handleReply} disabled={replyMut.isPending || !reply.trim()} size="sm" className="shrink-0 h-10">
          <Send size={16} />
        </Button>
      </div>

      <div className="flex items-center gap-2 text-xs">
        <select
          value={notifyLang}
          onChange={(e) => setNotifyLang(e.target.value as "ru" | "en")}
          disabled={notifyLoading || notifySent}
          className="h-8 rounded-lg border border-border bg-background px-2 text-xs"
          title="Language of the email to the user"
        >
          <option value="ru">RU</option>
          <option value="en">EN</option>
        </select>
        <Button
          variant="outline"
          size="sm"
          onClick={handleNotify}
          disabled={notifyLoading || notifySent}
          className="h-8"
        >
          {notifySent ? (
            <><CheckCircle2 size={13} className="text-green-400" /> Sent</>
          ) : (
            <><Mail size={13} /> {notifyLoading ? "Sending..." : "Email user about reply"}</>
          )}
        </Button>
        {notifyError && <span className="text-red-400">{notifyError}</span>}
      </div>
    </div>
  );
}

export default function AdminTicketsPage() {
  const [filterStatus, setFilterStatus] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const { data: tickets = [], isLoading } = useAdminTickets(filterStatus, "support");

  if (selectedId) {
    return <TicketDetailView ticketId={selectedId} onBack={() => setSelectedId(null)} />;
  }

  return (
    <div className="p-3 sm:p-6 max-w-4xl mx-auto space-y-4 sm:space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h2 className="text-xl font-bold">Support Tickets</h2>
          <p className="text-sm text-muted-foreground mt-1">{tickets.length} tickets</p>
        </div>
        <div className="flex gap-2 flex-wrap">
            <Button variant={filterStatus === "" ? "default" : "outline"} size="sm" onClick={() => setFilterStatus("")}>All</Button>
            <Button variant={filterStatus === "open" ? "default" : "outline"} size="sm" onClick={() => setFilterStatus("open")}>Open</Button>
            <Button variant={filterStatus === "in_progress" ? "default" : "outline"} size="sm" onClick={() => setFilterStatus("in_progress")}>In Progress</Button>
            <Button variant={filterStatus === "resolved" ? "default" : "outline"} size="sm" onClick={() => setFilterStatus("resolved")}>Resolved</Button>
            <Button variant={filterStatus === "closed" ? "default" : "outline"} size="sm" onClick={() => setFilterStatus("closed")}>Closed</Button>
        </div>
      </div>

      {isLoading ? (
        <div className="text-center py-12 text-muted-foreground">Loading...</div>
      ) : tickets.length === 0 ? (
        <Card>
          <CardContent className="p-12 text-center text-muted-foreground">
            No tickets found
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-2">
          {tickets.map((ticket) => (
            <Card
              key={ticket.id}
              className="cursor-pointer hover:border-primary/30 transition-colors"
              onClick={() => setSelectedId(ticket.id)}
            >
              <CardContent className="p-4 flex items-center gap-4">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    {ticket.unread && <span className="w-2 h-2 rounded-full bg-red-500 shrink-0" aria-label="unread" />}
                    <span className={`text-sm truncate ${ticket.unread ? "font-bold" : "font-medium"}`}>{ticket.subject}</span>
                    <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${STATUS_COLORS[ticket.status] || STATUS_COLORS.open}`}>
                      {ticket.status.replace("_", " ").toUpperCase()}
                    </span>
                  </div>
                  <div className="flex items-center gap-4 text-xs text-muted-foreground">
                    <span>@{ticket.username}</span>
                    <span className="flex items-center gap-1">
                      <MessageCircle size={12} /> {ticket.message_count}
                    </span>
                    {ticket.created_at && (
                      <span className="flex items-center gap-1">
                        <Clock size={12} /> {new Date(ticket.created_at).toLocaleString()}
                      </span>
                    )}
                  </div>
                  {ticket.last_message && (
                    <p className="text-xs text-muted-foreground mt-1 truncate">{ticket.last_message}</p>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
