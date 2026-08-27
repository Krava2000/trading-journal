"use client";
import { useState } from "react";
import { HelpCircle, Plus, Clock, MessageCircle, ChevronRight, ArrowLeft, Send, User, Shield, Trash2 } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { useT } from "@/lib/useT";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useMyTickets, useCreateTicket, useTicket, useSendTicketMessage, useDeleteTicketUser } from "@/lib/queries";

const STATUS_COLORS: Record<string, string> = {
  open: "bg-blue-500/20 text-blue-400",
  in_progress: "bg-yellow-500/20 text-yellow-400",
  resolved: "bg-green-500/20 text-green-400",
  closed: "bg-muted text-muted-foreground",
};

export default function SupportPage() {
  const t = useT();
  const { data: tickets = [], isLoading } = useMyTickets("support");
  const createTicket = useCreateTicket();
  const [showForm, setShowForm] = useState(false);
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [error, setError] = useState("");

  const openCount = tickets.filter((t) => t.status === "open" || t.status === "in_progress").length;
  const canCreate = openCount < 3;

  const handleSubmit = async () => {
    if (!subject.trim() || !message.trim()) return;
    setError("");
    try {
      const ticket = await createTicket.mutateAsync({ subject: subject.trim(), message: message.trim(), category: "support" });
      setShowForm(false);
      setSubject("");
      setMessage("");
      setSelectedId(ticket.id);
    } catch {
      setError(t("ticket.limitReached"));
    }
  };

  // Detail view
  if (selectedId) {
    return <TicketDetail ticketId={selectedId} onBack={() => setSelectedId(null)} />;
  }

  return (
    <div className="p-3 sm:p-6 max-w-3xl mx-auto space-y-4 sm:space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold">{t("ticket.title")}</h2>
          <p className="text-sm text-muted-foreground mt-1">{t("ticket.subtitle")}</p>
        </div>
        {!showForm && (
          <Button onClick={() => setShowForm(true)} disabled={!canCreate} className="gap-2" title={!canCreate ? t("ticket.limitReached") : ""}>
            <Plus size={16} /> {t("ticket.new")}
          </Button>
        )}
      </div>

      {/* New ticket form */}
      {showForm && (
        <Card>
          <CardContent className="p-6 space-y-4">
            <div>
              <label className="text-sm font-medium mb-1.5 block">{t("ticket.subject")}</label>
              <input
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                placeholder={t("ticket.subjectPlaceholder")}
                className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary"
                maxLength={200}
              />
            </div>
            <div>
              <label className="text-sm font-medium mb-1.5 block">{t("ticket.message")}</label>
              <textarea
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder={t("ticket.messagePlaceholder")}
                rows={5}
                className="w-full px-3 py-2 rounded-lg border border-border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary resize-none"
              />
            </div>
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex gap-2 justify-end">
              <Button variant="ghost" onClick={() => { setShowForm(false); setSubject(""); setMessage(""); setError(""); }}>
                {t("ticket.cancel")}
              </Button>
              <Button onClick={handleSubmit} disabled={createTicket.isPending || !subject.trim() || !message.trim()}>
                {createTicket.isPending ? t("ticket.sending") : t("ticket.send")}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Tickets list */}
      {isLoading ? (
        <div className="text-center py-12 text-muted-foreground">Loading...</div>
      ) : tickets.length === 0 && !showForm ? (
        <Card>
          <CardContent className="p-6 sm:p-12 text-center">
            <HelpCircle size={40} className="mx-auto mb-3 text-muted-foreground/40" />
            <p className="font-medium">{t("ticket.noTickets")}</p>
            <p className="text-sm text-muted-foreground mt-1">{t("ticket.noTicketsDesc")}</p>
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
                    <span className="font-medium text-sm truncate">{ticket.subject}</span>
                    <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${STATUS_COLORS[ticket.status] || STATUS_COLORS.open}`}>
                      {t(`ticket.status.${ticket.status}`)}
                    </span>
                  </div>
                  <div className="flex items-center gap-4 text-xs text-muted-foreground">
                    <span className="flex items-center gap-1">
                      <MessageCircle size={12} /> {ticket.message_count} {t("ticket.messages")}
                    </span>
                    {ticket.created_at && (
                      <span className="flex items-center gap-1">
                        <Clock size={12} /> {new Date(ticket.created_at).toLocaleDateString()}
                      </span>
                    )}
                  </div>
                  {ticket.last_message && (
                    <p className="text-xs text-muted-foreground mt-1 truncate">{ticket.last_message}</p>
                  )}
                </div>
                <ChevronRight size={16} className="text-muted-foreground shrink-0" />
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function TicketDetail({ ticketId, onBack }: { ticketId: number; onBack: () => void }) {
  const t = useT();
  const confirm = useConfirm();
  const { data: ticket, isLoading } = useTicket(ticketId);
  const sendMessage = useSendTicketMessage();
  const deleteTicket = useDeleteTicketUser();
  const [reply, setReply] = useState("");

  const handleSend = async () => {
    if (!reply.trim()) return;
    await sendMessage.mutateAsync({ ticketId, body: reply.trim() });
    setReply("");
  };

  if (isLoading) {
    return <div className="p-6 text-center text-muted-foreground">Loading...</div>;
  }

  if (!ticket) {
    return <div className="p-6 text-center text-muted-foreground">Ticket not found</div>;
  }

  const isClosed = ticket.status === "closed";

  return (
    <div className="p-3 sm:p-6 max-w-3xl mx-auto space-y-4">
      {/* Header */}
      <div className="flex items-start gap-3">
        <Button variant="ghost" size="sm" onClick={onBack} className="shrink-0 mt-0.5">
          <ArrowLeft size={16} />
        </Button>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-lg font-bold">{ticket.subject}</h2>
            <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${STATUS_COLORS[ticket.status] || STATUS_COLORS.open}`}>
              {t(`ticket.status.${ticket.status}`)}
            </span>
          </div>
          <p className="text-xs text-muted-foreground mt-0.5">
            #{ticket.id} &middot; {ticket.created_at ? new Date(ticket.created_at).toLocaleString() : ""}
          </p>
        </div>
        <Button variant="ghost" size="sm" className="shrink-0 text-destructive hover:text-destructive" onClick={async () => {
          const ok = await confirm({ description: t("ticket.deleteConfirm"), variant: "destructive" });
          if (!ok) return;
          await deleteTicket.mutateAsync(ticketId);
          onBack();
        }}>
          <Trash2 size={16} />
        </Button>
      </div>

      {/* Messages */}
      <div className="space-y-3">
        {ticket.messages.map((msg) => {
          const isUser = msg.sender === "user";
          return (
            <div key={msg.id} className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
              <div className="max-w-[80%]">
                <div className={`rounded-xl px-4 py-3 text-sm ${
                  isUser ? "bg-primary text-primary-foreground" : "bg-muted"
                }`}>
                  <p className="whitespace-pre-wrap">{msg.body}</p>
                </div>
                <div className={`flex items-center gap-1.5 mt-1 text-[10px] text-muted-foreground ${isUser ? "justify-end" : ""}`}>
                  {isUser ? <User size={10} /> : <Shield size={10} />}
                  <span>{isUser ? t("ticket.you") : (msg.sender_name || t("ticket.admin"))}</span>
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

      {/* Reply box */}
      {isClosed ? (
        <Card>
          <CardContent className="p-4 text-center text-sm text-muted-foreground">
            {t("ticket.closed")}
          </CardContent>
        </Card>
      ) : (
        <div className="flex gap-2 items-end">
          <textarea
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            placeholder={t("ticket.replyPlaceholder")}
            rows={2}
            className="flex-1 px-3 py-2 rounded-lg border border-border bg-background text-sm focus:outline-none focus:ring-2 focus:ring-primary resize-none"
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSend();
              }
            }}
          />
          <Button onClick={handleSend} disabled={sendMessage.isPending || !reply.trim()} size="sm" className="shrink-0 h-10">
            <Send size={16} />
          </Button>
        </div>
      )}
    </div>
  );
}
